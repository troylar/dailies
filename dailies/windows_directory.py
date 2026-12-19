"""Windows directory handles for the offline review drill. No file creation or writes."""

import ctypes
import stat
from contextlib import ExitStack
from pathlib import Path

# CreateFileW and GetFileInformationByHandleEx use pointer-sized HANDLEs and 32-bit DWORDs.
INVALID_HANDLE = ctypes.c_void_p(-1).value
READ_ATTRIBUTES = 0x80
SHARE_READ_WRITE = 0x3
OPEN_EXISTING = 3
BACKUP_SEMANTICS = 0x02000000
OPEN_REPARSE_POINT = 0x00200000
FILE_ATTRIBUTE_TAG_INFO = 9
FILE_ID_INFO = 18


def _kernel():
    api = ctypes.WinDLL("kernel32.dll", winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
    handle = ctypes.c_void_p
    word = ctypes.c_uint32
    api.CreateFileW.argtypes = [ctypes.c_wchar_p, word, word, handle, word, word, handle]
    api.CreateFileW.restype = handle
    api.GetFileInformationByHandleEx.argtypes = [handle, ctypes.c_int, handle, word]
    api.GetFileInformationByHandleEx.restype = ctypes.c_int
    api.CloseHandle.argtypes = [handle]
    api.CloseHandle.restype = ctypes.c_int
    return api


def _close(api, handle: int) -> None:
    if not api.CloseHandle(handle):
        raise OSError("Unable to release a directory handle.")


def _read(api, handle: int, field: int, size: int) -> bytes:
    buffer = ctypes.create_string_buffer(size)
    if not api.GetFileInformationByHandleEx(handle, field, buffer, size):
        raise OSError("Directory information unavailable.")
    return buffer.raw


def pin(parent: Path, handles: ExitStack) -> bytes:
    """Return the volume serial and full 128-bit identity of an open directory."""
    api = _kernel()
    handle = api.CreateFileW(
        str(parent),
        READ_ATTRIBUTES,
        SHARE_READ_WRITE,
        None,
        OPEN_EXISTING,
        BACKUP_SEMANTICS | OPEN_REPARSE_POINT,
        None,
    )
    if not handle or handle == INVALID_HANDLE:
        raise OSError("Cannot open selected directory.")
    handles.callback(_close, api, handle)
    tags = _read(api, handle, FILE_ATTRIBUTE_TAG_INFO, 8)
    attributes = int.from_bytes(tags[:4], "little")
    if (
        not attributes & stat.FILE_ATTRIBUTE_DIRECTORY
        or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or any(tags[4:])
    ):
        raise OSError("Expected a directory without redirection.")
    identity = _read(api, handle, FILE_ID_INFO, 24)
    if not any(identity[8:]):
        raise OSError("Missing directory identity.")
    return identity
