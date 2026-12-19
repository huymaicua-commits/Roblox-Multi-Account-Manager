"""Windows DPAPI encryption wrapper using ctypes (zero external crypto dependencies).

Encrypts sensitive cookies (.ROBLOSECURITY) bound to the current Windows user
account so credentials are never stored in plaintext on disk.
"""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


_crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_crypt32.CryptProtectData.argtypes = [
    ctypes.POINTER(_DATA_BLOB),
    wintypes.LPCWSTR,
    ctypes.POINTER(_DATA_BLOB),
    wintypes.LPVOID,
    wintypes.LPVOID,
    wintypes.DWORD,
    ctypes.POINTER(_DATA_BLOB),
]
_crypt32.CryptProtectData.restype = wintypes.BOOL

_crypt32.CryptUnprotectData.argtypes = [
    ctypes.POINTER(_DATA_BLOB),
    ctypes.POINTER(wintypes.LPWSTR),
    ctypes.POINTER(_DATA_BLOB),
    wintypes.LPVOID,
    wintypes.LPVOID,
    wintypes.DWORD,
    ctypes.POINTER(_DATA_BLOB),
]
_crypt32.CryptUnprotectData.restype = wintypes.BOOL

_kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
_kernel32.LocalFree.restype = wintypes.HLOCAL

_CRYPTPROTECT_UI_FORBIDDEN = 0x01
_ENTROPY_BYTES = b"RobloxMultiAccountManager-DPAPI-v1"


def _make_blob(data: bytes) -> tuple[_DATA_BLOB, ctypes.Array]:
    buf = ctypes.create_string_buffer(data, len(data))
    blob = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    return blob, buf


def encrypt_string(plaintext: str) -> str:
    """Encrypts a UTF-8 string using Windows DPAPI and returns a Base64 string."""
    if not plaintext:
        return ""
    raw = plaintext.encode("utf-8")
    in_blob, _in_buf = _make_blob(raw)
    entropy_blob, _ent_buf = _make_blob(_ENTROPY_BYTES)
    out_blob = _DATA_BLOB()

    ok = _crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "RobloxAccountCookie",
        ctypes.byref(entropy_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        err = ctypes.get_last_error()
        raise OSError(err, f"CryptProtectData failed with error code {err}")

    try:
        encrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return base64.b64encode(encrypted).decode("ascii")
    finally:
        if out_blob.pbData:
            _kernel32.LocalFree(out_blob.pbData)


def decrypt_string(encoded: str) -> str:
    """Decrypts a Base64 DPAPI payload back to a UTF-8 string."""
    if not encoded:
        return ""
    encrypted = base64.b64decode(encoded.encode("ascii"))
    in_blob, _in_buf = _make_blob(encrypted)
    entropy_blob, _ent_buf = _make_blob(_ENTROPY_BYTES)
    out_blob = _DATA_BLOB()

    ok = _crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(entropy_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        err = ctypes.get_last_error()
        raise OSError(err, f"CryptUnprotectData failed with error code {err}")

    try:
        raw = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return raw.decode("utf-8")
    finally:
        if out_blob.pbData:
            _kernel32.LocalFree(out_blob.pbData)
