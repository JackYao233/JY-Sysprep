"""Bounded native preparation-window cover with an independent restorer.

This module is an original implementation. It never kills native setup tasks,
changes their text, changes desktop permissions or patches system binaries.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid


def preparation_class(name):
    """The native preparation splash is identified by its window class only.

    WinLGDep.dll (loaded by winlogon), sppnp.dll, windeploy.exe and oobe\\setup.exe
    all register and look up the class "FirstUXWndClass". Its title is a
    localized resource ("进度" on zh-CN, "First UX" as the fallback), so the
    title is never used for identification. "FirstUXWnd" is the Windows 7 name.
    """
    return (name or '').casefold() in ('firstuxwndclass', 'firstuxwnd')


def preparation_window(info, windows):
    """Require both the preparation class and a native owner path."""
    import ntpath
    if not preparation_class(info.get('windowClass', '')):
        return False
    native = ntpath.normcase(info.get('image', ''))
    allowed = [ntpath.normcase(ntpath.join(str(windows), *parts)) for parts in (
        ('System32', 'oobe', 'windeploy.exe'), ('System32', 'setup.exe'),
        ('System32', 'winlogon.exe'), ('System32', 'oobe', 'setup.exe'),
        ('System32', 'Sysprep', 'sysprep.exe'))]
    return native in allowed


def save_lease(path, data):
    temporary = path.with_suffix('.tmp')
    with temporary.open('w', encoding='utf-8') as stream:
        json.dump(data, stream)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(str(temporary), str(path))


def read_lease(path):
    with path.open('rb') as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError('Oversized progress restore record')
    data = json.loads(raw.decode('utf-8'))
    if data.get('schema') != 1 or not isinstance(data.get('windows'), list) or len(data['windows']) > 32:
        raise ValueError('Invalid progress restore record')
    return data


class NativeWindows:
    def __init__(self):
        import ctypes
        from ctypes import wintypes as wt
        self.c, self.wt = ctypes, wt
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.kernel.SetDllDirectoryW.argtypes = [wt.LPCWSTR]
        if not self.kernel.SetDllDirectoryW(None):
            raise ctypes.WinError(ctypes.get_last_error())
        self.user = ctypes.WinDLL('user32', use_last_error=True)
        self.callback = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        self.desktop_callback = ctypes.WINFUNCTYPE(wt.BOOL, wt.LPWSTR, wt.LPARAM)
        self.user.EnumWindows.argtypes = [self.callback, wt.LPARAM]
        self.user.EnumDesktopsW.argtypes = [wt.HANDLE, self.desktop_callback, wt.LPARAM]
        self.user.EnumDesktopWindows.argtypes = [wt.HANDLE, self.callback, wt.LPARAM]
        self.user.EnumChildWindows.argtypes = [wt.HWND, self.callback, wt.LPARAM]
        self.user.GetProcessWindowStation.restype = wt.HANDLE
        self.user.OpenDesktopW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.BOOL, wt.DWORD]
        self.user.OpenDesktopW.restype = wt.HANDLE
        self.user.CloseDesktop.argtypes = [wt.HANDLE]
        self.user.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
        self.user.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
        self.user.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
        self.user.IsWindowVisible.argtypes = [wt.HWND]
        self.user.ShowWindowAsync.argtypes = [wt.HWND, ctypes.c_int]
        self.user.ShowWindowAsync.restype = wt.BOOL
        self.kernel.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        self.kernel.OpenProcess.restype = wt.HANDLE
        self.kernel.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
        self.kernel.CloseHandle.argtypes = [wt.HANDLE]
        self.kernel.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
        self.kernel.WaitForSingleObject.restype = wt.DWORD

    def info(self, hwnd):
        c, wt = self.c, self.wt
        name, title, pid = c.create_unicode_buffer(256), c.create_unicode_buffer(256), wt.DWORD()
        self.user.GetClassNameW(hwnd, name, len(name))
        self.user.GetWindowTextW(hwnd, title, len(title))
        self.user.GetWindowThreadProcessId(hwnd, c.byref(pid))
        image = ''
        process = self.kernel.OpenProcess(0x1000, False, pid.value)
        if process:
            try:
                buffer, size = c.create_unicode_buffer(32768), wt.DWORD(32768)
                if self.kernel.QueryFullProcessImageNameW(process, 0, buffer, c.byref(size)):
                    image = buffer.value
            finally:
                self.kernel.CloseHandle(process)
        return dict(handle=int(hwnd), pid=pid.value, windowClass=name.value, title=title.value,
                    image=image, visible=bool(self.user.IsWindowVisible(hwnd)))

    def enumerate(self):
        result = []
        @self.callback
        def collect(hwnd, extra):
            try:
                # Get the cheap identity first. Do not query every process.
                name = self.c.create_unicode_buffer(256)
                self.user.GetClassNameW(hwnd, name, len(name))
                if preparation_class(name.value):
                    result.append(self.info(hwnd))
            except Exception:
                pass
            return True
        if not self.user.EnumWindows(collect, 0):
            raise RuntimeError('Unable to enumerate preparation windows')
        return result

    def child_texts(self, hwnd):
        """Captions of the splash's own controls, e.g. ["正在准备设备 35%"].

        GetWindowTextW on another process's window reads the stored caption
        and sends no message, so this cannot block on a busy setup process.
        """
        texts = []
        @self.callback
        def collect(child, extra):
            try:
                value = self.c.create_unicode_buffer(256)
                self.user.GetWindowTextW(child, value, len(value))
                text = ' '.join(value.value.split())
                if text and text not in texts and len(texts) < 8:
                    texts.append(text)
            except Exception:
                pass
            return True
        self.user.EnumChildWindows(hwnd, collect, 0)
        return texts

    def desktop_inventory(self):
        """Read-only probe. Never render on, hide on or switch to other desktops."""
        names = []
        @self.desktop_callback
        def name_callback(name, extra):
            if len(names) < 32:
                names.append(name)
            return True
        if not self.user.EnumDesktopsW(self.user.GetProcessWindowStation(), name_callback, 0):
            raise RuntimeError('Unable to enumerate setup desktops')
        records = []
        for name in names:
            handle = self.user.OpenDesktopW(name, 0, False, 0x0041)
            record = dict(desktop=name, readable=bool(handle), preparationCandidates=[])
            if handle:
                try:
                    @self.callback
                    def inspect(hwnd, extra):
                        try:
                            value = self.c.create_unicode_buffer(256)
                            self.user.GetClassNameW(hwnd, value, len(value))
                            if preparation_class(value.value) and len(record['preparationCandidates']) < 32:
                                record['preparationCandidates'].append(self.info(hwnd))
                        except Exception:
                            pass
                        return True
                    record['enumerated'] = bool(self.user.EnumDesktopWindows(handle, inspect, 0))
                finally:
                    self.user.CloseDesktop(handle)
            records.append(record)
        return records

    def hide(self, info):
        return bool(self.user.ShowWindowAsync(info['handle'], 0))

    def alive(self, pid):
        process = self.kernel.OpenProcess(0x00100000, False, pid)
        if not process:
            return False
        try:
            return self.kernel.WaitForSingleObject(process, 0) == 258
        finally:
            self.kernel.CloseHandle(process)

    def restore(self, records, windows, log):
        for previous in records:
            try:
                current = self.info(previous['handle'])
                if current['pid'] == previous['pid'] and preparation_window(current, windows):
                    if self.user.ShowWindowAsync(current['handle'], 4):  # SHOWNOACTIVATE
                        log('native_progress_restore_requested', hwnd=current['handle'], ownerPid=current['pid'])
                    else:
                        log('native_progress_restore_failed', hwnd=current['handle'], ownerPid=current['pid'])
            except Exception as error:
                log('native_progress_restore_failed', error=str(error))


class PreparationObserver:
    """Read-only timeline of the native preparation splash. Changes nothing.

    The image is a topmost window and the splash (WS_POPUP | WS_MAXIMIZE, not
    topmost) stays below it, so nothing needs to be hidden. Recording when the
    splash exists, is visible and what it says is what proves, in a VM report,
    whether the image really preceded "getting devices ready".
    """
    def __init__(self, windows, native, log, limit=160):
        self.windows, self.native, self.log, self.limit = windows, native, log, limit
        self.seen = {}
        self.failed = False
        # What the native splash currently says, for the image to repeat on top
        # of itself. Empty whenever the splash is absent, hidden or unreadable.
        self.text = ''

    def tick(self):
        if self.failed:
            return
        try:
            current = ''
            for info in self.native.enumerate():
                texts = self.native.child_texts(info['handle'])
                recognised = preparation_window(info, self.windows)
                if not current and recognised and info.get('visible') and texts:
                    current = ' '.join(texts)[:120]
                state = (info.get('visible'), tuple(texts))
                identity = (info['handle'], info['pid'])
                if self.seen.get(identity) == state or self.limit <= 0:
                    continue
                self.seen[identity] = state
                self.limit -= 1
                # Nested, never **info: the log record has its own top-level
                # "pid" (this process), which the window's owner pid must not replace.
                self.log('native_progress_window', recognised=recognised, text=' | '.join(texts), window=info)
                if self.limit <= 0:
                    self.log('native_progress_window_log_limit_reached')
            self.text = current
        except Exception as error:
            self.failed = True
            self.text = ''
            self.log('native_progress_observer_stopped', error=str(error))


class ProgressCover:
    def __init__(self, folder, windows, native, log, start_guard):
        self.folder, self.windows, self.native, self.log = Path(folder), windows, native, log
        self.lease = self.folder / 'progress-restore.json'
        self.ready = self.folder / 'progress-restore-ready.json'
        self.disabled = False
        self.seen = set()
        self.data = dict(schema=1, token=uuid.uuid4().hex, pid=os.getpid(), windows=[], done=False)
        save_lease(self.lease, self.data)
        start_guard()

    def tick(self):
        if self.disabled:
            return
        try:
            ready = json.loads(self.ready.read_text(encoding='utf-8')) if self.ready.exists() else {}
            if ready.get('token') != self.data['token'] or ready.get('pid') != self.data['pid']:
                return  # No independent recovery process => no native changes.
            if not self.native.alive(ready.get('guardianPid', 0)):
                raise RuntimeError('Independent progress restorer is not alive')
            for info in self.native.enumerate():
                identity = (info['handle'], info['pid'])
                if identity not in self.seen and len(self.seen) < 64:
                    self.seen.add(identity)
                    self.log('native_progress_candidate', window=info)
                if not info.get('visible') or not preparation_window(info, self.windows):
                    continue
                existing = any(i['handle'] == info['handle'] and i['pid'] == info['pid'] for i in self.data['windows'])
                if not existing:
                    if len(self.data['windows']) >= 32:
                        raise RuntimeError('Preparation window limit reached')
                    self.data['windows'].append(info)
                    save_lease(self.lease, self.data)  # Recovery record MUST precede hide.
                if not self.native.hide(info):
                    raise RuntimeError('Preparation window did not hide')
                self.log('native_progress_hide_requested', hwnd=info['handle'], ownerPid=info['pid'],
                         windowClass=info['windowClass'], image=info['image'])
        except Exception as error:
            self.log('native_progress_cover_disabled', error=str(error))
            self.disabled = True
            self.close()

    def close(self):
        self.native.restore(self.data['windows'], self.windows, self.log)
        self.data['done'] = True
        save_lease(self.lease, self.data)


def start_restorer():
    from sysprep.admin_job import independent_environment
    env = independent_environment(os.environ, getattr(sys, '_MEIPASS', None))
    return subprocess.Popen([sys.executable, '--setup-progress-restore'], env=env,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            close_fds=sys.version_info >= (3, 7), creationflags=0x08000000 | 0x01000000)


def restore_main():
    from utils.setup_background_runtime import load_settings, log
    native, handle, latest = None, None, None
    try:
        folder = Path(sys.executable).parent
        load_settings(folder)  # Protected staging directory and image validation.
        lease = folder / 'progress-restore.json'
        latest = read_lease(lease)
        if type(latest.get('pid')) is not int or latest['pid'] <= 0:
            return 0
        native = NativeWindows()
        # Keep a handle to the exact display process, protecting against PID reuse.
        handle = native.kernel.OpenProcess(0x00100000, False, latest['pid'])
        if not handle:
            return 0
        save_lease(folder / 'progress-restore-ready.json', dict(schema=1, token=latest['token'],
                                                               pid=latest['pid'], guardianPid=os.getpid()))
        log('native_progress_restorer_ready', displayPid=latest['pid'])
        deadline = time.monotonic() + 930
        while time.monotonic() < deadline:
            current = read_lease(lease)
            if current.get('token') != latest['token']:
                break
            latest = current
            if latest.get('done') or native.kernel.WaitForSingleObject(handle, 500) != 258:
                break
    except Exception as error:
        log('native_progress_restorer_error', error=str(error))
    finally:
        if native is not None and latest is not None:
            try:
                # The display can journal and hide a window while Wait is
                # pending, then exit. Re-read AFTER the process signalled.
                current = read_lease(lease)
                if current.get('token') == latest.get('token'):
                    latest = current
            except Exception:
                pass
            native.restore(latest['windows'], os.environ.get('WINDIR', r'C:\Windows'), log)
        if handle and native is not None:
            native.kernel.CloseHandle(handle)
    return 0
