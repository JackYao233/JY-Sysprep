"""Experimental bounded image display. No policy, power or system-file patches."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def log(stage, **details):
    entry = dict(stage=stage, utc=datetime.utcnow().isoformat() + "Z", pid=os.getpid(), **details)
    roots = [Path(os.environ.get("ProgramData", os.environ.get("ALLUSERSPROFILE", "C:\\ProgramData"))) / "JY Sysprep/Logs",
             Path(tempfile.gettempdir()) / "JY Sysprep Logs"]
    for root in roots:
        try:
            root.mkdir(parents=True, exist_ok=True)
            with (root / ("setup-background-" + str(os.getpid()) + ".jsonl")).open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(entry, ensure_ascii=True) + "\n")
            return
        except OSError:
            continue


def load_settings(folder):
    folder = Path(folder)
    expected_parent = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Setup/JY Sysprep/Background"
    if folder.parent != expected_parent:
        raise RuntimeError("Background helper is not in its staged location")
    for parent in [folder] + list(folder.parents):
        if parent.is_symlink() or getattr(parent.lstat(), "st_file_attributes", 0) & 0x400:
            raise RuntimeError("Reparse points are not supported")
    settings_file = folder / "settings.json"
    if settings_file.stat().st_size > 8192 or settings_file.is_symlink():
        raise RuntimeError("Invalid background settings")
    settings = json.loads(settings_file.read_text(encoding="utf-8"))
    if settings.get("schema") != 1 or settings.get("image") not in ("background.jpg", "background.png", "background.bmp"):
        raise RuntimeError("Unknown background settings")
    seconds = settings.get("maxSeconds")
    if not isinstance(seconds, int) or not 1 <= seconds <= 900:
        raise RuntimeError("Invalid display timeout")
    image = folder / settings["image"]
    if image.is_symlink() or image.stat().st_size > 32 * 1024 * 1024:
        raise RuntimeError("Invalid background image")
    with image.open("rb") as stream:
        data = stream.read(32 * 1024 * 1024 + 1)
    if len(data) > 32 * 1024 * 1024 or hashlib.sha256(data).hexdigest() != settings.get("sha256"):
        raise RuntimeError("Background image checksum mismatch")
    return image, seconds


def cover_rect(width, height, image_width, image_height):
    if min(width, height, image_width, image_height) <= 0 or image_width * image_height > 64000000:
        raise ValueError("Unsupported image or display size")
    scale = max(width / image_width, height / image_height)
    drawn_width = max(width, int(image_width * scale + 0.5))
    drawn_height = max(height, int(image_height * scale + 0.5))
    return (width - drawn_width) // 2, (height - drawn_height) // 2, drawn_width, drawn_height


def fit_rect(width, height, image_width, image_height):
    if min(width, height, image_width, image_height) <= 0 or image_width * image_height > 64000000:
        raise ValueError("Unsupported image or display size")
    scale = min(width / image_width, height / image_height)
    drawn_width = min(width, max(1, int(image_width * scale + 0.5)))
    drawn_height = min(height, max(1, int(image_height * scale + 0.5)))
    return (width - drawn_width) // 2, (height - drawn_height) // 2, drawn_width, drawn_height


def caption_layout(width, height):
    """Where the native preparation text is repeated on top of the image.

    One centred line a little below the middle, sized with the display, like
    the native splash. Returns (font pixel height, band left, top, right, bottom).
    """
    if min(width, height) <= 0:
        raise ValueError("Unsupported display size")
    size = max(18, min(96, height // 36))
    top = int(height * 0.66)
    return size, 0, max(0, top - 4), width, min(height, top + size * 2 + 4)


CAPTION_FONTS = ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "Tahoma")
CAPTION_HALO_COLOUR = 0x1A000000  # black at about 10% per copy


def caption_halo(size):
    """Offsets of the faint dark copies that build the soft halo behind the text.

    A filled disc whose radius grows with the font, shifted one pixel down so
    the halo reads as a gentle shadow. Copies overlap most near the glyphs and
    thin out towards the edge, which is what makes the edge soft.
    """
    radius = max(2, min(8, int(size / 10 + 0.5)))
    return [(dx, dy + 1) for dx in range(-radius, radius + 1) for dy in range(-radius, radius + 1)
            if dx * dx + dy * dy <= radius * radius]


def setup_in_progress():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\Setup", 0, winreg.KEY_QUERY_VALUE) as key:
            return winreg.QueryValueEx(key, "SystemSetupInProgress")[0] == 1
    except OSError:
        return False


def release_respecialize_entry(folder):
    """Safety net: never leave RespecializeCmdLine pointing at the staged entry.

    The native entry restores the stock value itself, in both of its roles;
    this covers a boot in which Windows skipped the respecialize command.
    """
    import winreg
    command = subprocess.list2cmdline([str(Path(folder) / "entry.exe")]) + " /respecialize"
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\Setup", 0,
                        winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as key:
        try:
            value, kind = winreg.QueryValueEx(key, "RespecializeCmdLine")
        except OSError:
            return False
        if kind != winreg.REG_SZ or not isinstance(value, str) or value.casefold() != command.casefold():
            return False
        winreg.SetValueEx(key, "RespecializeCmdLine", 0, winreg.REG_SZ, r"Sysprep\sysprep.exe /respecialize /quiet")
        return True


def early_launch():
    """Started by the native entry, which never waits for this process.

    The entry runs twice in one boot on current Windows: first in place of
    RespecializeCmdLine (before device preparation), then in place of CmdLine.
    The image is shown directly in this process to save a second unpacking of
    the helper; the second call finds the first image still alive and leaves.
    """
    try:
        folder = Path(sys.executable).parent
        image, seconds = load_settings(folder)
        if not setup_in_progress():
            log("launch_skipped", reason="not_in_setup")
            return 0
        try:
            if release_respecialize_entry(folder):
                log("respecialize_entry_released")
        except Exception as error:
            log("respecialize_entry_release_unavailable", error=str(error))
        if (folder / "display-ended.json").exists():
            log("launch_skipped", reason="display_already_ended")
            return 0
        try:
            with (folder / "early-display-attempted.json").open("x", encoding="utf-8") as stream:
                json.dump(dict(pid=os.getpid(), utc=datetime.utcnow().isoformat() + "Z"), stream)
        except FileExistsError:
            pass
        log("early_entry_reached")
        return show_image(image, seconds, preview_mode=False, folder=folder)
    except Exception as error:
        log("display_failed_open", error=str(error))
        return 0


def launch(early=False):
    # Windows waits for this bootstrap only, never for the display's lifetime.
    if early:
        return early_launch()
    try:
        image, seconds = load_settings(Path(sys.executable).parent)
        marker = Path(sys.executable).parent / "early-display-attempted.json"
        try:
            if release_respecialize_entry(Path(sys.executable).parent):
                log("respecialize_entry_released")
        except Exception as error:
            log("respecialize_entry_release_unavailable", error=str(error))
        if marker.exists():
            log("launch_skipped", reason="early_display_already_attempted")
            return 0
        if not setup_in_progress():
            log("launch_skipped", reason="not_in_setup")
            return 0
        from sysprep.admin_job import independent_environment
        environment = independent_environment(os.environ, getattr(sys, "_MEIPASS", None))
        try:
            child = subprocess.Popen([sys.executable, "--setup-background-display"],
                                     env=environment, close_fds=sys.version_info >= (3, 7),
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=0x08000000 | 0x01000000)
        except OSError as error:
            log("launch_skipped", reason="independent_process_unavailable", error=str(error))
            return 0
        log("display_launched", childPid=child.pid, maxSeconds=seconds)
    except Exception as error:
        log("launch_failed_open", error=str(error))
    return 0


def preview(source):
    try:
        from sysprep.wallpaper import read_wallpaper
        read_wallpaper(source)
        return show_image(Path(source), 20, preview_mode=True)
    except Exception as error:
        log("preview_failed", error=str(error))
        try:
            import ctypes
            from ctypes import wintypes as wt
            user = ctypes.WinDLL("user32", use_last_error=True)
            user.MessageBoxW.argtypes = [wt.HWND, wt.LPCWSTR, wt.LPCWSTR, wt.UINT]
            user.MessageBoxW(None, "预览未完成：\n" + str(error), "JY 部署背景预览", 0x10)
        except Exception:
            pass
        return 0


def display():
    try:
        image, seconds = load_settings(Path(sys.executable).parent)
        if not setup_in_progress():
            log("display_skipped", reason="not_in_setup")
            return 0
        return show_image(image, seconds, preview_mode=False, folder=Path(sys.executable).parent)
    except Exception as error:
        log("display_failed_open", error=str(error))
        return 0


def position_image(user, window, width, height):
    # Only our own image window; never activate it or change another window.
    if not user.SetWindowPos(window, -1, 0, 0, width, height, 0x0010 | 0x0040):
        raise RuntimeError("Unable to position the image window")


def sync_image_size(user, window, previous):
    size = (user.GetSystemMetrics(0), user.GetSystemMetrics(1))
    if min(size) <= 0 or max(size) > 32768:
        raise RuntimeError("Invalid current display dimensions")
    position_image(user, window, *size)
    if size != previous:
        if not user.InvalidateRect(window, None, False):
            raise RuntimeError("Unable to repaint after a display size change")
    return size


def show_image(image_path, seconds, preview_mode, folder=None):
    import ctypes
    from ctypes import wintypes as wt
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    # This role needs system GDI+, not the frozen app's older private CRT.
    # Only this disposable display process changes its DLL search path.
    kernel.SetDllDirectoryW.argtypes = [wt.LPCWSTR]
    if not kernel.SetDllDirectoryW(None):
        raise ctypes.WinError(ctypes.get_last_error())
    user = ctypes.WinDLL("user32", use_last_error=True)
    gdip = ctypes.WinDLL(str(Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32/gdiplus.dll"), use_last_error=True)
    kernel.GetCurrentProcessId.restype = wt.DWORD
    kernel.GetCurrentThreadId.restype = wt.DWORD
    kernel.ProcessIdToSessionId.argtypes = [wt.DWORD, ctypes.POINTER(wt.DWORD)]
    kernel.WTSGetActiveConsoleSessionId.restype = wt.DWORD
    kernel.GetModuleHandleW.argtypes = [wt.LPCWSTR]
    kernel.GetModuleHandleW.restype = wt.HINSTANCE
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    user.GetProcessWindowStation.restype = wt.HANDLE
    user.GetThreadDesktop.argtypes = [wt.DWORD]
    user.GetThreadDesktop.restype = wt.HANDLE
    user.OpenInputDesktop.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    user.OpenInputDesktop.restype = wt.HANDLE
    user.SetThreadDesktop.argtypes = [wt.HANDLE]
    user.CloseDesktop.argtypes = [wt.HANDLE]
    user.GetUserObjectInformationW.argtypes = [wt.HANDLE, ctypes.c_int, wt.LPVOID, wt.DWORD, ctypes.POINTER(wt.DWORD)]
    session = wt.DWORD()
    if not kernel.ProcessIdToSessionId(kernel.GetCurrentProcessId(), ctypes.byref(session)):
        raise ctypes.WinError(ctypes.get_last_error())
    def object_name(handle):
        value, size = ctypes.create_unicode_buffer(512), wt.DWORD()
        if not user.GetUserObjectInformationW(handle, 2, value, ctypes.sizeof(value), ctypes.byref(size)):
            return ""
        return value.value
    station = object_name(user.GetProcessWindowStation())
    console = kernel.WTSGetActiveConsoleSessionId()
    log("context", session=session.value, consoleSession=console, windowStation=station, preview=preview_mode)
    if station.casefold() != "winsta0" or session.value == 0 or (not preview_mode and session.value != console):
        log("display_skipped", reason="noninteractive_session")
        return 0
    old_desktop = user.GetThreadDesktop(kernel.GetCurrentThreadId())
    inherited_name = object_name(old_desktop)
    desktop = user.OpenInputDesktop(0, False, 0x0001 | 0x0002 | 0x0080)
    if not desktop:
        raise ctypes.WinError(ctypes.get_last_error())
    input_name = object_name(desktop)
    name = input_name if preview_mode else inherited_name
    log("desktop_context", inheritedDesktop=inherited_name, inputDesktop=input_name,
        renderDesktop=name, strategy="input_preview" if preview_mode else "inherited_setup")
    if not name:
        user.CloseDesktop(desktop)
        raise RuntimeError('Unable to identify the inherited setup desktop')
    if preview_mode and input_name.casefold() != "default":
        user.CloseDesktop(desktop)
        log("preview_skipped", reason="not_default_desktop")
        return 0
    if preview_mode and not user.SetThreadDesktop(desktop):
        error = ctypes.WinError(ctypes.get_last_error())
        user.CloseDesktop(desktop)
        raise error

    class Startup(ctypes.Structure):
        _fields_ = [("version", wt.UINT), ("debug", wt.LPVOID), ("suppressThread", wt.BOOL), ("suppressExternalCodecs", wt.BOOL)]
    gdip.GdiplusStartup.argtypes = [ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(Startup), wt.LPVOID]
    gdip.GdiplusShutdown.argtypes = [ctypes.c_size_t]
    gdip.GdipLoadImageFromFile.argtypes = [wt.LPCWSTR, ctypes.POINTER(wt.LPVOID)]
    gdip.GdipGetImageWidth.argtypes = [wt.LPVOID, ctypes.POINTER(wt.UINT)]
    gdip.GdipGetImageHeight.argtypes = [wt.LPVOID, ctypes.POINTER(wt.UINT)]
    gdip.GdipDisposeImage.argtypes = [wt.LPVOID]
    gdip.GdipCreateFromHDC.argtypes = [wt.HDC, ctypes.POINTER(wt.LPVOID)]
    gdip.GdipDeleteGraphics.argtypes = [wt.LPVOID]
    gdip.GdipGraphicsClear.argtypes = [wt.LPVOID, wt.DWORD]
    gdip.GdipDrawImageRectI.argtypes = [wt.LPVOID, wt.LPVOID, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    # Plain GDI for the off-screen frame and the one line of text on top of it.
    gdi = ctypes.WinDLL("gdi32", use_last_error=True)
    gdi.CreateCompatibleDC.argtypes = [wt.HDC]
    gdi.CreateCompatibleDC.restype = wt.HDC
    gdi.CreateCompatibleBitmap.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]
    gdi.CreateCompatibleBitmap.restype = wt.HANDLE
    gdi.SelectObject.argtypes = [wt.HDC, wt.HANDLE]
    gdi.SelectObject.restype = wt.HANDLE
    gdi.DeleteObject.argtypes = [wt.HANDLE]
    gdi.DeleteDC.argtypes = [wt.HDC]
    gdi.BitBlt.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                           wt.HDC, ctypes.c_int, ctypes.c_int, wt.DWORD]
    gdi.BitBlt.restype = wt.BOOL
    # GDI+ text: antialiased with real alpha, and with font fallback for any script.
    class RectF(ctypes.Structure):
        _fields_ = [("x", ctypes.c_float), ("y", ctypes.c_float), ("width", ctypes.c_float), ("height", ctypes.c_float)]
    gdip.GdipCreateFontFamilyFromName.argtypes = [wt.LPCWSTR, wt.LPVOID, ctypes.POINTER(wt.LPVOID)]
    gdip.GdipDeleteFontFamily.argtypes = [wt.LPVOID]
    gdip.GdipCreateFont.argtypes = [wt.LPVOID, ctypes.c_float, ctypes.c_int, ctypes.c_int, ctypes.POINTER(wt.LPVOID)]
    gdip.GdipDeleteFont.argtypes = [wt.LPVOID]
    gdip.GdipCreateStringFormat.argtypes = [ctypes.c_int, wt.WORD, ctypes.POINTER(wt.LPVOID)]
    gdip.GdipSetStringFormatAlign.argtypes = [wt.LPVOID, ctypes.c_int]
    gdip.GdipSetStringFormatTrimming.argtypes = [wt.LPVOID, ctypes.c_int]
    gdip.GdipDeleteStringFormat.argtypes = [wt.LPVOID]
    gdip.GdipCreateSolidFill.argtypes = [wt.DWORD, ctypes.POINTER(wt.LPVOID)]
    gdip.GdipDeleteBrush.argtypes = [wt.LPVOID]
    gdip.GdipSetTextRenderingHint.argtypes = [wt.LPVOID, ctypes.c_int]
    gdip.GdipDrawString.argtypes = [wt.LPVOID, wt.LPCWSTR, ctypes.c_int, wt.LPVOID, ctypes.POINTER(RectF),
                                    wt.LPVOID, wt.LPVOID]
    token, image, window = ctypes.c_size_t(), wt.LPVOID(), None
    observer = None
    class_name = "JYSetupBackground_" + str(os.getpid())
    registered = False
    module = kernel.GetModuleHandleW(None)
    kernel.CreateMutexW.argtypes = [wt.LPVOID, wt.BOOL, wt.LPCWSTR]
    kernel.CreateMutexW.restype = wt.HANDLE
    kernel.OpenEventW.argtypes = [wt.DWORD, wt.BOOL, wt.LPCWSTR]
    kernel.OpenEventW.restype = wt.HANDLE
    kernel.SetEvent.argtypes = [wt.HANDLE]
    try:
        if not preview_mode:
            # One image per session. Held until this process ends, so the
            # second entry call of the same boot leaves the first image alone.
            ctypes.set_last_error(0)
            instance = kernel.CreateMutexW(None, False, "Local\\JYSetupBackgroundDisplay")
            if instance and ctypes.get_last_error() == 183:
                log("display_skipped", reason="already_displaying")
                return 0
        try:
            user.SetProcessDPIAware()
        except AttributeError:
            pass
        if gdip.GdiplusStartup(ctypes.byref(token), ctypes.byref(Startup(1, None, False, True)), None):
            raise RuntimeError("GDI+ startup failed")
        if gdip.GdipLoadImageFromFile(str(image_path), ctypes.byref(image)):
            raise RuntimeError("Windows could not decode the selected image")
        iw, ih = wt.UINT(), wt.UINT()
        if gdip.GdipGetImageWidth(image, ctypes.byref(iw)) or gdip.GdipGetImageHeight(image, ctypes.byref(ih)):
            raise RuntimeError("Unable to read image dimensions")
        width, height = user.GetSystemMetrics(0), user.GetSystemMetrics(1)
        fit_rect(width, height, iw.value, ih.value)  # Validate before creating a window.
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        class WindowClass(ctypes.Structure):
            _fields_ = [("size", wt.UINT), ("style", wt.UINT), ("procedure", callback_type),
                        ("classExtra", ctypes.c_int), ("windowExtra", ctypes.c_int),
                        ("instance", wt.HINSTANCE), ("icon", wt.HANDLE), ("cursor", wt.HANDLE),
                        ("brush", wt.HBRUSH), ("menu", wt.LPCWSTR), ("name", wt.LPCWSTR), ("smallIcon", wt.HANDLE)]
        class Paint(ctypes.Structure):
            _fields_ = [("dc", wt.HDC), ("erase", wt.BOOL), ("rect", wt.RECT),
                        ("restore", wt.BOOL), ("update", wt.BOOL), ("reserved", wt.BYTE * 32)]
        user.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        user.DefWindowProcW.restype = ctypes.c_ssize_t
        user.RegisterClassExW.argtypes = [ctypes.POINTER(WindowClass)]
        user.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                                       ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
        user.CreateWindowExW.restype = wt.HWND
        user.DestroyWindow.argtypes = [wt.HWND]
        user.IsWindow.argtypes = [wt.HWND]
        user.BeginPaint.argtypes = [wt.HWND, ctypes.POINTER(Paint)]
        user.BeginPaint.restype = wt.HDC
        user.EndPaint.argtypes = [wt.HWND, ctypes.POINTER(Paint)]
        user.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
        user.GetClientRect.restype = wt.BOOL
        user.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, wt.LPVOID]
        user.SetTimer.restype = ctypes.c_size_t
        user.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
        user.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_int, wt.UINT]
        user.SetWindowPos.restype = wt.BOOL
        user.UpdateWindow.argtypes = [wt.HWND]
        user.UpdateWindow.restype = wt.BOOL
        user.InvalidateRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT), wt.BOOL]
        user.IsWindowVisible.argtypes = [wt.HWND]
        user.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
        user.GetWindowLongW.restype = wt.LONG
        user.WindowFromPoint.argtypes = [wt.POINT]
        user.WindowFromPoint.restype = wt.HWND
        user.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
        user.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
        user.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
        user.DispatchMessageW.restype = ctypes.c_ssize_t
        user.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
        user.GetForegroundWindow.restype = wt.HWND
        user.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
        user.UnregisterClassW.argtypes = [wt.LPCWSTR, wt.HINSTANCE]
        start, original_foreground = time.monotonic(), user.GetForegroundWindow()
        if not preview_mode:
            if original_foreground:
                foreground_class = ctypes.create_unicode_buffer(256)
                user.GetClassNameW(original_foreground, foreground_class, len(foreground_class))
                if foreground_class.value == "#32770":
                    log("display_skipped", reason="existing_native_dialog")
                    return 0
            reason = exit_reason(kernel, user, session.value, input_name, object_name, original_foreground)
            if reason:
                log("display_skipped", reason=reason)
                return 0
        state = {"reason": "closed", "paints": 0, "paintStarted": False, "lastGeometry": None,
                 "heartbeat": 0, "captionFailed": False, "captionDrawn": False,
                 "cleanupPending": not preview_mode and folder is not None,
                 # The preview shows a sample so legibility on the chosen image can be judged.
                 "caption": "正在准备设备 35%（预览示例）" if preview_mode else ""}
        def draw_caption(graphics, client_width, client_height):
            """Repeat the native preparation text over the image. Strictly optional:
            any failure turns the text off and leaves the image as it was.

            Drawn like the native splash: thin white text, smooth edges. A soft
            dark halo (many faint copies around the text) replaces a hard
            outline, so it stays readable on bright pictures without looking heavy.
            """
            text = state["caption"]
            if not text or state["captionFailed"]:
                return
            family, font, layout, halo, fill = wt.LPVOID(), wt.LPVOID(), wt.LPVOID(), wt.LPVOID(), wt.LPVOID()
            try:
                size, left, top, right, bottom = caption_layout(client_width, client_height)
                # The system UI face for Chinese first; GDI+ falls back per glyph for other scripts.
                for name in CAPTION_FONTS:
                    if not gdip.GdipCreateFontFamilyFromName(name, None, ctypes.byref(family)):
                        break
                else:
                    raise RuntimeError("No caption font is available")
                if gdip.GdipCreateFont(family, float(size), 0, 2, ctypes.byref(font)):  # regular, pixels
                    raise RuntimeError("Unable to create the caption font")
                if gdip.GdipCreateStringFormat(0x1000, 0, ctypes.byref(layout)):  # single line
                    raise RuntimeError("Unable to create the caption layout")
                gdip.GdipSetStringFormatAlign(layout, 1)       # centred
                gdip.GdipSetStringFormatTrimming(layout, 3)    # ellipsis if ever too long
                gdip.GdipSetTextRenderingHint(graphics, 4)     # antialias, no ClearType fringes
                if (gdip.GdipCreateSolidFill(CAPTION_HALO_COLOUR, ctypes.byref(halo))
                        or gdip.GdipCreateSolidFill(0xFFFFFFFF, ctypes.byref(fill))):
                    raise RuntimeError("Unable to create the caption colours")
                for dx, dy in caption_halo(size):
                    area = RectF(left + dx, top + 4 + dy, right - left, bottom - top)
                    gdip.GdipDrawString(graphics, text, -1, font, ctypes.byref(area), layout, halo)
                area = RectF(left, top + 4, right - left, bottom - top)
                if gdip.GdipDrawString(graphics, text, -1, font, ctypes.byref(area), layout, fill):
                    raise RuntimeError("Unable to draw the caption")
                if not state["captionDrawn"]:
                    state["captionDrawn"] = True
                    log("caption_first_drawn", text=text, fontPixels=size, font=name, band=[left, top, right, bottom])
            except Exception as error:
                state["captionFailed"] = True
                log("caption_unavailable", error=str(error))
            finally:
                for brush in (halo, fill):
                    if brush:
                        gdip.GdipDeleteBrush(brush)
                if layout:
                    gdip.GdipDeleteStringFormat(layout)
                if font:
                    gdip.GdipDeleteFont(font)
                if family:
                    gdip.GdipDeleteFontFamily(family)
        heartbeat_seconds = (1, 3, 5, 10, 20, 40, 60, 120, 300, 600)
        def describe_window(handle):
            if not handle:
                return None
            value, owner = ctypes.create_unicode_buffer(256), wt.DWORD()
            user.GetClassNameW(handle, value, len(value))
            user.GetWindowThreadProcessId(handle, ctypes.byref(owner))
            return dict(handle=int(handle), windowClass=value.value, pid=owner.value)
        def visibility_record():
            centre = user.WindowFromPoint(wt.POINT(width // 2, height // 2))
            log("display_heartbeat", elapsed=round(time.monotonic() - start, 3),
                screen=[width, height], imageFit="contain",
                paintCount=state["paints"], windowVisible=bool(user.IsWindowVisible(window)),
                topmost=bool(user.GetWindowLongW(window, -20) & 0x00000008),
                centreHitOwnWindow=centre == window, centreWindow=describe_window(centre),
                foreground=describe_window(user.GetForegroundWindow()))
        def close(hwnd, reason):
            state["reason"] = reason
            user.DestroyWindow(hwnd)
        def refresh_geometry(hwnd):
            nonlocal width, height
            previous = (width, height)
            width, height = sync_image_size(user, hwnd, previous)
            if (width, height) != previous:
                log("display_size_changed", previous=list(previous), current=[width, height])
        @callback_type
        def procedure(hwnd, msg, wparam, lparam):
            try:
                if msg == 0x000f:
                    if not state["paintStarted"]:
                        state["paintStarted"] = True
                        log("first_paint_started")
                    paint = Paint()
                    dc = user.BeginPaint(hwnd, ctypes.byref(paint))
                    graphics = wt.LPVOID()
                    memory = bitmap = previous_bitmap = None
                    try:
                        client = wt.RECT()
                        if not user.GetClientRect(hwnd, ctypes.byref(client)):
                            raise RuntimeError("Unable to read current image client area")
                        client_width, client_height = client.right - client.left, client.bottom - client.top
                        if min(client_width, client_height) <= 0:
                            return 0
                        rectangle = fit_rect(client_width, client_height, iw.value, ih.value)
                        geometry = (client_width, client_height) + rectangle
                        if geometry != state["lastGeometry"]:
                            state["lastGeometry"] = geometry
                            log("image_geometry", client=[client_width, client_height],
                                image=[iw.value, ih.value], rectangle=list(rectangle), fit="contain")
                        # Compose the whole frame off screen and present it in one
                        # copy, so a caption change never flashes the picture.
                        # Without a buffer the frame is drawn directly, as before.
                        memory = gdi.CreateCompatibleDC(dc)
                        if memory:
                            bitmap = gdi.CreateCompatibleBitmap(dc, client_width, client_height)
                        if bitmap:
                            previous_bitmap = gdi.SelectObject(memory, bitmap)
                        target = memory if previous_bitmap else dc
                        if gdip.GdipCreateFromHDC(target, ctypes.byref(graphics)):
                            raise RuntimeError("Unable to create image graphics")
                        gdip.GdipGraphicsClear(graphics, 0xff000000)
                        if gdip.GdipDrawImageRectI(graphics, image, *rectangle):
                            raise RuntimeError("Unable to draw image")
                        draw_caption(graphics, client_width, client_height)
                        # Release GDI+ (flushing it) before the frame is copied to the window.
                        gdip.GdipDeleteGraphics(graphics)
                        graphics = wt.LPVOID()
                        if previous_bitmap and not gdi.BitBlt(dc, 0, 0, client_width, client_height,
                                                              memory, 0, 0, 0x00CC0020):
                            raise RuntimeError("Unable to present the image frame")
                    finally:
                        if graphics:
                            gdip.GdipDeleteGraphics(graphics)
                        if previous_bitmap:
                            gdi.SelectObject(memory, previous_bitmap)
                        if bitmap:
                            gdi.DeleteObject(bitmap)
                        if memory:
                            gdi.DeleteDC(memory)
                        user.EndPaint(hwnd, ctypes.byref(paint))
                    state["paints"] += 1
                    if state["paints"] == 1:
                        log("first_paint_completed", elapsed=round(time.monotonic() - start, 3))
                        if not preview_mode:
                            # Lets the native entry start Windows' own stage
                            # only once the image is really on screen.
                            ready = kernel.OpenEventW(0x0002, False, "Local\\JYSetupBackgroundReady")
                            if ready:
                                kernel.SetEvent(ready)
                                kernel.CloseHandle(ready)
                            log("ready_signal", delivered=bool(ready))
                    return 0
                if msg == 0x0113:
                    if time.monotonic() - start >= seconds:
                        close(hwnd, "timeout")
                        return 0
                    elif user.GetAsyncKeyState(0x1b) & 0x8000:
                        close(hwnd, "escape")
                        return 0
                    elif not preview_mode:
                        reason = exit_reason(kernel, user, session.value, input_name, object_name, original_foreground)
                        if reason:
                            close(hwnd, reason)
                            return 0
                        if observer is not None and state["paints"]:
                            observer.tick()
                            if observer.text != state["caption"]:
                                # Only the caption band is repainted.
                                state["caption"] = observer.text
                                try:
                                    band = wt.RECT(*caption_layout(width, height)[1:])
                                    user.InvalidateRect(hwnd, ctypes.byref(band), False)
                                except ValueError:
                                    pass
                    refresh_geometry(hwnd)
                    index = state["heartbeat"]
                    if index < len(heartbeat_seconds) and time.monotonic() - start >= heartbeat_seconds[index]:
                        state["heartbeat"] += 1
                        visibility_record()
                        if state["cleanupPending"]:
                            state["cleanupPending"] = not arrange_cleanup(folder)
                    return 0
                if msg in (0x007e, 0x02e0):  # WM_DISPLAYCHANGE / WM_DPICHANGED
                    refresh_geometry(hwnd)
                    user.InvalidateRect(hwnd, None, False)
                    return 0
                if msg == 0x0005:  # WM_SIZE: repaint using the actual client area.
                    user.InvalidateRect(hwnd, None, False)
                    return 0
                if msg == 0x0010:
                    close(hwnd, "close_requested")
                    return 0
                if msg == 0x0002:
                    user.PostQuitMessage(0)
                    return 0
                if msg == 0x0014:
                    return 1
            except Exception as error:
                log("render_failed_open", error=str(error))
                close(hwnd, "render_error")
                return 0
            return user.DefWindowProcW(hwnd, msg, wparam, lparam)
        wc = WindowClass(ctypes.sizeof(WindowClass), 3, procedure, 0, 0, module, None, None, None, None, class_name, None)
        if not user.RegisterClassExW(ctypes.byref(wc)):
            raise ctypes.WinError(ctypes.get_last_error())
        registered = True
        # No activation or input capture; never lock down user input.
        window = user.CreateWindowExW(0x08000088, class_name, "JY deployment image", 0x80000000,
                                      0, 0, width, height, None, None, module, None)
        if not window:
            raise ctypes.WinError(ctypes.get_last_error())
        if not user.SetTimer(window, 1, 500, None):
            raise ctypes.WinError(ctypes.get_last_error())
        user.ShowWindow(window, 4)
        log("image_window_shown", desktop=name, screen=[width, height], image=[iw.value, ih.value], preview=preview_mode)
        position_image(user, window, width, height)
        # ShowWindow alone doesn't prove that WM_PAINT has run. Force the first
        # paint now and record both sides of decoding/drawing separately.
        if not user.InvalidateRect(window, None, False) or not user.UpdateWindow(window):
            raise RuntimeError("Unable to request the first image paint")
        if not preview_mode and state["paints"] and user.IsWindow(window):
            # Read-only: the topmost image already sits above the native splash,
            # so the splash is recorded, never hidden or restored.
            try:
                from utils.setup_progress import NativeWindows, PreparationObserver
                native_windows = NativeWindows()
                try:
                    for inventory in native_windows.desktop_inventory():
                        log('setup_desktop_inventory', **inventory)
                except Exception as error:
                    log('setup_desktop_inventory_unavailable', error=str(error))
                observer = PreparationObserver(os.environ['WINDIR'], native_windows, log)
                observer.tick()
            except Exception as error:
                log("native_progress_observer_unavailable", error=str(error))
        message = wt.MSG()
        while True:
            result = user.GetMessageW(ctypes.byref(message), None, 0, 0)
            if result <= 0:
                if result < 0:
                    raise ctypes.WinError(ctypes.get_last_error())
                break
            user.TranslateMessage(ctypes.byref(message))
            user.DispatchMessageW(ctypes.byref(message))
        log("image_closed", reason=state["reason"])
        if not preview_mode and folder is not None:
            # An orderly close is final for this deployment: the second entry
            # call of the boot must not bring the image back after it left.
            try:
                with (Path(folder) / "display-ended.json").open("w", encoding="utf-8") as stream:
                    json.dump(dict(reason=state["reason"], pid=os.getpid(),
                                   utc=datetime.utcnow().isoformat() + "Z"), stream)
            except OSError as error:
                log("display_end_marker_unavailable", error=str(error))
        return 0
    finally:
        if window and user.IsWindow(window):
            user.DestroyWindow(window)
        if registered:
            user.UnregisterClassW(class_name, module)
        if image:
            gdip.GdipDisposeImage(image)
        if token.value:
            gdip.GdiplusShutdown(token)
        user.SetThreadDesktop(old_desktop)
        user.CloseDesktop(desktop)


def arrange_cleanup(folder):
    """Setup's reboot ends this process before it can delete its own files."""
    try:
        from sysprep.leftovers import schedule_display_cleanup
        result = schedule_display_cleanup(folder)
    except Exception as error:
        log("cleanup_unavailable", error=str(error))
        return True
    if result is None:
        return False  # Setup still needs these files; ask again later.
    log("cleanup_scheduled", **result)
    return True


