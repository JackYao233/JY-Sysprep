"""Read-only Windows regional catalogs. No subprocesses or application imports."""
import ctypes
from ctypes import wintypes
import struct
import json
import os
import subprocess
import sys


FIELDS = ("time_zone", "input_locale", "system_locale", "ui_language", "user_locale")


def fixture_settings(config):
    """GUI diagnostics use supplied data and never enumerate the host OS."""
    return dict(defaults={name: getattr(config, name) for name in FIELDS},
                choices={name: [(getattr(config, name), getattr(config, name))] for name in FIELDS},
                warnings=[])


class WindowsRegionalReader:
    def __init__(self):
        import winreg
        self.reg = winreg
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.GetLocaleInfoEx.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.LPWSTR, ctypes.c_int]
        self.kernel.GetLocaleInfoEx.restype = ctypes.c_int
        self.kernel.LCIDToLocaleName.argtypes = [wintypes.DWORD, wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD]
        self.kernel.LCIDToLocaleName.restype = ctypes.c_int

    def value(self, root, path, name, default=""):
        try:
            with self.reg.OpenKey(root, path) as key:
                return self.reg.QueryValueEx(key, name)[0]
        except OSError:
            return default

    def subkeys(self, path):
        with self.reg.OpenKey(self.reg.HKEY_LOCAL_MACHINE, path) as key:
            return [self.reg.EnumKey(key, i) for i in range(self.reg.QueryInfoKey(key)[0])]

    def indirect(self, text):
        if not text.startswith("@"):
            return text
        shell = ctypes.WinDLL("shlwapi", use_last_error=True)
        shell.SHLoadIndirectString.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.UINT, wintypes.LPVOID]
        shell.SHLoadIndirectString.restype = ctypes.c_long
        buffer = ctypes.create_unicode_buffer(1024)
        return buffer.value if shell.SHLoadIndirectString(text, buffer, len(buffer), None) == 0 else ""

    def locale_name(self, identifier):
        buffer = ctypes.create_unicode_buffer(85)
        return buffer.value if self.kernel.LCIDToLocaleName(identifier, buffer, len(buffer), 0) else ""

    def locale_label(self, name):
        buffer = ctypes.create_unicode_buffer(256)
        label = buffer.value if self.kernel.GetLocaleInfoEx(name, 2, buffer, len(buffer)) else ""
        return "{} — {}".format(label, name) if label else name

    def default_locale(self, function):
        callback = getattr(self.kernel, function)
        callback.argtypes = [wintypes.LPWSTR, ctypes.c_int]
        callback.restype = ctypes.c_int
        buffer = ctypes.create_unicode_buffer(85)
        if not callback(buffer, len(buffer)):
            raise ctypes.WinError(ctypes.get_last_error())
        return buffer.value

    def time_zones(self):
        path = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Time Zones"
        current_path = r"SYSTEM\CurrentControlSet\Control\TimeZoneInformation"
        current = self.value(self.reg.HKEY_LOCAL_MACHINE, current_path, "TimeZoneKeyName").rstrip("\0")
        standard = self.value(self.reg.HKEY_LOCAL_MACHINE, current_path, "StandardName")
        rows = []
        for name in self.subkeys(path):
            sub = path + "\\" + name
            display = self.value(self.reg.HKEY_LOCAL_MACHINE, sub, "Display", name)
            mui = self.value(self.reg.HKEY_LOCAL_MACHINE, sub, "MUI_Display")
            label = (self.indirect(mui) if mui else "") or display
            data = self.value(self.reg.HKEY_LOCAL_MACHINE, sub, "TZI", b"")
            offset = -struct.unpack_from("<l", data)[0] if len(data) >= 4 else 0
            rows.append((offset, name, "{} — {}".format(label, name)))
            if not current:
                mui_std = self.value(self.reg.HKEY_LOCAL_MACHINE, sub, "MUI_Std")
                candidates = [self.value(self.reg.HKEY_LOCAL_MACHINE, sub, "Std")]
                if mui_std:
                    candidates.append(self.indirect(mui_std))
                if standard and standard in candidates:
                    current = name
        if not current:
            raise RuntimeError("无法确定当前 Windows 时区。")
        return [(name, label) for offset, name, label in sorted(rows)], current

    def locales(self):
        names = []
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.LPWSTR, wintypes.DWORD, wintypes.LPARAM)
        def collect(name, flags, parameter):
            if not flags & 0x10:  # Exclude neutral language-only cultures.
                names.append(name)
            return True
        callback = callback_type(collect)
        self.kernel.EnumSystemLocalesEx.argtypes = [callback_type, wintypes.DWORD, wintypes.LPARAM, wintypes.LPVOID]
        self.kernel.EnumSystemLocalesEx.restype = wintypes.BOOL
        if not self.kernel.EnumSystemLocalesEx(callback, 0, 0, None):
            raise ctypes.WinError(ctypes.get_last_error())
        return self.locale_choices(names)

    def locale_choices(self, names):
        return sorted(((name, self.locale_label(name)) for name in set(names) if name), key=lambda pair: pair[1].casefold())

    def system_locales(self):
        names = []
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.LPWSTR)
        def collect(identifier):
            names.append(self.locale_name(int(identifier, 16)))
            return True
        callback = callback_type(collect)
        self.kernel.EnumSystemLocalesW.argtypes = [callback_type, wintypes.DWORD]
        self.kernel.EnumSystemLocalesW.restype = wintypes.BOOL
        if not self.kernel.EnumSystemLocalesW(callback, 1):  # LCID_INSTALLED
            raise ctypes.WinError(ctypes.get_last_error())
        return self.locale_choices(names)

    def ui_languages(self):
        names = []
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.LPWSTR, wintypes.LPARAM)
        def collect(name, parameter):
            names.append(name)
            return True
        callback = callback_type(collect)
        self.kernel.EnumUILanguagesW.argtypes = [callback_type, wintypes.DWORD, wintypes.LPARAM]
        self.kernel.EnumUILanguagesW.restype = wintypes.BOOL
        if not self.kernel.EnumUILanguagesW(callback, 8, 0):  # MUI_LANGUAGE_NAME; licensed languages
            raise ctypes.WinError(ctypes.get_last_error())
        self.kernel.GetUserDefaultUILanguage.restype = wintypes.WORD
        current = self.locale_name(self.kernel.GetUserDefaultUILanguage())
        return self.locale_choices(names + [current]), current

    def keyboards(self):
        path = r"SYSTEM\CurrentControlSet\Control\Keyboard Layouts"
        default = self.value(self.reg.HKEY_CURRENT_USER, r"Control Panel\International\User Profile", "InputMethodOverride")
        if not default and tuple(sys.getwindowsversion()[:2]) >= (6, 2):
            # Modern IMEs use TSF GUIDs, not necessarily a legacy KLID.
            # These built-in cmdlets read settings only; older Windows uses
            # the registry/KLID path below and requires no PowerShell module.
            from utils.system_process import run_system_command
            command = os.path.join(os.environ["SystemRoot"], "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
            script = ("[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false);"
                      "$ErrorActionPreference='Stop';"
                      "$tip=(Get-WinDefaultInputMethodOverride).InputMethodTip;"
                      "if(-not $tip){$tip=@((Get-WinUserLanguageList)[0].InputMethodTips)[0]};"
                      "ConvertTo-Json -InputObject $tip -Compress")
            try:
                output = run_system_command([command, "-NoProfile", "-NonInteractive", "-Command", script],
                                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                            stderr=subprocess.PIPE, check=True, timeout=15,
                                            creationflags=0x08000000)
                default = json.loads(output.stdout.decode("utf-8-sig").strip()) or ""
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        if not default:
            layout = self.value(self.reg.HKEY_CURRENT_USER, r"Keyboard Layout\Preload", "1")
            layout = self.value(self.reg.HKEY_CURRENT_USER, r"Keyboard Layout\Substitutes", layout, layout)
            if not layout:
                buffer = ctypes.create_unicode_buffer(9)
                self.kernel.GetKeyboardLayoutNameW.argtypes = [wintypes.LPWSTR]
                self.kernel.GetKeyboardLayoutNameW.restype = wintypes.BOOL
                if not self.kernel.GetKeyboardLayoutNameW(buffer):
                    raise ctypes.WinError(ctypes.get_last_error())
                layout = buffer.value
            default = "{}:{}".format(layout[-4:], layout).upper()
        rows = []
        for layout in self.subkeys(path):
            if len(layout) != 8 or any(c not in "0123456789abcdefABCDEF" for c in layout):
                continue
            sub = path + "\\" + layout
            text = self.value(self.reg.HKEY_LOCAL_MACHINE, sub, "Layout Text", layout)
            mui = self.value(self.reg.HKEY_LOCAL_MACHINE, sub, "Layout Display Name")
            label = (self.indirect(mui) if mui else "") or text
            code = "{}:{}".format(layout[-4:], layout).upper()
            rows.append((code, "{} — {}".format(label, code)))
        tip_root = r"SOFTWARE\Microsoft\CTF\TIP"
        try:
            tips = self.subkeys(tip_root)
        except OSError:
            tips = []
        for tip in tips:
            profiles = tip_root + "\\" + tip + r"\LanguageProfile"
            try:
                languages = self.subkeys(profiles)
            except OSError:
                continue
            for language in languages:
                try:
                    langid = int(language, 16)
                    profile_keys = self.subkeys(profiles + "\\" + language)
                except (OSError, ValueError):
                    continue
                for profile in profile_keys:
                    if not profile.startswith("{"):
                        continue
                    sub = profiles + "\\" + language + "\\" + profile
                    description = self.value(self.reg.HKEY_LOCAL_MACHINE, sub, "Description")
                    label = self.indirect(description) if description else ""
                    code = "{:04X}:{}{}".format(langid, tip, profile).upper()
                    rows.append((code, "{} — {}".format(label or self.locale_label(self.locale_name(langid)), code)))
        default = default.upper()
        return sorted(rows, key=lambda row: row[1].casefold()), default


def read_regional_settings():
    reader = WindowsRegionalReader()
    result = dict(defaults={}, choices={}, warnings=[])
    operations = {
        "time_zone": reader.time_zones,
        "input_locale": reader.keyboards,
        "system_locale": lambda: (reader.system_locales(), reader.default_locale("GetSystemDefaultLocaleName")),
        "user_locale": lambda: (reader.locales(), reader.default_locale("GetUserDefaultLocaleName")),
        "ui_language": reader.ui_languages,
    }
    for field, operation in operations.items():
        try:
            choices, current = operation()
            if not current or not choices:
                raise RuntimeError("系统未返回可用选项或当前值。")
            if current not in dict(choices):
                choices.insert(0, (current, "当前设置 — " + current))
            result["choices"][field] = choices
            result["defaults"][field] = current
        except (OSError, ValueError, RuntimeError) as error:
            result["warnings"].append("{}: {}".format(field, error))
            result["choices"][field] = []
            result["defaults"][field] = ""
    return result
