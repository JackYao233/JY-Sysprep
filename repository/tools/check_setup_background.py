"""Temporary-file, geometry, ABI layout and source contracts; no Windows calls."""
import ast
import base64
import builtins
import ctypes
from ctypes import wintypes as wt
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import uuid

ROOT = Path(__file__).absolute().parents[1]


def definitions(relative, namespace):
    path = ROOT / relative
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    tree.body = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.Assign))]
    exec(compile(tree, str(path), "exec"), namespace)
    return namespace


def check():
    for path in (ROOT / "admin_worker_main.py", ROOT / "gui/page_basic.py", ROOT / "utils/setup_background_runtime.py"):
        ast.parse(path.read_text(encoding="utf-8"))
    runtime = definitions("utils/setup_background_runtime.py", dict(Path=Path, hashlib=hashlib, json=json))
    cover = runtime["cover_rect"]
    fit = runtime["fit_rect"]
    assert fit(1920, 1080, 3840, 2160) == (0, 0, 1920, 1080)
    assert fit(1280, 1024, 1920, 1080) == (0, 152, 1280, 720)
    assert fit(1920, 1080, 1000, 1000) == (420, 0, 1080, 1080)
    for width, height in ((1024, 768), (1920, 1080), (2560, 1600), (1920, 480)):
        x, y, dw, dh = fit(width, height, 3840, 2160)
        assert x >= 0 and y >= 0 and x + dw <= width and y + dh <= height
    # Caption band: one line below the middle, inside the client area at any size.
    layout = runtime["caption_layout"]
    assert layout(1920, 1080) == (30, 0, 708, 1920, 776)
    for width, height in ((640, 480), (1024, 768), (1920, 1080), (3840, 2160), (7680, 4320), (300, 200)):
        size, left, top, right, bottom = layout(width, height)
        assert 18 <= size <= 96 and left == 0 and right == width and 0 <= top < bottom <= height
        assert height * 0.5 < top + 4 and bottom - top >= size + 8
    # Soft halo: a small disc of offsets that stays inside the caption band margins.
    halo = runtime["caption_halo"]
    for pixels in (18, 30, 60, 96):
        offsets = halo(pixels)
        assert (0, 1) in offsets and len(offsets) == len(set(offsets)) and 9 <= len(offsets) <= 220
        assert max(abs(dx) for dx, dy in offsets) <= 8 and min(dy for dx, dy in offsets) >= -7
    assert len(halo(30)) == 29 and runtime["CAPTION_HALO_COLOUR"] >> 24 <= 0x30
    assert runtime["CAPTION_FONTS"][0] == "Microsoft YaHei UI" and "Segoe UI" in runtime["CAPTION_FONTS"]
    try: layout(0, 1080)
    except ValueError: pass
    else: raise AssertionError("Invalid caption area accepted")
    resizes, invalidations = [], []
    dimensions = [1024, 768]
    resize_user = SimpleNamespace(GetSystemMetrics=lambda i: dimensions[i],
                                  SetWindowPos=lambda *args: resizes.append(args) or True,
                                  InvalidateRect=lambda *args: invalidations.append(args) or True)
    size = runtime["sync_image_size"](resize_user, 123, (1024, 768))
    assert size == (1024, 768) and not invalidations
    dimensions[:] = [2560, 1600]
    size = runtime["sync_image_size"](resize_user, 123, size)
    assert size == (2560, 1600) and resizes[-1][4:6] == (2560, 1600) and invalidations == [(123, None, False)]
    positions = []
    fake_user = SimpleNamespace(SetWindowPos=lambda *args: positions.append(args) or True)
    runtime["position_image"](fake_user, 123, 1920, 1080)
    assert positions == [(123, -1, 0, 0, 1920, 1080, 0x0050)]
    try: runtime["position_image"](SimpleNamespace(SetWindowPos=lambda *args: False), 123, 1920, 1080)
    except RuntimeError: pass
    else: raise AssertionError("Failed position operation accepted")
    assert cover(1920, 1080, 1920, 1080) == (0, 0, 1920, 1080)
    assert cover(1920, 1080, 1000, 1000) == (0, -420, 1920, 1920)
    assert cover(1280, 1024, 1920, 1080)[2:] == (1820, 1024)
    for dimensions in ((0, 1080, 1920, 1080), (1920, 1080, 100000, 100000)):
        try: cover(*dimensions)
        except ValueError: pass
        else: raise AssertionError("Invalid dimensions accepted")
    # Check Win64 struct offsets without loading a DLL or making a callback.
    source_tree = ast.parse((ROOT / "utils/setup_background_runtime.py").read_text(encoding="utf-8"))
    classes = [node for node in ast.walk(source_tree) if isinstance(node, ast.ClassDef)]
    namespace = dict(ctypes=ctypes, wt=wt, callback_type=ctypes.c_void_p)
    exec(compile(ast.Module(body=classes), "native structures only", "exec"), namespace)
    assert ctypes.sizeof(namespace["Startup"]) == 24
    assert ctypes.sizeof(namespace["WindowClass"]) == 80
    assert ctypes.sizeof(namespace["Paint"]) == 72
    assert ctypes.sizeof(namespace["ProcessEntry"]) == 568
    with tempfile.TemporaryDirectory(prefix="setup-background-check-", dir=str(ROOT / "build")) as temp:
        base = Path(temp)
        image = base / "中文背景.png"
        data = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jB1sAAAAASUVORK5CYII=")
        image.write_bytes(data)
        helper = base / "fixture-helper.exe"
        helper.write_bytes(b"fixture only; never executable")
        reader = definitions("sysprep/wallpaper.py", dict(Path=Path, hashlib=hashlib, os=os))["read_wallpaper"]
        stage = definitions("sysprep/setup_background.py", dict(Path=Path, hashlib=hashlib, json=json,
                            shutil=shutil, uuid=uuid, read_wallpaper=reader,
                            subprocess=SimpleNamespace(list2cmdline=subprocess.list2cmdline)))
        entry = base / 'fixture-entry.exe'
        entry.write_bytes(b'MZ fixture only; not executable')
        windows = base / "Windows"
        planned = stage["prepare_background"](str(image), True, windows)
        assert not windows.exists()
        assert planned == "test-only"
        staged = stage["prepare_background"](str(image), False, windows, helper, entry)
        folders = list((windows / "Setup/JY Sysprep/Background").iterdir())
        # Only the folder name is returned: no path, drive letter or command.
        assert len(folders) == 1 and staged == folders[0].name and len(staged) == 32
        folder = folders[0]
        assert (folder / "display.exe").read_bytes() == helper.read_bytes()
        assert (folder / "background.png").read_bytes() == data
        assert (folder / 'entry.exe').read_bytes() == entry.read_bytes()
        assert not (folder / 'early.cmd').exists()
        runtime["os"] = SimpleNamespace(environ={"WINDIR": str(windows)})
        result, seconds = runtime["load_settings"](folder)
        assert result == folder / "background.png" and seconds == 900
        (folder / "background.png").write_bytes(b"changed")
        try: runtime["load_settings"](folder)
        except RuntimeError: pass
        else: raise AssertionError("Tampered image accepted")
        settings = json.loads((folder / "settings.json").read_text())
        settings["image"] = "../outside.png"
        (folder / "settings.json").write_text(json.dumps(settings))
        try: runtime["load_settings"](folder)
        except RuntimeError: pass
        else: raise AssertionError("Path traversal accepted")
        # Exercise only the bootstrap with a stub Popen and guarded imports.
        settings["image"] = "background.png"
        (folder / "settings.json").write_text(json.dumps(settings))
        (folder / "background.png").write_bytes(data)
        events, starts, imported = [], [], []
        runtime["log"] = lambda stage, **details: events.append(stage)
        runtime["setup_in_progress"] = lambda: True
        runtime["sys"] = SimpleNamespace(executable=str(folder / "display.exe"), version_info=(3, 6), _MEIPASS=str(base))
        def start(command, **kwargs):
            assert kwargs["close_fds"] is False
            assert all(kwargs[name] == -3 for name in ("stdin", "stdout", "stderr"))
            assert kwargs["creationflags"] & 0x01000000
            starts.append(command)
            return SimpleNamespace(pid=1234)
        runtime["subprocess"] = SimpleNamespace(Popen=start, DEVNULL=-3)
        def guarded_import(name, *args, **kwargs):
            if name != "sysprep.admin_job": raise RuntimeError("Forbidden import " + name)
            imported.append(name)
            return SimpleNamespace(independent_environment=lambda environment, bundle: dict(environment))
        runtime["__builtins__"] = dict(vars(builtins), __import__=guarded_import)
        released = []
        runtime["release_respecialize_entry"] = lambda path: released.append(Path(path)) or False
        assert runtime["launch"]() == 0
        assert len(starts) == 1 and "display_launched" in events and released == [folder]
        # Early entry: shows in-process (no second unpacking), tolerates the
        # second call of the same boot, and stays away after an orderly close.
        shown = []
        from datetime import datetime
        runtime["datetime"] = datetime
        runtime["show_image"] = lambda path, seconds, preview_mode, folder=None: shown.append((path, folder)) or 0
        runtime["os"] = SimpleNamespace(environ={"WINDIR": str(windows)}, getpid=lambda: 4321)
        assert runtime["launch"](early=True) == 0 and runtime["early_launch"]() == 0
        assert shown == [(folder / "background.png", folder)] * 2 and len(starts) == 1
        assert (folder / "early-display-attempted.json").is_file() and released == [folder] * 3
        (folder / "display-ended.json").write_text("{}")
        assert runtime["early_launch"]() == 0 and len(shown) == 2 and events[-1] == "launch_skipped"
        (folder / "display-ended.json").unlink()
        # The RunSynchronous bootstrap still defers to an earlier attempt.
        assert runtime["launch"]() == 0 and len(starts) == 1 and events[-1] == "launch_skipped"
        (folder / "early-display-attempted.json").unlink()
        def failed_start(*args, **kwargs): raise OSError("simulated breakaway denial")
        runtime["subprocess"] = SimpleNamespace(Popen=failed_start, DEVNULL=-3)
        assert runtime["launch"]() == 0 and events[-1] == "launch_skipped"
        assert imported == ["sysprep.admin_job", "sysprep.admin_job"]
    result = dict(sourceSyntaxPassed=True, aspectCoverGeometryPassed=True, win64StructureSizesPassed=True,
                  testModeDoesNotStage=True, stagedImageAndHelperVerified=True,
                  imageTamperingAndTraversalRejected=True,
                  python36StdioLaunchContractPassed=True, bootstrapFailureReturnsSuccess=True,
                  earlyEntryShowsInProcessOncePerBoot=True, respecializeSafetyNetInvoked=True,
                  ownWindowPositionWithoutActivationPassed=True,
                  fullImageContainGeometryPassed=True, displayResolutionChangeFixturePassed=True,
                  windowsApiCalled=False, executableStarted=False, subprocessStarted=False,
                  actualStartupDisplayValidated=False, crossVersionVmValidationPassed=False)
    (ROOT / "docs/SETUP-BACKGROUND-CHECK.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    check()
