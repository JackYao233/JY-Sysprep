"""Preserve a positively identified empty Win11 maker layout, before generalize.

Favorites is an undocumented format: recognize only the exact observed empty
v3 marker. Never infer emptiness from shortcut files or copy a binary taskband.
"""
import hashlib
import json
import os
from pathlib import Path
import uuid


EXPLORER_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer"
TASKBAND_KEY = EXPLORER_KEY + r"\Taskband"
LAYOUT_POLICY_KEY = r"SOFTWARE\Policies\Microsoft\Windows\Explorer"


def empty_layout_xml():
    return '''<?xml version="1.0" encoding="utf-8"?>
<LayoutModificationTemplate xmlns="http://schemas.microsoft.com/Start/2014/LayoutModification"
 xmlns:defaultlayout="http://schemas.microsoft.com/Start/2014/FullDefaultLayout"
 xmlns:taskbar="http://schemas.microsoft.com/Start/2014/TaskbarLayout" Version="1">
 <DefaultLayoutOverride LayoutCustomizationRestrictionType="OnlySpecifiedGroups">
  <StartLayoutCollection><defaultlayout:StartLayout GroupCellWidth="6"/></StartLayoutCollection>
 </DefaultLayoutOverride>
 <CustomTaskbarLayoutCollection PinListPlacement="Replace">
  <defaultlayout:TaskbarLayout><taskbar:TaskbarPinList>
   <taskbar:DesktopApp DesktopApplicationLinkPath="#leaveempty"/>
  </taskbar:TaskbarPinList></defaultlayout:TaskbarLayout>
 </CustomTaskbarLayoutCollection>
</LayoutModificationTemplate>
'''


def read_value(registry, root, key, name):
    try:
        with registry.OpenKey(root, key, 0, registry.KEY_QUERY_VALUE) as handle:
            return registry.QueryValueEx(handle, name)
    except FileNotFoundError:
        return None


def recognized_empty_taskbar(registry):
    favorite = read_value(registry, registry.HKEY_CURRENT_USER, TASKBAND_KEY, "Favorites")
    version = read_value(registry, registry.HKEY_CURRENT_USER, TASKBAND_KEY, "FavoritesVersion")
    resolve = read_value(registry, registry.HKEY_CURRENT_USER, TASKBAND_KEY, "FavoritesResolve")
    return (favorite == (b"\xff", registry.REG_BINARY)
            and version == (3, registry.REG_DWORD)
            and (resolve is None or resolve == (b"", registry.REG_BINARY)))


def stage_layout(windir):
    data = empty_layout_xml().encode("utf-8")
    folder = Path(windir) / "OEM" / "JY Sysprep"
    for parent in [folder] + list(folder.parents):
        if parent.is_symlink() or (parent.exists() and getattr(parent.lstat(), "st_file_attributes", 0) & 0x400):
            raise RuntimeError("任务栏布局路径包含目录联接，已停止封装。")
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / ("Taskbar-empty-" + hashlib.sha256(data).hexdigest() + ".xml")
    if target.exists():
        if target.is_symlink() or target.read_bytes() != data:
            raise RuntimeError("任务栏布局文件内容冲突，未覆盖。")
    else:
        with target.open("xb") as stream:
            stream.write(data)
    if target.read_bytes() != data:
        raise RuntimeError("任务栏布局文件校验失败。")
    return target


