"""Prepare an optional pre-OOBE image helper; never launch it while staging."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

from sysprep.wallpaper import read_wallpaper


def _helper_path():
    helper = getattr(sys, "_jy_embedded_worker", None)
    if not helper or not Path(helper).is_file():
        raise RuntimeError("部署背景需要使用完整打包的单文件程序。")
    return Path(helper)


def _entry_path():
    root = Path(getattr(sys, '_MEIPASS', Path(sys.executable).parent))
    entry = root / 'JY Setup Entry.exe'
    if not entry.is_file():
        raise RuntimeError('缺少无控制台部署启动器，请使用完整的 JY Sysprep 程序。')
    return entry


def prepare_background(source, test_only=False, windir=None, helper=None, entry=None):
    data, filename = read_wallpaper(source)
    if windir is None:
        from sysprep.paths import windows_directory
        windir = windows_directory()
    folder = Path(windir) / "Setup" / "JY Sysprep" / "Background" / ("test-only" if test_only else uuid.uuid4().hex)
    target = folder / "display.exe"
    # Only the folder name is handed on. No path with a drive letter is written
    # into the answer file: the system volume can get a different letter during
    # the first boot (seen on a multi-boot VM: F: when sealed, C: in specialize).
    if test_only:
        return folder.name
    helper = Path(helper) if helper is not None else _helper_path()
    entry = Path(entry) if entry is not None else _entry_path()
    if not helper.is_file():
        raise RuntimeError("找不到部署背景辅助程序。")
    for path in [folder] + list(folder.parents):
        if path.is_symlink() or (path.exists() and getattr(path.lstat(), "st_file_attributes", 0) & 0x400):
            raise RuntimeError("部署背景路径包含目录联接，未继续准备。")
    folder.mkdir(parents=True, exist_ok=False)
    image_name = "background" + Path(filename).suffix
    with (folder / image_name).open("xb") as stream:
        stream.write(data)
    with helper.open("rb") as src, target.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    entry_data = entry.read_bytes()
    if not entry_data.startswith(b'MZ') or len(entry_data) > 1024 * 1024:
        raise RuntimeError('部署启动器格式不正确，未继续封装。')
    with (folder / 'entry.exe').open('xb') as stream:
        stream.write(entry_data)
    if target.read_bytes() != helper.read_bytes() or (folder / image_name).read_bytes() != data:
        raise RuntimeError("部署背景文件复制校验失败，已停止封装。")
    if (folder / 'entry.exe').read_bytes() != entry_data:
        raise RuntimeError('部署启动器复制校验失败。')
    settings = dict(schema=1, image=image_name, sha256=hashlib.sha256(data).hexdigest(), maxSeconds=900,
                    entryKind='native-gui-v1', entrySha256=hashlib.sha256(entry_data).hexdigest())
    with (folder / "settings.json").open("x", encoding="utf-8") as stream:
        json.dump(settings, stream, indent=2)
    return folder.name


def preview_image(source):
    read_wallpaper(source)
    helper = _helper_path()
    from sysprep.admin_job import independent_environment
    environment = independent_environment(os.environ, getattr(sys, "_MEIPASS", None))
    return subprocess.Popen([str(helper), "--setup-background-preview", str(Path(source).absolute())],
                            env=environment, close_fds=sys.version_info >= (3, 7), creationflags=0x08000000,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
