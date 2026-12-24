"""Validate and stage an optional image; never change wallpaper on this machine."""
import hashlib
import os
from pathlib import Path


def read_wallpaper(source):
    path = Path(source)
    if path.suffix.lower() not in (".jpg", ".jpeg", ".png", ".bmp"):
        raise ValueError("壁纸请选择 JPG、PNG 或 BMP 图片。")
    if not path.is_file():
        raise ValueError("找不到壁纸图片，请重新选择。")
    if path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("壁纸图片不能超过 32 MB。")
    with path.open("rb") as stream:
        data = stream.read(32 * 1024 * 1024 + 1)
    if len(data) > 32 * 1024 * 1024:
        raise ValueError("壁纸图片不能超过 32 MB。")
    suffix = ".jpg" if path.suffix.lower() == ".jpeg" else path.suffix.lower()
    valid = ((suffix == ".png" and data.startswith(b"\x89PNG\r\n\x1a\n")) or
             (suffix == ".jpg" and data.startswith(b"\xff\xd8\xff")) or
             (suffix == ".bmp" and data.startswith(b"BM")))
    if not valid or len(data) < 32:
        raise ValueError("壁纸文件头与图片格式不符，请选择有效图片。")
    filename = "wallpaper-" + hashlib.sha256(data).hexdigest() + suffix
    return data, filename


def prepare_wallpaper(source, test_only=False, windir=None):
    data, filename = read_wallpaper(source)
    xml_path = "%WINDIR%\\Web\\Wallpaper\\JY Sysprep\\" + filename
    if test_only:
        return xml_path
    if windir is None:
        from sysprep.paths import windows_directory
        windir = windows_directory()
    folder = Path(windir) / "Web" / "Wallpaper" / "JY Sysprep"
    for parent in [folder] + list(folder.parents):
        if parent.is_symlink() or (parent.exists() and getattr(parent.lstat(), "st_file_attributes", 0) & 0x400):
            raise RuntimeError("壁纸保存路径包含目录联接或符号链接，已停止。")
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / filename
    if target.exists():
        if target.is_symlink() or target.read_bytes() != data:
            raise RuntimeError("壁纸目标已存在且内容不符，未覆盖原文件。")
        return xml_path
    # Exclusive creation avoids overwriting any existing file or Microsoft asset.
    with target.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    if target.read_bytes() != data:
        raise RuntimeError("壁纸复制校验失败，已停止封装。")
    return xml_path
