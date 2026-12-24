"""封装前体检: find what makes Windows' own Sysprep stop, before the wizard starts.

Everything here only reads: registry values, Sysprep's own action files, the first
sector of the system volume as stored on disk, and one licensing counter. Nothing is
repaired and no Windows tool is started.

Windows lists its own validation steps in System32\\Sysprep\\ActionFiles. A problem
blocks the wizard only where that list shows this Windows would refuse it as well;
everywhere else it is a hint. A check that cannot run is a hint too, never a block.
"""
import ctypes
from ctypes import wintypes
import re

GROUP = "封装前体检"
CURRENT_VERSION = r"SOFTWARE\Microsoft\Windows\CurrentVersion"
APPX_STORE = CURRENT_VERSION + r"\Appx\AppxAllUserStore"
APPX_USER = (r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion"
             r"\AppModel\Repository\Packages")        # HKCU: what the current account has registered
APPX_MACHINE = (r"SOFTWARE\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion"
                r"\AppModel\PackageRepository\Packages")      # HKLM: every package present on the computer
# Windows brings these for one user without provisioning them, and Sysprep accepted each of them in a VM:
# clean Windows 11, fully updated Windows 10 22H2, fully updated Windows 11 25H2.
APPX_ACCEPTED = ("microsoft.widgetsplatformruntime", "microsoft.bingsearch", "microsoft.startexperiencesapp")
# Validation entry points named in the action files (read from Vista to Windows 11 25H2 / Server 2025).
BITLOCKER_STEP = "ValidateBitLockerState"
UPDATE_STEP = "Sysprep_Clean_Validate_Opk"
APPX_STEP = "SysprepGeneralizeValidate"
FIRST_BUILD_ALLOWING_UPGRADE = 14393        # Windows 10 1607


class Registry:
    """HKLM / HKCU reads. A missing key or value is None; any other error is raised."""
    def __init__(self):
        import winreg
        self.reg = winreg

    def value(self, path, name, user=False):
        try:
            with self.reg.OpenKey(self.reg.HKEY_CURRENT_USER if user else self.reg.HKEY_LOCAL_MACHINE, path) as key:
                return self.reg.QueryValueEx(key, name)[0]
        except FileNotFoundError:
            return None

    def subkeys(self, path, user=False):
        try:
            with self.reg.OpenKey(self.reg.HKEY_CURRENT_USER if user else self.reg.HKEY_LOCAL_MACHINE, path) as key:
                return [self.reg.EnumKey(key, index) for index in range(self.reg.QueryInfoKey(key)[0])]
        except FileNotFoundError:
            return None


def windows_build(registry):
    return int(registry.value(r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "CurrentBuildNumber") or 0)


def validation_steps(windows):
    """Method names Windows itself runs before it changes anything."""
    steps = set()
    for name in ("Cleanup.xml", "Generalize.xml"):
        path = windows / "System32" / "Sysprep" / "ActionFiles" / name
        if path.is_file():
            for tag in re.findall(rb"<sysprepValidate\b[^>]*>", path.read_bytes()):
                steps.update(value.decode("ascii", "replace") for value in re.findall(rb'methodName="([^"]+)"', tag))
    return steps


def volume_signature(drive):
    """OEM name in the volume's first sector as stored on disk.

    Reading \\\\.\\C: would return the decrypted view, so the sector is read through the
    physical disk. BitLocker keeps "-FVE-FS-" there until decryption has finished, also
    while protection is suspended or still waiting for activation.
    """
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                   wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                       ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    kernel.SetFilePointerEx.argtypes = [wintypes.HANDLE, ctypes.c_longlong, ctypes.c_void_p, wintypes.DWORD]
    kernel.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]

    def opened(name, access):
        handle = kernel.CreateFileW(name, access, 7, None, 3, 0, None)      # share everything, open existing
        if handle in (None, ctypes.c_void_p(-1).value):
            raise ctypes.WinError(ctypes.get_last_error())
        return handle

    done = wintypes.DWORD()
    volume = opened("\\\\.\\" + drive, 0)
    try:
        extents = ctypes.create_string_buffer(8 + 24 * 32)
        if not kernel.DeviceIoControl(volume, 0x560000, None, 0, extents, len(extents), ctypes.byref(done), None):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(volume)
    number = int.from_bytes(extents.raw[8:12], "little")
    offset = int.from_bytes(extents.raw[16:24], "little")
    disk = opened("\\\\.\\PhysicalDrive{}".format(number), 0x80000000)      # GENERIC_READ
    try:
        sector = ctypes.create_string_buffer(4096)
        if (not kernel.SetFilePointerEx(disk, offset, None, 0)
                or not kernel.ReadFile(disk, sector, len(sector), ctypes.byref(done), None) or done.value < 512):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(disk)
    return sector.raw[3:11]


