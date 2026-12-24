"""Validate the CopyProfile source; never copy files or edit registry hives."""
import ctypes
from ctypes import wintypes


def validate_profile_source():
    """Require the local built-in Administrator, including renamed accounts."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel.LocalFree.restype = wintypes.HLOCAL
    security.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    security.OpenProcessToken.restype = wintypes.BOOL
    security.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID,
                                            wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    security.GetTokenInformation.restype = wintypes.BOOL
    security.ConvertSidToStringSidW.argtypes = [wintypes.LPVOID, ctypes.POINTER(wintypes.LPWSTR)]
    security.ConvertSidToStringSidW.restype = wintypes.BOOL
    security.LookupAccountSidW.argtypes = [wintypes.LPCWSTR, wintypes.LPVOID, wintypes.LPWSTR,
                                         ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR,
                                         ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD)]
    security.LookupAccountSidW.restype = wintypes.BOOL
    kernel.GetComputerNameW.argtypes = [wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetComputerNameW.restype = wintypes.BOOL
    token = wintypes.HANDLE()
    if not security.OpenProcessToken(kernel.GetCurrentProcess(), 8, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        size = wintypes.DWORD()
        security.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
        if not size.value:
            raise ctypes.WinError(ctypes.get_last_error())
        buffer = ctypes.create_string_buffer(size.value)
        if not security.GetTokenInformation(token, 1, buffer, size, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        sid = ctypes.cast(buffer, ctypes.POINTER(wintypes.LPVOID))[0]
        sid_text = wintypes.LPWSTR()
        if not security.ConvertSidToStringSidW(sid, ctypes.byref(sid_text)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            builtin = sid_text.value.startswith("S-1-5-21-") and sid_text.value.endswith("-500")
        finally:
            kernel.LocalFree(ctypes.cast(sid_text, wintypes.HLOCAL))
        name, domain, computer = (ctypes.create_unicode_buffer(256) for _ in range(3))
        name_size, domain_size, computer_size, kind = (wintypes.DWORD(256) for _ in range(4))
        if not security.LookupAccountSidW(None, sid, name, ctypes.byref(name_size), domain,
                                         ctypes.byref(domain_size), ctypes.byref(kind)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not kernel.GetComputerNameW(computer, ctypes.byref(computer_size)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not builtin or domain.value.casefold() != computer.value.casefold():
            raise RuntimeError("配置继承要求使用审核模式的本机内置 Administrator；"
                               "请切换账户，或取消“应用 Administrator 用户配置”。")
    finally:
        kernel.CloseHandle(token)
