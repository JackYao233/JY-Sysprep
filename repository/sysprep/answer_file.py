"""Keep the account password in the answer file out of the sealed system.

The sealing answer file is created readable by SYSTEM and Administrators only.
Sysprep caches it in %WINDIR%\\Panther and later setup passes read that cached
copy, so JY's own copies are deleted once Sysprep has succeeded. Windows clears
sensitive data from its cached copy itself; that copy is never touched here.
"""
import os
from pathlib import Path
import re
import time
import uuid
from xml.etree import ElementTree as ET

UNATTEND = "{urn:schemas-microsoft-com:unattend}"
PRIVATE_SDDL = "D:P(A;;FA;;;SY)(A;;FA;;;BA)"
JOB_FOLDER = "JY-Sysprep-Job-[0-9a-f]{32}"
SCRUBBED = "*SENSITIVE*DATA*DELETED*"
TEST_PASSWORD = "JY-TEST-FILE-NO-REAL-PASSWORD"


def _parse(path):
    with Path(path).open("rb") as stream:
        raw = stream.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise RuntimeError("应答文件过大。")
    return ET.fromstring(raw)


def _has_password(root):
    for tag in ("Password", "AdministratorPassword"):
        for node in root.iter(UNATTEND + tag):
            if node.findtext(UNATTEND + "Value"):
                return True
    return False


def has_credentials(path):
    return _has_password(_parse(path))


def _accounts(root):
    """Local accounts of the oobeSystem pass that still carry a usable password."""
    found = set()
    for settings in root.findall(UNATTEND + "settings"):
        if settings.get("pass") != "oobeSystem":
            continue
        for account in settings.iter(UNATTEND + "LocalAccount"):
            value = account.findtext("{0}Password/{0}Value".format(UNATTEND))
            if value and value != SCRUBBED:
                found.add(account.findtext(UNATTEND + "Name"))
    return found


def create_private_file(path):
    """Create a new file with its restrictive ACL already in place."""
    import ctypes
    from ctypes import wintypes
    import msvcrt

    class SECURITY_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", wintypes.LPVOID),
                    ("bInheritHandle", wintypes.BOOL)]
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    convert = security.ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.LPVOID), wintypes.LPVOID]
    convert.restype = wintypes.BOOL
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                   ctypes.POINTER(SECURITY_ATTRIBUTES), wintypes.DWORD, wintypes.DWORD,
                                   wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel.LocalFree.restype = wintypes.HLOCAL
    descriptor = wintypes.LPVOID()
    if not convert(PRIVATE_SDDL, 1, ctypes.byref(descriptor), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        attributes = SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), descriptor, False)
        # GENERIC_WRITE, no sharing, CREATE_NEW, FILE_ATTRIBUTE_NORMAL
        handle = kernel.CreateFileW(str(path), 0x40000000, 0, ctypes.byref(attributes), 1, 0x80, None)
        if handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.LocalFree(descriptor)
    return msvcrt.open_osfhandle(handle, os.O_WRONLY)


def write_private(text, target):
    """Replace target without ever exposing the text under an inherited ACL."""
    target = Path(target)
    temporary = target.with_name("{}.{}.tmp".format(target.name, uuid.uuid4().hex))
    descriptor = create_private_file(temporary)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        # A rename keeps the new file's own ACL, not that of the replaced file.
        os.replace(str(temporary), str(target))
    except Exception:
        try:
            os.unlink(str(temporary))
        except OSError:
            pass
        raise


def _is_reparse(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & 0x400)


def _owned(path, windows, common):
    """Only JY's two known locations may ever be deleted."""
    path = Path(path)
    if path.name.lower() != "unattend.xml" or not path.is_file() or _is_reparse(path) or _is_reparse(path.parent):
        return False
    if path.parent == Path(windows) / "System32" / "Sysprep":
        return True
    return path.parent.parent == Path(common) and re.fullmatch(JOB_FOLDER, path.parent.name) is not None


def _delete(path, attempts=5, delay=0.4):
    for attempt in range(attempts):
        try:
            os.unlink(str(path))
            return
        except FileNotFoundError:
            return
        except OSError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay)


def _locations():
    from sysprep.paths import windows_directory
    from sysprep.system_job import common_appdata
    return windows_directory(), common_appdata()


def _registered_answer():
    """HKLM\\SYSTEM\\Setup\\UnattendFile outranks the cached copy when present."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\Setup") as key:
            return str(winreg.QueryValueEx(key, "UnattendFile")[0])
    except FileNotFoundError:
        return None


def _reason_to_keep(answer, windows):
    """Setup must be able to finish without our copy before it may be deleted."""
    registered = _registered_answer()
    ours = (Path(answer), Path(windows) / "System32" / "Sysprep" / "unattend.xml")
    if registered and Path(os.path.expandvars(registered.strip('"'))) in ours:
        return "系统注册表仍指向该应答文件"
    cached = Path(windows) / "Panther" / "unattend.xml"
    if not cached.is_file():
        return "未找到 Windows 缓存的应答文件"
    if not _accounts(_parse(answer)) <= _accounts(_parse(cached)):
        return "Windows 缓存的应答文件缺少本次账户"
    return None


def remove_after_sealing(answer, logger):
    """Delete JY's copies after a confirmed Sysprep success. Never raises.

    A copy that cannot be deleted stays readable by administrators only, so it
    must not stop a system that has already been sealed.
    """
    removed, reason = [], None
    try:
        windows, common = _locations()
        reason = _reason_to_keep(answer, windows)
        if reason is None:
            for path in (Path(answer), Path(windows) / "System32" / "Sysprep" / "unattend.xml"):
                if path.is_file() and _owned(path, windows, common) and has_credentials(path):
                    _delete(path)
                    removed.append(str(path))
            if Path(answer).exists():
                reason = "应答文件不在预期位置"
    except Exception as error:
        reason = "{}: {}".format(type(error).__name__, error)
    if reason is None:
        logger.info("已删除含账户密码的应答文件：%s", "；".join(removed))
    else:
        logger.warning("含账户密码的应答文件未全部删除（仅 SYSTEM 和管理员可读取）。原因：%s；文件：%s", reason, answer)
    return {"answerFileRemoved": reason is None, "answerFileRemovedPaths": removed, "answerFileKeptReason": reason}


def remove_stale_job_answers(logger):
    """Drop password copies left by earlier unfinished runs, before a new seal."""
    count = 0
    try:
        windows, common = _locations()
        for folder in Path(common).glob("JY-Sysprep-Job-*"):
            path = folder / "unattend.xml"
            try:
                if path.is_file() and _owned(path, windows, common) and has_credentials(path):
                    _delete(path)
                    count += 1
            except (OSError, RuntimeError, ET.ParseError) as error:
                logger.warning("无法清理以前封装任务遗留的应答文件：%s；%s", path, error)
    except OSError as error:
        logger.warning("无法检查以前封装任务遗留的应答文件：%s", error)
    if count:
        logger.info("已清理以前封装任务遗留的含密码应答文件：%s 个", count)
    return count
