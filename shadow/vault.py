"""Central credential store, encrypted with Windows DPAPI for this user account."""
from __future__ import annotations

import ctypes
import json
import os
import threading
from ctypes import wintypes
from pathlib import Path

from .config import data_dir

_ENTROPY = b"SHADOW-vault-v1"


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _blob(raw: bytes) -> _Blob:
    buffer = ctypes.create_string_buffer(raw, len(raw))
    return _Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))


def _dpapi(function: str, raw: bytes) -> bytes:
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    source, entropy, out = _blob(raw), _blob(_ENTROPY), _Blob()
    # Flag 1 = CRYPTPROTECT_UI_FORBIDDEN: fail instead of showing a dialog.
    if not getattr(crypt, function)(ctypes.byref(source), None, ctypes.byref(entropy), None, None, 1, ctypes.byref(out)):
        raise OSError(ctypes.get_last_error(), f"{function} failed")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel.LocalFree(out.data)


class VaultError(RuntimeError):
    pass


class Vault:
    """Only the AI gateway and integration clients hold a Vault; agents never do."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or data_dir() / "vault.bin"
        self.backup = self.path.with_suffix(".bak")
        self._lock = threading.RLock()

    def _read(self) -> dict[str, str]:
        failures = 0
        for candidate in (self.path, self.backup):
            if candidate.exists():
                try:
                    return json.loads(_dpapi("CryptUnprotectData", candidate.read_bytes()))
                except (OSError, ValueError):
                    failures += 1
        if failures:
            raise VaultError("stored credentials cannot be decrypted on this Windows account")
        return {}

    def _write(self, data: dict[str, str]) -> None:
        raw = _dpapi("CryptProtectData", json.dumps(data).encode())
        # Both copies get the new content, so a removed key is never restored.
        for target in (self.backup, self.path):
            tmp = target.with_name(target.name + ".tmp")
            tmp.write_bytes(raw)
            os.replace(tmp, target)

    def get(self, name: str) -> str | None:
        with self._lock:
            return self._read().get(name)

    def set(self, name: str, value: str) -> None:
        if not value.strip():
            raise ValueError("empty credential")
        with self._lock:
            data = self._read()
            data[name] = value.strip()
            self._write(data)

    def delete(self, name: str) -> bool:
        with self._lock:
            data = self._read()
            if name not in data:
                return False
            del data[name]
            self._write(data)
            return True

    def names(self) -> list[str]:
        with self._lock:
            return sorted(self._read())

    def wipe(self) -> None:
        with self._lock:
            for target in (self.path, self.backup):
                target.unlink(missing_ok=True)
