"""Decrypt Cursor `cursor-safe-storage:v1:` values (Electron safeStorage / OSCrypt).

On Windows, Cursor may store `cursorAuth/accessToken` and `refreshToken` as:
  cursor-safe-storage:v1:<base64(v10 || nonce12 || ciphertext || tag16)>

The AES-256-GCM key is in `%APPDATA%\\Cursor\\Local State` →
`os_crypt.encrypted_key` (base64 of `DPAPI` + DPAPI blob).
"""

from __future__ import annotations

import base64
import json
import os
import sys
from functools import lru_cache
from pathlib import Path

SAFE_STORAGE_PREFIX = "cursor-safe-storage:v1:"
V10_PREFIX = b"v10"
DPAPI_PREFIX = b"DPAPI"
GCM_NONCE_LEN = 12
GCM_TAG_LEN = 16
WIN_KEY_LEN = 32

DEFAULT_LOCAL_STATE = Path(os.environ.get("APPDATA", "")) / "Cursor" / "Local State"


def is_safe_storage_value(value: str | None) -> bool:
    return bool(value) and value.startswith(SAFE_STORAGE_PREFIX)


def resolve_cursor_secret(
    value: str | None,
    *,
    local_state_path: Path | None = None,
) -> str | None:
    """Return plaintext secret; pass through legacy JWT / plain values."""
    if value is None:
        return None
    if not is_safe_storage_value(value):
        return value
    return decrypt_safe_storage_value(value, local_state_path=local_state_path)


def decrypt_safe_storage_value(
    value: str,
    *,
    local_state_path: Path | None = None,
    key: bytes | None = None,
) -> str:
    if not value.startswith(SAFE_STORAGE_PREFIX):
        raise ValueError("Not a cursor-safe-storage:v1 value")
    payload_b64 = value[len(SAFE_STORAGE_PREFIX) :]
    try:
        raw = base64.b64decode(payload_b64, validate=False)
    except Exception as exc:  # noqa: BLE001
        raise ValueError("cursor-safe-storage payload is not base64") from exc
    if raw.startswith(b"v20"):
        raise ValueError(
            "cursor-safe-storage uses app-bound (v20) encryption, which is not supported"
        )
    if not raw.startswith(V10_PREFIX):
        raise ValueError("cursor-safe-storage payload is missing the v10 prefix")
    body = raw[len(V10_PREFIX) :]
    if len(body) < GCM_NONCE_LEN + GCM_TAG_LEN:
        raise ValueError("cursor-safe-storage payload is truncated")
    nonce = body[:GCM_NONCE_LEN]
    sealed = body[GCM_NONCE_LEN:]
    aes_key = key if key is not None else load_windows_os_crypt_key(
        local_state_path or DEFAULT_LOCAL_STATE
    )
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "cryptography package is required to decrypt cursor-safe-storage tokens"
        ) from exc
    try:
        plaintext = AESGCM(aes_key).decrypt(nonce, sealed, None)
    except Exception as exc:  # noqa: BLE001
        raise ValueError("cursor-safe-storage decrypt failed") from exc
    return plaintext.decode("utf-8")


@lru_cache(maxsize=4)
def _cached_windows_key(local_state: str) -> bytes:
    return _load_windows_os_crypt_key_uncached(Path(local_state))


def load_windows_os_crypt_key(local_state_path: Path) -> bytes:
    if sys.platform != "win32":
        raise RuntimeError("Windows DPAPI OSCrypt key loading is only supported on Windows")
    return _cached_windows_key(str(local_state_path.resolve()))


def _load_windows_os_crypt_key_uncached(local_state_path: Path) -> bytes:
    if not local_state_path.is_file():
        raise FileNotFoundError(f"Cursor Local State not found: {local_state_path}")
    data = json.loads(local_state_path.read_text(encoding="utf-8"))
    enc_key_b64 = (data.get("os_crypt") or {}).get("encrypted_key")
    if not enc_key_b64 or not isinstance(enc_key_b64, str):
        raise ValueError("Local State has no os_crypt.encrypted_key")
    raw = base64.b64decode(enc_key_b64)
    if not raw.startswith(DPAPI_PREFIX):
        raise ValueError(
            "os_crypt.encrypted_key is not DPAPI-protected "
            f"(prefix={raw[:5]!r})"
        )
    key = _dpapi_unprotect(raw[len(DPAPI_PREFIX) :])
    if len(key) != WIN_KEY_LEN:
        raise ValueError(f"OSCrypt key is {len(key)} bytes, expected {WIN_KEY_LEN}")
    return key


def _dpapi_unprotect(blob: bytes) -> bytes:
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buffer = ctypes.create_string_buffer(blob)
    blob_in = DATA_BLOB(len(blob), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    blob_out = DATA_BLOB()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(blob_in),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(blob_out),
    ):
        raise OSError("CryptUnprotectData failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def encrypt_safe_storage_value_for_tests(plaintext: str, key: bytes) -> str:
    """Build a v1 safe-storage value (tests only)."""
    import os as _os

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if len(key) != WIN_KEY_LEN:
        raise ValueError("key must be 32 bytes")
    nonce = _os.urandom(GCM_NONCE_LEN)
    sealed = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), None)
    raw = V10_PREFIX + nonce + sealed
    return SAFE_STORAGE_PREFIX + base64.b64encode(raw).decode("ascii")
