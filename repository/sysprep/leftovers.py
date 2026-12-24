"""Keep JY's own unpacked program files out of the deployed system.

The single-file program unpacks itself into a _MEI folder below %TEMP% and
normally deletes it on exit. During a real seal it is still running when the
machine goes down, so its loaded DLLs stay behind; copying the Administrator
profile then hands them to every new user.

Windows is asked to delete these files at the next boot instead. Session
Manager does that before Setup starts, hence before the profile is copied.
Only JY's own files are named here. Logs, records and BCD backups are kept.
"""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import re
import sys

BUNDLE = r"_MEI\d+"
JOB_FOLDER = "JY-Sysprep-Job-[0-9a-f]{32}"
BACKGROUND_IMAGES = ("background.jpg", "background.png", "background.bmp")


def _delete_at_boot(path):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.MoveFileExW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
    kernel.MoveFileExW.restype = wintypes.BOOL
    if not kernel.MoveFileExW(str(path), None, 0x4):  # MOVEFILE_DELAY_UNTIL_REBOOT
        raise ctypes.WinError(ctypes.get_last_error())


def _is_reparse(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & 0x400)


def _tree(folder):
    """Files first, then their folder: only an empty folder can be removed."""
    found = []
    for path in sorted(folder.iterdir()):
        if _is_reparse(path):
            continue  # Never follow a link; its folder then simply stays.
        found += _tree(path) if path.is_dir() else [path]
    return found + [folder]


def _bundle_files(bundle):
    if not bundle:
        return []
    # The long path: %TEMP% of the built-in Administrator is often ADMINI~1.
    folder = Path(bundle).resolve()
    if not re.fullmatch(BUNDLE, folder.name) or not folder.is_dir() or _is_reparse(folder):
        return []
    return _tree(folder)


def _job_files(common):
    """The worker copy and its unpack folder of this and of earlier jobs."""
    found = []
    for job in sorted(Path(common).glob("JY-Sysprep-Job-*")):
        if not re.fullmatch(JOB_FOLDER, job.name) or not job.is_dir() or _is_reparse(job):
            continue
        worker, runtime = job / "worker.exe", job / "RuntimeTemp"
        if worker.is_file() and not _is_reparse(worker):
            found.append(worker)
        if runtime.is_dir() and not _is_reparse(runtime):
            found += _tree(runtime)
    return found


def _schedule(paths, remove):
    done, failed, reason = set(), 0, None
    for path in paths:
        if path in done:
            continue
        try:
            remove(path)
            done.add(path)
        except OSError as error:
            failed, reason = failed + 1, str(error)
    return {"leftoversScheduled": len(done), "leftoversFailed": failed, "leftoversReason": reason}


def schedule_cleanup(logger, launcher_bundle=None, remove=_delete_at_boot, common=None):
    """Name JY's program files for deletion at the next boot. Never raises.

    A few files left behind do no harm, so this never stops a seal.
    """
    if not getattr(sys, "frozen", False):
        return {"leftoversScheduled": 0, "leftoversFailed": 0, "leftoversReason": "not packaged"}
    try:
        if common is None:
            from sysprep.system_job import common_appdata
            common = common_appdata()
        paths = _bundle_files(getattr(sys, "_MEIPASS", None)) + _bundle_files(launcher_bundle) + _job_files(common)
        result = _schedule(paths, remove)
    except Exception as error:
        result = {"leftoversScheduled": 0, "leftoversFailed": 0,
                  "leftoversReason": "{}: {}".format(type(error).__name__, error)}
    if result["leftoversReason"] is None:
        logger.info("已登记 %s 个 JY 临时文件，由 Windows 在下次启动时删除。", result["leftoversScheduled"])
    else:
        logger.warning("JY 临时文件未全部登记删除（不影响封装）：已登记 %s 个，失败 %s 个；%s",
                       result["leftoversScheduled"], result["leftoversFailed"], result["leftoversReason"])
    return result


def _setup_commands():
    import winreg
    values = []
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\Setup", 0, winreg.KEY_QUERY_VALUE) as key:
        for name in ("CmdLine", "RespecializeCmdLine"):
            try:
                values.append(str(winreg.QueryValueEx(key, name)[0]))
            except FileNotFoundError:
                pass
    return values


def schedule_display_cleanup(folder, remove=_delete_at_boot, commands=_setup_commands):
    """Same for the deployment image program, which Setup's reboot cuts off.

    Returns None while Setup still names a program in this folder: the entry
    restores both stock commands before it starts Windows' own deployment, so
    the caller simply asks again later.
    """
    if not getattr(sys, "frozen", False):
        return {"leftoversScheduled": 0, "leftoversFailed": 0, "leftoversReason": "not packaged"}
    folder = Path(folder)
    if any(folder.name.casefold() in value.casefold() for value in commands()):
        return None
    paths = [folder / name for name in ("display.exe", "entry.exe") + BACKGROUND_IMAGES]
    paths = [path for path in paths if path.is_file() and not _is_reparse(path)]
    return _schedule(_bundle_files(getattr(sys, "_MEIPASS", None)) + paths, remove)
