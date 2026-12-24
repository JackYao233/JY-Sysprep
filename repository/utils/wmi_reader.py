"""Read one integer property through WMI with plain COM calls. Queries only.

No wmic (gone from new Windows 11), no PowerShell (absent on Vista) and no console window.
"""
import ctypes
from ctypes import wintypes
import threading
import uuid

FORWARD_ONLY_RETURN_IMMEDIATELY = 0x30


class _Variant(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("reserved", ctypes.c_ushort * 3), ("value", ctypes.c_longlong),
                ("tail", ctypes.c_void_p)]


def _guid(text):
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def _method(pointer, index, *types):
    table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    function = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(table[index])
    return lambda *arguments: function(pointer, *arguments)


def _check(result):
    if result < 0:
        raise OSError("WMI 0x{:08X}".format(result & 0xFFFFFFFF))
    return result


def _query(namespace, query, name, timeout):
    ole, oleaut = ctypes.WinDLL("ole32"), ctypes.WinDLL("oleaut32")
    oleaut.SysAllocString.argtypes, oleaut.SysAllocString.restype = [wintypes.LPCWSTR], ctypes.c_void_p
    oleaut.SysFreeString.argtypes, oleaut.SysFreeString.restype = [ctypes.c_void_p], None
    oleaut.VariantClear.argtypes = [ctypes.c_void_p]
    ole.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    ole.CoSetProxyBlanket.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                      wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    for function in (ole.CoInitializeEx, ole.CoCreateInstance, ole.CoSetProxyBlanket):
        function.restype = ctypes.c_long
    pointer = ctypes.c_void_p
    _check(ole.CoInitializeEx(None, 0))
    opened, strings, variant = [], [], _Variant()

    def text(value):
        strings.append(oleaut.SysAllocString(value))
        return strings[-1]

    try:
        locator = pointer()
        _check(ole.CoCreateInstance(_guid("4590f811-1d3a-11d0-891f-00aa004b2e24"), None, 1,
                                    _guid("dc12a687-737f-11cf-884d-00aa004b2e24"), ctypes.byref(locator)))
        opened.append(locator)
        service = pointer()
        _check(_method(locator, 3, pointer, pointer, pointer, pointer, ctypes.c_long, pointer, pointer, pointer)(
            text(namespace), None, None, None, 0x80, None, None, ctypes.byref(service)))    # 0x80: bounded connect wait
        opened.append(service)
        _check(ole.CoSetProxyBlanket(service, 10, 0, None, 3, 3, None, 0))
        rows = pointer()
        _check(_method(service, 20, pointer, pointer, ctypes.c_long, pointer, pointer)(
            text("WQL"), text(query), FORWARD_ONLY_RETURN_IMMEDIATELY, None, ctypes.byref(rows)))
        opened.append(rows)
        _check(ole.CoSetProxyBlanket(rows, 10, 0, None, 3, 3, None, 0))
        row, count = pointer(), wintypes.ULONG()
        _check(_method(rows, 4, ctypes.c_long, wintypes.ULONG, pointer, pointer)(
            int(timeout * 1000), 1, ctypes.byref(row), ctypes.byref(count)))
        if not count.value:
            return None
        opened.append(row)
        _check(_method(row, 4, wintypes.LPCWSTR, ctypes.c_long, pointer, pointer, pointer)(
            name, 0, ctypes.byref(variant), None, None))
        # VT_I4 / VT_UI4 only; VT_NULL and anything else counts as "not available".
        return ctypes.c_int32(variant.value & 0xFFFFFFFF).value if variant.vt in (3, 19) else None
    finally:
        oleaut.VariantClear(ctypes.byref(variant))
        for item in reversed(opened):
            _method(item, 2)()
        for item in strings:
            oleaut.SysFreeString(item)
        ole.CoUninitialize()


def read_integer(namespace, query, name, timeout=20):
    """Runs on its own thread: a stuck WMI service cannot hold up the wizard, and COM state stays private."""
    result = {}

    def work():
        try:
            result["value"] = _query(namespace, query, name, timeout)
        except Exception as error:
            result["error"] = error

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(timeout + 5)
    if "value" not in result:
        raise OSError(str(result.get("error", "WMI timeout")))
    return result["value"]
