"""What Windows says about the default microphone and speakers. A muted microphone delivers perfect silence without any error."""
from __future__ import annotations

import ctypes as C
import uuid

_ENUMERATOR, _IENUMERATOR, _VOLUME = "BCDE0395-E52F-467C-8E3D-C4579291692E", "A95664D2-9614-4F35-A746-DE8DB63617E6", "5CDF2C82-841E-4546-9722-0CF74078229A"
_P = C.c_void_p


def _guid(text: str):
    return (C.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def _call(pointer, slot: int, *args, types=()) -> int:
    table = C.cast(pointer, C.POINTER(C.POINTER(_P)))[0]
    return C.WINFUNCTYPE(C.c_long, _P, *types)(table[slot])(pointer, *args)


def microphone(unmute: bool = False) -> dict | None:
    """{"id", "volume", "muted"}, or None when there is no microphone. Call it from any thread."""
    return _endpoint(1, mute=False if unmute else None)


def speakers(volume: float | None = None, mute: bool | None = None) -> dict | None:
    """The same for what the laptop plays through, after setting what is given."""
    return _endpoint(0, volume, mute)


def _endpoint(flow: int, level: float | None = None, mute: bool | None = None) -> dict | None:
    ole = C.windll.ole32
    started = ole.CoInitializeEx(None, 0) in (0, 1)
    made, name = [], C.c_wchar_p()
    try:
        enumerator, device, control = _P(), _P(), _P()
        if ole.CoCreateInstance(_guid(_ENUMERATOR), None, 23, _guid(_IENUMERATOR), C.byref(enumerator)):
            return None
        made.append(enumerator)
        if _call(enumerator, 4, flow, 0, C.byref(device), types=(C.c_int, C.c_int, _P)):
            return None
        made.append(device)
        _call(device, 5, C.byref(name), types=(_P,))
        if _call(device, 3, _guid(_VOLUME), 23, None, C.byref(control), types=(_P, C.c_int, _P, _P)):
            return None
        made.append(control)
        if level is not None:
            _call(control, 7, max(0.0, min(1.0, level)), None, types=(C.c_float, _P))
        if mute is not None:
            _call(control, 14, int(mute), None, types=(C.c_int, _P))
        volume, muted = C.c_float(), C.c_int()
        _call(control, 9, C.byref(volume), types=(_P,))
        _call(control, 15, C.byref(muted), types=(_P,))
        return {"id": name.value, "volume": round(volume.value, 2), "muted": bool(muted.value)}
    finally:
        for pointer in reversed(made):
            _call(pointer, 2)
        if name.value is not None:
            ole.CoTaskMemFree(name)
        if started:
            ole.CoUninitialize()


def peak() -> float:
    """How loud the laptop is this moment, 0 to 1. Zero is silence."""
    ole = C.windll.ole32
    started = ole.CoInitializeEx(None, 0) in (0, 1)
    made, level = [], C.c_float()
    try:
        enumerator, device, meter = _P(), _P(), _P()
        if ole.CoCreateInstance(_guid(_ENUMERATOR), None, 23, _guid(_IENUMERATOR), C.byref(enumerator)):
            return 0.0
        made.append(enumerator)
        if _call(enumerator, 4, 0, 0, C.byref(device), types=(C.c_int, C.c_int, _P)):
            return 0.0
        made.append(device)
        if _call(device, 3, _guid("C02216F6-8C67-4B5B-9D00-D008E73E0064"), 23, None, C.byref(meter), types=(_P, C.c_int, _P, _P)):
            return 0.0
        made.append(meter)
        _call(meter, 3, C.byref(level), types=(_P,))
        return float(level.value)
    finally:
        for pointer in reversed(made):
            _call(pointer, 2)
        if started:
            ole.CoUninitialize()


class Loopback:
    """What the laptop is playing, as 16 kHz mono. Only the sound of programs, never the microphone. Use it from one thread."""

    def __init__(self) -> None:
        self.made, self.ole = [], C.windll.ole32
        self.started = self.ole.CoInitializeEx(None, 0) in (0, 1)
        self.form = _P()
        try:
            enumerator, device, client, capture = _P(), _P(), _P(), _P()
            self._must(self.ole.CoCreateInstance(_guid(_ENUMERATOR), None, 23, _guid(_IENUMERATOR), C.byref(enumerator)), enumerator)
            self._must(_call(enumerator, 4, 0, 0, C.byref(device), types=(C.c_int, C.c_int, _P)), device)
            self._must(_call(device, 3, _guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2"), 23, None, C.byref(client), types=(_P, C.c_int, _P, _P)), client)
            self._must(_call(client, 8, C.byref(self.form), types=(_P,)))
            head = C.string_at(self.form, 18)
            self.channels, self.rate, self.block, self.bits = (int.from_bytes(head[a:b], "little") for a, b in ((2, 4), (4, 8), (12, 14), (14, 16)))
            if self.bits not in (16, 32):
                raise OSError("this sound format is not supported")
            self._must(_call(client, 3, 0, 0x20000, 10_000_000, 0, self.form, None, types=(C.c_int, C.c_uint, C.c_longlong, C.c_longlong, _P, _P)))  # shared, loopback, one second
            self._must(_call(client, 14, _guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317"), C.byref(capture), types=(_P, _P)), capture)
            self._must(_call(client, 10))
            self.client, self.capture = client, capture
        except BaseException:
            self.close()
            raise

    def _must(self, result: int, made=None) -> None:
        if result:
            raise OSError(f"the sound of the laptop cannot be read ({result & 0xFFFFFFFF:08X})")
        if made is not None:
            self.made.append(made)

    def read(self):
        """Everything since the last call; empty while nothing plays."""
        import numpy as np
        parts, size = [], C.c_uint32()
        while True:
            self._must(_call(self.capture, 5, C.byref(size), types=(_P,)))
            if not size.value:
                break
            data, frames, flags = _P(), C.c_uint32(), C.c_uint32()
            self._must(_call(self.capture, 3, C.byref(data), C.byref(frames), C.byref(flags), None, None, types=(_P, _P, _P, _P, _P)))
            if flags.value & 2 or not data:  # silence
                parts.append(np.zeros(frames.value, dtype=np.float32))
            else:
                raw = C.string_at(data, frames.value * self.block)
                one = np.frombuffer(raw, dtype=np.float32) if self.bits == 32 else np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768
                parts.append(one.reshape(-1, self.channels).mean(axis=1))
            self._must(_call(self.capture, 4, frames.value, types=(C.c_uint32,)))
        if not parts:
            return np.zeros(0, dtype=np.float32)
        mono = np.concatenate(parts)
        if self.rate == 48000:
            mono = mono[:len(mono) // 3 * 3].reshape(-1, 3).mean(axis=1)
        elif self.rate != 16000:
            mono = np.interp(np.arange(0, len(mono), self.rate / 16000), np.arange(len(mono)), mono)
        return np.nan_to_num(mono).astype(np.float32)

    def close(self) -> None:
        if getattr(self, "client", None):
            _call(self.client, 11)
            self.client = None
        for pointer in reversed(self.made):
            _call(pointer, 2)
        self.made = []
        if self.form.value:
            self.ole.CoTaskMemFree(self.form)
            self.form = _P()
        if self.started:
            self.ole.CoUninitialize()
            self.started = False
