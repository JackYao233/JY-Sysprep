import os
from pathlib import Path


def windows_directory():
    return Path(os.environ.get("WINDIR", r"C:\Windows"))


def sysprep_directory():
    return windows_directory() / "System32" / "Sysprep"


def system_executable(name):
    return windows_directory() / "System32" / name


def system_drive():
    """Drive of the running Windows directory, e.g. "C:". Empty if it has none."""
    return windows_directory().drive.upper()


def system_drive_guard():
    """Sealing is refused unless Windows runs from C:. There is no override.

    After generalize the system volume comes up as C: on first boot. Seen on a
    multi-boot VM whose Windows 10 ran from F:: paths recorded with the old
    letter stop resolving, CopyProfile leaves the first logon stuck, and software
    installed under the old letter is left with dead paths. An image made that
    way is broken wherever it is deployed, so it is stopped before sealing.

    Returns (ok, drive).
    """
    drive = system_drive()
    return drive == "C:", drive