def exit_reason(kernel, user, session, desktop_name, object_name, original_foreground):
    import ctypes
    from ctypes import wintypes as wt
    if not setup_in_progress():
        return "setup_finished"
    current = user.OpenInputDesktop(0, False, 0x0001)
    if not current:
        return "input_desktop_unavailable"
    try:
        if object_name(current).casefold() != desktop_name.casefold():
            return "desktop_changed"
    finally:
        user.CloseDesktop(current)
    foreground = user.GetForegroundWindow()
    if foreground and foreground != original_foreground:
        name = ctypes.create_unicode_buffer(256)
        user.GetClassNameW(foreground, name, len(name))
        if name.value == "#32770":
            return "new_dialog"
    class ProcessEntry(ctypes.Structure):
        _fields_ = [("size", wt.DWORD), ("usage", wt.DWORD), ("pid", wt.DWORD),
                    ("heap", ctypes.c_size_t), ("module", wt.DWORD), ("threads", wt.DWORD),
                    ("parent", wt.DWORD), ("priority", wt.LONG), ("flags", wt.DWORD), ("exe", wt.WCHAR * 260)]
    kernel.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wt.HANDLE
    kernel.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(ProcessEntry)]
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    if snapshot == ctypes.c_void_p(-1).value or not snapshot:
        return "process_watch_unavailable"
    try:
        entry = ProcessEntry()
        entry.size = ctypes.sizeof(entry)
        valid = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        stop = {"msoobe.exe", "oobeldr.exe", "useroobebroker.exe", "cloudexperiencehostbroker.exe", "explorer.exe"}
        while valid:
            if entry.exe.casefold() in stop:
                process_session = wt.DWORD()
                if kernel.ProcessIdToSessionId(entry.pid, ctypes.byref(process_session)) and process_session.value == session:
                    return "oobe_or_desktop_started:" + entry.exe
            valid = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    return None
