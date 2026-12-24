"""Log locations outside the user profile copied by CopyProfile."""
import os
from pathlib import Path


def log_directory():
    common = os.environ.get("ProgramData") or os.environ.get("ALLUSERSPROFILE")
    if not common:
        common = str(Path(os.environ.get("SystemDrive", "C:") + os.sep) / "ProgramData")
    return Path(common) / "JY Sysprep" / "Logs"


def desktop_directories():
    result = [Path.home() / "Desktop"]
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        buffer = ctypes.create_unicode_buffer(32768)
        shell = ctypes.WinDLL("shell32")
        shell.SHGetFolderPathW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.HANDLE,
                                          wintypes.DWORD, wintypes.LPWSTR]
        shell.SHGetFolderPathW.restype = ctypes.c_long
        if shell.SHGetFolderPathW(None, 0x10, None, 0, buffer) == 0 and buffer.value:
            actual = Path(buffer.value)
            if actual not in result:
                result.append(actual)
    return result
