"""Atomically replace files that contain credentials or capabilities."""
from __future__ import annotations

import os
from pathlib import Path
import uuid

if __package__:
    from . import atomicfile
else:
    import atomicfile

if os.name == "nt":
    import _winapi
    import ctypes as ct
    from ctypes import wintypes as wt
    import msvcrt

    class _SecurityAttributes(ct.Structure):
        _fields_ = [("size", wt.DWORD), ("descriptor", ct.c_void_p), ("inherit", wt.BOOL)]

    _kernel = ct.WinDLL("kernel32", use_last_error=True)
    _security = ct.WinDLL("advapi32", use_last_error=True)

    def _api(dll, name, result, *args):
        function = getattr(dll, name)
        function.restype, function.argtypes = result, args
        return function

    _open_token = _api(_security, "OpenProcessToken", wt.BOOL, wt.HANDLE, wt.DWORD, ct.POINTER(wt.HANDLE))
    _token_info = _api(_security, "GetTokenInformation", wt.BOOL, wt.HANDLE, ct.c_int, ct.c_void_p, wt.DWORD,
                       ct.POINTER(wt.DWORD))
    _sid_string = _api(_security, "ConvertSidToStringSidW", wt.BOOL, ct.c_void_p, ct.POINTER(wt.LPWSTR))
    _convert_descriptor = _api(_security, "ConvertStringSecurityDescriptorToSecurityDescriptorW", wt.BOOL,
                               wt.LPCWSTR, wt.DWORD, ct.POINTER(ct.c_void_p), ct.POINTER(wt.DWORD))
    _free = _api(_kernel, "LocalFree", ct.c_void_p, ct.c_void_p)
    _create = _api(_kernel, "CreateFileW", wt.HANDLE, wt.LPCWSTR, wt.DWORD, wt.DWORD, ct.POINTER(_SecurityAttributes),
                   wt.DWORD, wt.DWORD, wt.HANDLE)
    _volume_info = _api(_kernel, "GetVolumeInformationByHandleW", wt.BOOL, wt.HANDLE, wt.LPWSTR, wt.DWORD,
                        ct.POINTER(wt.DWORD), ct.POINTER(wt.DWORD), ct.POINTER(wt.DWORD), wt.LPWSTR, wt.DWORD)
    _TOKEN_QUERY, _TOKEN_USER, _GENERIC_WRITE = 8, 1, 0x40000000
    _CREATE_NEW, _FILE_ATTRIBUTE_NORMAL, _PERSISTENT_ACLS = 1, 0x80, 8

    def _check(ok) -> None:
        if not ok:
            raise ct.WinError()

    def _current_user_sid() -> str:
        token = wt.HANDLE()
        _check(_open_token(_winapi.GetCurrentProcess(), _TOKEN_QUERY, ct.byref(token)))
        try:
            size = wt.DWORD()
            _token_info(token, _TOKEN_USER, None, 0, ct.byref(size))
            data = ct.create_string_buffer(size.value)
            _check(_token_info(token, _TOKEN_USER, data, size, ct.byref(size)))
            sid = wt.LPWSTR()
            _check(_sid_string(ct.c_void_p.from_buffer(data), ct.byref(sid)))
            try:
                return sid.value
            finally:
                _free(ct.cast(sid, ct.c_void_p))
        finally:
            _winapi.CloseHandle(token.value)

    def _create_private(path: Path) -> int:
        sid = _current_user_sid()
        descriptor = ct.c_void_p()
        # Block inherited permissions before creating a file that may receive a secret.
        _check(_convert_descriptor(f"O:{sid}D:P(A;;FA;;;{sid})", 1, ct.byref(descriptor), None))
        try:
            attributes = _SecurityAttributes(ct.sizeof(_SecurityAttributes), descriptor, False)
            handle = _create(str(path), _GENERIC_WRITE, 0, ct.byref(attributes), _CREATE_NEW, _FILE_ATTRIBUTE_NORMAL,
                             None)
            if handle == ct.c_void_p(-1).value:
                raise ct.WinError()
            try:
                flags = wt.DWORD()
                _check(_volume_info(handle, None, 0, None, None, ct.byref(flags), None, 0))
                if not flags.value & _PERSISTENT_ACLS:
                    raise OSError("Freehand credentials require a filesystem that supports Windows access controls")
                return msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY)
            except BaseException:
                _winapi.CloseHandle(handle)
                path.unlink(missing_ok=True)
                raise
        finally:
            _free(descriptor)
else:
    def _create_private(path: Path) -> int:
        return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)


def write_private(path: Path, text: str) -> None:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    fd = _create_private(temporary)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            if os.name != "nt":
                os.fchmod(file.fileno(), 0o600)
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        atomicfile.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