def apply_layout_to_profiles(registry, target, backup_folder):
    """Use the validated per-user policies in source and Default profiles."""
    import subprocess
    from core.logger import logger
    from sysprep.paths import system_executable
    from utils.system_process import run_system_command
    with registry.OpenKey(registry.HKEY_LOCAL_MACHINE,
                          r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList", 0, registry.KEY_QUERY_VALUE) as key:
        try:
            template = registry.QueryValueEx(key, "Default")[0]
        except FileNotFoundError:
            template = os.path.join(registry.QueryValueEx(key, "ProfilesDirectory")[0], "Default")
    hive = Path(os.path.expandvars(template)) / "NTUSER.DAT"
    if not hive.is_file():
        raise RuntimeError("找不到默认用户 hive，已停止任务栏配置：{}".format(hive))
    values = (("StartLayoutFile", str(target), registry.REG_EXPAND_SZ),
              ("LockedStartLayout", 1, registry.REG_DWORD),
              ("ReapplyStartLayoutEveryLogon", 0, registry.REG_DWORD))
    mount = "JYTaskbar_" + uuid.uuid4().hex
    executable = str(system_executable("reg.exe"))
    backup_folder = Path(backup_folder)
    backup_folder.mkdir(parents=True, exist_ok=True)
    backup = backup_folder / (mount + "-backup.json")
    run_system_command([executable, "load", "HKU\\" + mount, str(hive)], check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    opened, saved = [], []
    try:
        for label, root, key_path in (("current_user", registry.HKEY_CURRENT_USER, LAYOUT_POLICY_KEY),
                                      ("default_user", registry.HKEY_USERS, mount + "\\" + LAYOUT_POLICY_KEY)):
            handle = registry.CreateKeyEx(root, key_path, 0, registry.KEY_QUERY_VALUE | registry.KEY_SET_VALUE)
            opened.append(handle)
            entries = []
            for name, value, kind in values:
                try:
                    old_value, old_kind = registry.QueryValueEx(handle, name)
                except FileNotFoundError:
                    entries.append(dict(name=name, exists=False))
                    continue
                if (old_value, old_kind) != (value, kind):
                    logger.warning("%s 有既有布局策略，未覆盖：%s", label, name)
                    return "existing_policy"
                entries.append(dict(name=name, exists=True, value=old_value, type=old_kind))
            saved.append(dict(profile=label, values=entries))
        with backup.open("x", encoding="utf-8") as stream:
            json.dump(dict(defaultHive=str(hive), policyKey=LAYOUT_POLICY_KEY,
                           policies=saved, layout=str(target), sourceFavoritesHex="ff",
                           sourceFavoritesVersion=3), stream, indent=2)
        try:
            for handle in opened:
                for name, value, kind in values:
                    registry.SetValueEx(handle, name, 0, kind, value)
                    if registry.QueryValueEx(handle, name) != (value, kind):
                        raise RuntimeError("任务栏策略写入校验失败：" + name)
                registry.FlushKey(handle)
        except Exception:
            for handle, profile in zip(opened, saved):
                for old in profile["values"]:
                    if old["exists"]:
                        registry.SetValueEx(handle, old["name"], 0, old["type"], old["value"])
                    else:
                        try:
                            registry.DeleteValue(handle, old["name"])
                        except FileNotFoundError:
                            pass
                registry.FlushKey(handle)
            raise
    finally:
        for handle in opened:
            registry.CloseKey(handle)
        run_system_command([executable, "unload", "HKU\\" + mount], check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    logger.info("已为制作者的空任务栏配置源账户和默认用户策略：%s；备份：%s", target, backup)
    return "empty_layout_policy_prepared"


def prepare_taskbar_inheritance(context, config):
    if config.test_only or not config.copy_profile or context.family != "Windows 11" or getattr(context, "is_server", False):
        return "not_applicable"
    import winreg
    from core.logger import logger
    from core.log_paths import log_directory
    from sysprep.paths import windows_directory
    if not recognized_empty_taskbar(winreg):
        logger.info("任务栏不是已确认的空布局格式，保留原设置；本版本尚不自动导出非空任务栏。")
        return "unrecognized_or_nonempty"
    for name in ("StartLayoutFile", "LockedStartLayout", "ReapplyStartLayoutEveryLogon"):
        policy = read_value(winreg, winreg.HKEY_LOCAL_MACHINE, LAYOUT_POLICY_KEY, name)
        if policy is not None:
            logger.warning("检测到已有任务栏/开始布局策略，未覆盖；请核对是否会恢复固定项。")
            return "existing_policy"
    previous = read_value(winreg, winreg.HKEY_LOCAL_MACHINE, EXPLORER_KEY, "LayoutXMLPath")
    windows = windows_directory()
    if previous:
        # Keep any pre-existing maker/organization layout, even if it conflicts.
        owned_folder = Path(windows) / "OEM" / "JY Sysprep"
        if not isinstance(previous[0], str) or Path(previous[0]).parent != owned_folder or not Path(previous[0]).name.startswith("Taskbar-empty-"):
            logger.warning("已有制作者指定的 LayoutXMLPath，未覆盖：%s", previous[0])
            return "existing_layout"
    target = stage_layout(windows)
    return apply_layout_to_profiles(winreg, target, log_directory())