def joined_domain():
    """Domain name, or None in a workgroup."""
    network = ctypes.WinDLL("netapi32")
    network.NetGetJoinInformation.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p]
    network.NetApiBufferFree.argtypes = [ctypes.c_void_p]
    name, status = ctypes.c_void_p(), ctypes.c_int()
    error = network.NetGetJoinInformation(None, ctypes.byref(name), ctypes.byref(status))
    if error:
        raise ctypes.WinError(error)
    try:
        return ctypes.wstring_at(name.value) if status.value == 3 else None
    finally:
        network.NetApiBufferFree(name)


def rearm_count():
    from utils.wmi_reader import read_integer
    return read_integer(r"ROOT\CIMV2", "SELECT RemainingWindowsReArmCount FROM SoftwareLicensingService",
                        "RemainingWindowsReArmCount")


def _family(full_name):
    parts = full_name.split("_")
    return (parts[0].lower(), parts[-1].lower()) if len(parts) == 5 else None


def user_only_packages(registry):
    """App packages installed for a user but not provisioned for everyone. None without an app store.

    Windows keeps many installs in a list per user under HKLM, but not all: Store language
    packs (LanguageExperiencePack) and apps registered from a folder are only in that user's
    own list. Shared frameworks are in both lists without being provisioned, and Sysprep
    accepts them, so they are left out.
    Windows 11 registers built-in apps late: one whose provisioning was removed is in neither
    list, only marked "Deprovisioned" while its package is still on the computer.
    Windows 10 keeps an uninstalled app in the per-user list, so what is really present is
    taken from the list for the whole computer where Windows has one.
    """
    top = registry.subkeys(APPX_STORE)
    if top is None:
        return None
    shared = set()
    for name in ("Applications", "InboxApplications"):
        shared.update(_family(item) for item in registry.subkeys(APPX_STORE + "\\" + name) or ())
    machine = registry.subkeys(APPX_MACHINE) or ()
    present = {_family(item) for item in machine}
    frameworks, found = set(), set()
    for item in registry.subkeys(APPX_USER, user=True) or ():
        family = _family(item)
        if registry.value(APPX_USER + "\\" + item, "Framework", user=True):
            frameworks.add(family)
            continue
        folder = str(registry.value(APPX_USER + "\\" + item, "PackageRootFolder", user=True) or "").lower()
        # Parts of Windows itself live in the Windows folder and are not always in the shared lists.
        if (family and family not in shared and family[0] not in APPX_ACCEPTED
                and folder and not re.match(r"[a-z]:\\windows\\", folder)):
            found.add(item)
    for sid in top:
        if not re.match(r"S-1-5-21-[\d-]+$", sid):
            continue
        for item in registry.subkeys(APPX_STORE + "\\" + sid) or ():
            family = _family(item)
            if family and family not in shared and family not in frameworks and (not present or family in present):
                found.add(item)
    removed = {tuple(item.lower().rsplit("_", 1)) for item in registry.subkeys(APPX_STORE + r"\Deprovisioned") or ()}
    if removed:
        found.update(item for item in machine
                     if _family(item) in removed and _family(item) not in shared and _family(item) not in frameworks)
    return sorted(found)


