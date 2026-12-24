"""Isolated fixtures only: no real registry, Windows API, or subprocess calls."""
import ast
import base64
import builtins
import hashlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import uuid

ROOT = Path(__file__).absolute().parents[1]


def definitions(relative, namespace):
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8-sig"))
    tree.body = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.Assign))]
    exec(compile(tree, relative, "exec"), namespace)
    return namespace


class Key:
    def __init__(self, path): self.path = path
    def __enter__(self): return self
    def __exit__(self, *args): pass


class Registry:
    HKEY_LOCAL_MACHINE, HKEY_CURRENT_USER, HKEY_USERS = "LM", "CU", "U"
    KEY_READ, KEY_SET_VALUE, REG_DWORD = 1, 2, 4
    def __init__(self, default):
        self.default, self.data, self.fail_write, self.failed_once = default, {}, False, False
    def OpenKey(self, parent, path): return Key(parent + "\\" + path)
    CreateKeyEx = lambda self, parent, path, *args: Key(parent + "\\" + path)
    def QueryValueEx(self, key, name):
        if name == "Default": return str(self.default), 1
        try: return self.data[(key.path, name)]
        except KeyError: raise FileNotFoundError(name)
    def SetValueEx(self, key, name, reserved, kind, value):
        if self.fail_write and key.path.startswith("U\\") and not self.failed_once:
            self.failed_once = True
            raise OSError("simulated template write failure")
        self.data[(key.path, name)] = value, kind
    def DeleteValue(self, key, name):
        if (key.path, name) not in self.data: raise FileNotFoundError(name)
        del self.data[(key.path, name)]
    def FlushKey(self, key): pass
    def CloseKey(self, key): pass


def check():
    with tempfile.TemporaryDirectory(prefix="personalization-check-", dir=str(ROOT / "build")) as temp:
        base = Path(temp)
        image = base / "中文 & picture.png"
        png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jB1sAAAAASUVORK5CYII=")
        image.write_bytes(png)
        wall = definitions("sysprep/wallpaper.py", dict(Path=Path, hashlib=hashlib, os=os))
        windows = base / "Windows"
        xml_path = wall["prepare_wallpaper"](str(image), True, windows)
        assert not windows.exists() and xml_path.startswith("%WINDIR%\\")
        assert wall["prepare_wallpaper"](str(image), False, windows) == xml_path
        staged = list(windows.rglob("*.png"))[0]
        assert staged.read_bytes() == png and image.read_bytes() == png
        assert wall["prepare_wallpaper"](str(image), False, windows) == xml_path
        staged.write_bytes(b"unrelated conflicting content")
        try: wall["prepare_wallpaper"](str(image), False, windows)
        except RuntimeError: pass
        else: raise AssertionError("Overwrote conflicting wallpaper")
        assert staged.read_bytes() == b"unrelated conflicting content"
        image.write_bytes(b"not a PNG")
        try: wall["read_wallpaper"](str(image))
        except ValueError: pass
        else: raise AssertionError("Accepted invalid image")

        default = base / "Users/Default"
        default.mkdir(parents=True)
        (default / "NTUSER.DAT").write_bytes(b"fixture, not a real registry hive")
        logs = base / "Logs"
        reg = Registry(default)
        calls = []
        def command(args, **kwargs):
            assert args[1] in ("load", "unload") and args[2].startswith("HKU\\JYSpotlight_")
            calls.append(args[1])
        logger = SimpleNamespace(info=lambda *args: None, warning=lambda *args: None)
        imports = {"winreg": reg, "subprocess": SimpleNamespace(PIPE=-1),
                   "core.logger": SimpleNamespace(logger=logger),
                   "core.log_paths": SimpleNamespace(log_directory=lambda: logs),
                   "sysprep.paths": SimpleNamespace(system_executable=lambda name: base / name),
                   "utils.system_process": SimpleNamespace(run_system_command=command)}
        def guarded_import(name, *args, **kwargs):
            if name not in imports: raise RuntimeError("Forbidden import " + name)
            return imports[name]
        namespace = dict(Path=Path, os=os, uuid=uuid, json=json,
                         __builtins__=dict(vars(builtins), __import__=guarded_import))
        policy = definitions("sysprep/spotlight.py", namespace)
        ten = SimpleNamespace(family="Windows 10", build=19045, is_server=False)
        eleven = SimpleNamespace(family="Windows 11", build=26100, is_server=False)
        assert len(policy["spotlight_values"](ten)) == 1
        assert len(policy["spotlight_values"](eleven)) == 2
        for context in (SimpleNamespace(family="Windows 10", build=10240),
                        SimpleNamespace(family="Windows Server 2025", is_server=True),
                        SimpleNamespace(family="Windows Vista")):
            assert policy["apply_spotlight"](context) is None
        backup = Path(policy["apply_spotlight"](eleven))
        assert calls == ["load", "unload"]
        assert len(reg.data) == 4 and all(value == (1, 4) for value in reg.data.values())
        assert len(json.loads(backup.read_text())["policies"]) == 2
        reg.data.clear()
        reg.fail_write = True
        try: policy["apply_spotlight"](eleven)
        except OSError: pass
        else: raise AssertionError("Registry failure did not stop workflow")
        assert reg.data == {} and calls[-1] == "unload"
    report = dict(wallpaperTestModeDoesNotStage=True, wallpaperCopyVerified=True,
                  wallpaperCollisionPreserved=True, invalidImageRejected=True,
                  windows10And11PoliciesCovered=True, unsupportedSystemsSkipped=True,
                  currentAndDefaultUserCovered=True, rollbackAndUnloadChecked=True,
                  realRegistryAccessed=False, subprocessStarted=False, applicationImported=False)
    (ROOT / "docs/ALPHA-0.6-PERSONALIZATION-CHECK.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    check()
