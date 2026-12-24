"""Archive recognized legacy desktop logs before copying the user profile.

Never recursively remove a directory or follow a junction/symbolic link.
Only known log names in the old application directories are moved.
"""
import hashlib
from pathlib import Path
import re
import shutil
import tempfile

from core.log_paths import desktop_directories, log_directory


def _linked(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & 0x400)


def _digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.digest()


def _safe_chain(path):
    return not any(_linked(parent) for parent in [path] + list(path.parents)
                   if parent.exists() or parent.is_symlink())


def migrate_desktop_logs(desktops=None, destination_root=None, logger=None):
    root = Path(destination_root) if destination_root is not None else log_directory()
    desktops = desktop_directories() if desktops is None else desktops
    moved, failures = 0, []
    archive = None
    for desktop_index, desktop in enumerate(desktops):
        desktop = Path(desktop)
        if not desktop.is_dir() or not _safe_chain(desktop):
            continue
        for folder in desktop.iterdir():
            app_logs = folder.name == "JY Sysprep Logs"
            setup_logs = re.fullmatch(r"SysprepLogs_[A-Za-z0-9_-]+", folder.name) is not None
            if not (app_logs or setup_logs) or not folder.is_dir() or _linked(folder):
                continue
            directories = [folder] if app_logs else [folder / "Sysprep" / "Panther",
                                                       folder / "Panther" / "UnattendGC",
                                                       folder / "Panther"]
            for directory in directories:
                # Inspect every ancestor before reading or unlinking a file.
                if not _safe_chain(directory):
                    continue
                if not directory.is_dir():
                    continue
                for source in directory.iterdir():
                    recognized = (re.fullmatch(r"jy_sysprep_\d{8}_\d{6}(?:_\d{6})?\.log", source.name)
                                  if app_logs else source.name.lower().endswith(".log"))
                    if not recognized or not source.is_file() or _linked(source):
                        continue
                    try:
                        root.mkdir(parents=True, exist_ok=True)
                        if archive is None:
                            archive = Path(tempfile.mkdtemp(prefix="LegacyDesktop_", dir=str(root)))
                        target = archive / str(desktop_index) / folder.name / source.relative_to(folder)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with source.open("rb") as src, target.open("xb") as dst:
                            shutil.copyfileobj(src, dst)
                        if _digest(source) != _digest(target):
                            raise OSError("日志归档校验失败")
                        source.unlink()
                        moved += 1
                    except OSError as error:
                        failures.append(str(source))
                        if logger:
                            logger.warning("旧桌面日志保留原位 %s：%s", source, error)
            # Remove empty directories only; leave all unknown files untouched.
            for directory in [folder / "Sysprep" / "Panther", folder / "Sysprep",
                              folder / "Panther" / "UnattendGC", folder / "Panther", folder]:
                try:
                    if _safe_chain(directory) and not _linked(directory):
                        directory.rmdir()
                except OSError:
                    pass
    if logger and moved:
        logger.info("已归档并移出桌面的旧日志 %s 个：%s", moved, archive)
    return {"moved": moved, "failures": failures, "archive": str(archive) if archive else None}