def readiness_checks(windows, drive, registry=None, signature=volume_signature, domain=joined_domain, rearm=rearm_count):
    registry = registry or Registry()
    steps, build, checks = validation_steps(windows), windows_build(registry), []

    def add(name, probe, critical):
        """probe returns "" when fine, otherwise what is wrong and what to do."""
        try:
            problem = probe()
        except Exception as error:
            checks.append({"name": name, "ok": False, "critical": False, "group": GROUP,
                           "path": "未能检查（{}），不影响继续。".format(error)})
            return
        if problem is not None:
            checks.append({"name": name, "ok": not problem, "critical": critical, "group": GROUP, "path": problem})

    def bitlocker():
        if signature(drive) != b"-FVE-FS-":
            return ""
        return ("系统盘仍是 BitLocker 加密状态，暂停保护、等待激活和正在解密也算。请在“管理 BitLocker”或"
                "“设备加密”里关闭，等解密全部完成后再运行；进度可用 manage-bde -status 查看。")

    def restart_pending():
        return registry.subkeys(CURRENT_VERSION + r"\Component Based Servicing\RebootPending") is not None

    def updates():
        if not restart_pending():
            return ""
        return "有 Windows 更新或系统组件要重启后才能完成。请先重启，再次进入审核模式后运行。"

    def settling():
        """Signs that updating is not over although no component asks for a restart yet."""
        if restart_pending():
            return ""                                       # the check above already says so
        found = []
        if registry.subkeys(CURRENT_VERSION + r"\WindowsUpdate\Auto Update\RebootRequired") is not None:
            found.append("Windows 更新要求重启")
        if registry.subkeys(CURRENT_VERSION + r"\Component Based Servicing\PackagesPending") is not None:
            found.append("还有更新包等待处理")
        if registry.value(CURRENT_VERSION + r"\ReserveManager", "ActiveScenario"):
            found.append("更新正在占用保留存储")
        return "" if not found else ("{}。请等更新全部装完并重启，再检查一次更新，确认没有新的更新后再封装。"
                                     .format("；".join(found)))

    def packages():
        found = user_only_packages(registry)
        if found is None:
            return None
        if not found:
            return ""
        names = {name.split("_")[0] for name in found}              # one app often has several packages
        packs = sorted(name for name in names if "LanguageExperiencePack" in name)      # the most common case first
        names = [name + "（商店安装的语言体验包）" for name in packs] + sorted(names.difference(packs))
        # Windows 8 and 8.1 have no such step: there a build without provisioning was still sealed.
        risk = "Sysprep 很可能失败（0x80073cf2）" if APPX_STEP in steps else "Sysprep 可能失败"
        return ("以下应用只装给了某个用户，没有为所有用户预配，" + risk
                + "。联网装更新后常会这样。请先为所有用户卸载："
                + "、".join(names[:8])
                + (" 等 {} 个".format(len(names)) if len(names) > 8 else "")
                + ("。管理员 PowerShell 命令：Get-AppxPackage -AllUsers 应用名 | Remove-AppxPackage -AllUsers"
                   if APPX_STEP in steps else ""))

    def upgraded():
        if registry.value(r"SYSTEM\Setup", "Upgrade") is None or build >= FIRST_BUILD_ALLOWING_UPGRADE:
            return ""
        return "这个系统是升级安装的，本版本 Windows 的 Sysprep 只支持全新安装的系统。请用全新安装的系统制作镜像。"

    def workgroup():
        name = domain()
        return "" if not name else "已加入域 {}，封装时会自动退出域。建议先退出域，改用工作组。".format(name)

    def encrypted_files():
        used = registry.value(r"Software\Microsoft\Windows NT\CurrentVersion\EFS\CurrentKeys", "CertificateHash", user=True)
        return "" if used is None else "当前账户用过文件加密（EFS）。封装后加密文件将无法读取，请先解密需要保留的文件。"

    def activation():
        left = rearm()
        if left is None:
            return None
        return "" if left > 0 else "Windows 激活重置次数已用完，Sysprep 会在封装中途失败（0xc004d307）。请改用封装次数更少的镜像。"

    add("BitLocker 加密检查", bitlocker, BITLOCKER_STEP in steps)
    # Windows 7 lists no step for this; its sysprep.exe refuses by itself, with a message box even when quiet.
    add("更新待重启检查", updates, UPDATE_STEP in steps or build >= 7600)
    add("更新收尾检查", settling, False)
    add("应用包预配检查", packages, False)
    add("升级安装检查", upgraded, 7600 <= build < FIRST_BUILD_ALLOWING_UPGRADE)
    add("加入域检查", workgroup, False)
    add("EFS 加密检查", encrypted_files, False)
    if 7600 <= build < 9200:                            # Vista has no such counter; later versions allow about a thousand
        # Sysprep only notices this half way and leaves Windows partly sealed, so stop before it.
        add("激活重置次数检查", activation, True)
    return checks
