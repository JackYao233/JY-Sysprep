"""Per-user Spotlight policies. Runtime writes only after formal confirmation."""
import json
import os
from pathlib import Path
import uuid


POLICY_KEY = r"Software\Policies\Microsoft\Windows\CloudContent"


def supports_spotlight(context):
    if getattr(context, "is_server", False):
        return False
    family = getattr(context, "family", "")
    if family == "Windows 11":
        return True
    try:
        return family == "Windows 10" and int(context.build) >= 14393
    except (AttributeError, TypeError, ValueError):
        return False


def spotlight_values(context):
    if not supports_spotlight(context):
        return ()
    values = [("DisableWindowsSpotlightFeatures", 1)]
    if context.family == "Windows 11":
        values.append(("DisableSpotlightCollectionOnDesktop", 1))
    return tuple(values)


def apply_spotlight(context):
    """Write HKCU and the real Default profile hive, with backup and rollback.

    HKU\.DEFAULT is the system profile, not the new-user template.
    No background process, scheduled task, or wallpaper substitution is used.
    """
    if not supports_spotlight(context):
        return None
    import subprocess
    import winreg
    from core.logger import logger
    from core.log_paths import log_directory
    from sysprep.paths import system_executable
    from utils.system_process import run_system_command
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                        r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList") as key:
        try:
            template = winreg.QueryValueEx(key, "Default")[0]
        except FileNotFoundError:
            template = os.path.join(winreg.QueryValueEx(key, "ProfilesDirectory")[0], "Default")
    hive = Path(os.path.expandvars(template)) / "NTUSER.DAT"
    if not hive.is_file():
        raise RuntimeError("找不到默认用户配置；已停止封装，未应用聚焦策略：{}".format(hive))
    mount = "JYSpotlight_" + uuid.uuid4().hex
    registry = str(system_executable("reg.exe"))
    root = log_directory()
    root.mkdir(parents=True, exist_ok=True)
    backup = root / (mount + "-backup.json")
    values = spotlight_values(context)
    run_system_command([registry, "load", "HKU\\" + mount, str(hive)], check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    opened, saved = [], []
    try:
        for label, parent, path in (("current_user", winreg.HKEY_CURRENT_USER, POLICY_KEY),
                                    ("default_user", winreg.HKEY_USERS, mount + "\\" + POLICY_KEY)):
            key = winreg.CreateKeyEx(parent, path, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE)
            opened.append(key)
            entries = []
            for name, value in values:
                try:
                    previous, kind = winreg.QueryValueEx(key, name)
                    entries.append(dict(name=name, exists=True, value=previous, type=kind))
                except FileNotFoundError:
                    entries.append(dict(name=name, exists=False))
            saved.append(dict(profile=label, values=entries))
        # Back up both profiles before changing any value.
        with backup.open("x", encoding="utf-8") as stream:
            json.dump(dict(defaultHive=str(hive), policies=saved), stream, ensure_ascii=True, indent=2)
        try:
            for key in opened:
                for name, value in values:
                    winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)
                winreg.FlushKey(key)
        except Exception:
            for key, profile in zip(opened, saved):
                for old in profile["values"]:
                    if old["exists"]:
                        winreg.SetValueEx(key, old["name"], 0, old["type"], old["value"])
                    else:
                        try:
                            winreg.DeleteValue(key, old["name"])
                        except FileNotFoundError:
                            pass
                winreg.FlushKey(key)
            raise
    finally:
        for key in opened:
            winreg.CloseKey(key)
        # Failure to unload must stop the workflow before Sysprep/CopyProfile.
        run_system_command([registry, "unload", "HKU\\" + mount], check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    logger.info("已应用当前用户及默认用户的聚焦禁用策略；原值备份：%s", backup)
    logger.warning("聚焦策略的实际支持取决于 Windows 版本授权及组策略/MDM；专业版和家庭版需实测。")
    return str(backup)
