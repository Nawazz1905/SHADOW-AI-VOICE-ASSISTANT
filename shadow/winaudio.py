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
