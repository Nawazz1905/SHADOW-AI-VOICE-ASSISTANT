"""The laptop's own switches: screen, power mode, radios, timeouts. Set directly through Windows, without mouse or AI."""
from __future__ import annotations

import asyncio
import ctypes
import re
import threading
import time
import uuid

import psutil

from . import tools_pc, winaudio
from .actions import Risk, Tool

MODES = {"efficiency": "961cc777-2547-4f9d-8174-7d86181b8a7a", "balanced": "00000000-0000-0000-0000-000000000000", "performance": "ded574b5-45a0-4f42-8737-46345c09c238"}
MODE_NAMES = {"efficiency": "best power efficiency", "balanced": "balanced", "performance": "best performance"}
RADIOS = """Add-Type -AssemblyName System.Runtime.WindowsRuntime
$as=([System.WindowsRuntimeSystemExtensions].GetMethods()|?{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0]
function W($o,$t){$k=$as.MakeGenericMethod($t).Invoke($null,@($o)); if(-not $k.Wait(12000)){throw 'Windows did not answer'}; $k.Result}
[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime]|Out-Null
$all=W ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
if($a.to){ W ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus])|Out-Null
 foreach($r in $all){ if($a.kinds -split ',' -contains "$($r.Kind)"){ W ($r.SetStateAsync($a.to)) ([Windows.Devices.Radios.RadioAccessStatus])|Out-Null } }; Start-Sleep -Milliseconds 700 }
$all|%{"$($_.Kind)=$($_.State)"}"""
KINDS = {"bluetooth": "Bluetooth", "wifi": "WiFi", "airplane": "WiFi,Bluetooth"}


def _guid(text: str):
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def power_mode(new: str = "") -> str:
    """The mode Windows shows under Settings, Power. Read again after a change, so the answer is what is really set."""
    api, now = ctypes.windll.powrprof, (ctypes.c_byte * 16)()
    if new and (code := api.PowerSetActiveOverlayScheme(ctypes.byref(_guid(MODES[new])))):
        raise RuntimeError(f"Windows refused the power mode ({code})")
    if code := api.PowerGetActualOverlayScheme(ctypes.byref(now)):
        raise RuntimeError(f"this laptop has no power modes ({code})")
    found = str(uuid.UUID(bytes_le=bytes(now)))
    return next((k for k, v in MODES.items() if v == found), "custom")


async def radios(kinds: str = "", to: str = "") -> dict[str, str]:
    text = await tools_pc.powershell(RADIOS, timeout=40, env_args={"kinds": kinds, "to": to})
    return dict(line.split("=", 1) for line in text.split() if "=" in line)


def _last_input() -> int:
    info = (ctypes.c_uint * 2)(8, 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
    return info[1]


def screen_off(wait: float = 1.5, most: float = 8 * 3600) -> None:
    """Only the screen. On this kind of laptop Windows would fall asleep with it, so it is asked to stay awake until someone is back."""
    kernel, user = ctypes.windll.kernel32, ctypes.windll.user32
    time.sleep(wait)  # the key that sent the order must be up again, or it wakes the screen
    kernel.SetThreadExecutionState(ctypes.c_uint(0x80000001))
    try:
        user.PostMessageW(0xFFFF, 0x112, 0xF170, 2)
        time.sleep(2)
        since, end = _last_input(), time.time() + most
        while _last_input() == since and time.time() < end:
            time.sleep(1)
    finally:
        kernel.SetThreadExecutionState(ctypes.c_uint(0x80000000))


def screen_on() -> None:
    ctypes.windll.kernel32.SetThreadExecutionState(2)
    for step in (1, -1):
        ctypes.windll.user32.mouse_event(1, step, 0, 0, 0)


def suspend() -> None:
    """Real sleep. The usual rundll32 line would hibernate a laptop that has hibernation switched on."""
    from ctypes import wintypes
    can = ctypes.create_string_buffer(256)  # SYSTEM_POWER_CAPABILITIES; 3 to 5 are the old kinds of sleep
    if ctypes.windll.powrprof.GetPwrCapabilities(can) and not any(can.raw[3:6]):
        # A laptop with modern standby has no other sleep: the call below would hibernate it, which looks like a shutdown. There, screen off is sleep.
        time.sleep(1.5)  # the key that sent the order must be up again
        ctypes.windll.user32.PostMessageW(0xFFFF, 0x112, 0xF170, 2)
        return
    adv, kernel = ctypes.WinDLL("advapi32", use_last_error=True), ctypes.windll.kernel32
    token, luid = wintypes.HANDLE(), ctypes.c_int64()
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    adv.OpenProcessToken(wintypes.HANDLE(kernel.GetCurrentProcess()), 0x28, ctypes.byref(token))
    adv.LookupPrivilegeValueW(None, "SeShutdownPrivilege", ctypes.byref(luid))
    wanted = ctypes.create_string_buffer((1).to_bytes(4, "little") + luid.value.to_bytes(8, "little", signed=True) + (2).to_bytes(4, "little"), 16)
    adv.AdjustTokenPrivileges(token, False, wanted, 0, None, None)
    kernel.CloseHandle(token)
    if not ctypes.windll.powrprof.SetSuspendState(0, 0, 0):
        raise RuntimeError("Windows did not go to sleep")


# Orders in the owner's words, English and Hinglish. The filler goes first, then the whole rest must fit.
_FILLER = re.compile(r"\b(?:hey|hi|ok|okay|shadow|please|pls|plz|can|could|you|now|rn|yaar|bro|my|the|mera|meri|mere|ka|ki|ke|ko|zara|jara|thoda|thodi|thora|a|little|bit|just|kar|kr|karo|kro|krdo|kardo|kardena|do|de|dena|dijiye|na|for me|laptop(?:'?s)?|pc|computer(?:'?s)?|windows|system)\b")
_SCREEN, _SWITCH = r"(?:screen|display|monitor)", r"(?:turn|switch|put)"
_OFF, _ON = r"(?:off|band|bandh|bnd)", r"(?:on|chalu|chaalu|start)"
_WHAT = {"bluetooth": "bluetooth", "blue tooth": "bluetooth", "wifi": "wifi", "wi-fi": "wifi", "wi fi": "wifi", "airplane mode": "airplane", "aeroplane mode": "airplane", "flight mode": "airplane"}
_RADIO = "(?P<r>" + "|".join(_WHAT) + ")"
_LEVEL = r"(?P<w>brightness|volume|sound|awaa?z)"
_UP, _DOWN = r"(?:up|higher|zyada|jyada|badha\w*|brighter|increase|raise|brighten)", r"(?:down|lower|kam|ghata\w*|dimmer|darker|decrease|reduce|dim)"
_MODE = r"(?P<m>best performance|high performance|performance|turbo|balanced|power saver|power saving|battery saver|battery saving|power efficiency|efficiency|eco)"


def _full(pattern: str, text: str):
    return re.fullmatch(pattern, text)


def order(text: str) -> tuple[str, dict] | None:
    """(tool, arguments) for a plain order about the laptop itself, or None."""
    if len(text) > 120:
        return None
    from .modes import awake_order
    if stay := awake_order(text):
        return "stay_awake", stay
    t = " ".join(re.sub(r"[^\w%' -]", " ", _FILLER.sub(" ", text.lower())).split())
    if _full(rf"{_SWITCH} off {_SCREEN}|{_SWITCH} {_SCREEN} off|{_SCREEN} {_OFF}|(?:put )?{_SCREEN} to sleep|sleep {_SCREEN}|shut ?(?:down |off )?{_SCREEN}(?: off)?", t):
        return "laptop_setting", {"what": "screen", "to": "off"}
    if _full(rf"{_SWITCH} on {_SCREEN}|{_SWITCH} {_SCREEN} on|{_SCREEN} {_ON}|wake(?: up)? {_SCREEN}", t):
        return "laptop_setting", {"what": "screen", "to": "on"}
    if m := _full(rf"(?:{_SWITCH} (?P<a>on|off) {_RADIO}|(?P<e>enable|disable) (?P<r2>{'|'.join(_WHAT)}))", t):
        return "laptop_setting", {"what": _WHAT[m["r"] or m["r2"]], "to": m["a"] or ("on" if m["e"] == "enable" else "off")}
    if m := _full(rf"(?:{_SWITCH} )?{_RADIO} (?:(?P<on>{_ON})|{_OFF})", t):
        return "laptop_setting", {"what": _WHAT[m["r"]], "to": "on" if m["on"] else "off"}
    if m := _full(rf"(?:(?:{_SWITCH}|switch|change|set|go|use|enable|activate)(?: (?:on|to|in|into))? )?(?:power mode (?:to )?)?{_MODE}(?: mode)?(?: (?:on|me|mein|pe))?", t):
        if "mode" in t or re.match(rf"{_SWITCH}|change|set|use|enable|activate", t):
            word = m["m"]
            return "laptop_setting", {"what": "power_mode", "to": "performance" if "performance" in word or word == "turbo" else "balanced" if word == "balanced" else "efficiency"}
    kind = lambda word: "brightness" if word in ("brightness", "screen", "display") else "volume"
    if m := _full(rf"(?:(?:set|make|change|put|turn|increase|raise|decrease|reduce|lower)(?: up| down)? )?{_LEVEL}(?: up| down)?(?: (?P<to>to|at))? (?P<n>\d{{1,3}}) ?(?:%|percent)?(?: (?:pe|par|tak))?", t):
        if m["to"] or not re.search(rf"\b(?:{_UP}|{_DOWN})\b", t):
            return kind(m["w"]), {"percent": min(100, int(m["n"]))}
    if m := _full(rf"(?:(?:set|make|put|turn) )?(?:{_LEVEL}(?: to| at)? (?P<l>full|max(?:imum)?|highest|half|min(?:imum)?|lowest)|(?P<l2>full|max(?:imum)?|half|min(?:imum)?) (?P<w2>brightness|volume))", t):
        word = m["l"] or m["l2"]
        return kind(m["w"] or m["w2"]), {"percent": 50 if word == "half" else 10 if word.startswith(("min", "low")) else 100}
    if m := _full(rf"(?:(?:turn|make|set) )?(?:(?:(?P<u>{_UP})|{_DOWN}) (?P<w>brightness|volume|screen|display)|(?P<w2>brightness|volume|screen|display) (?:(?P<u2>{_UP})|{_DOWN}))(?: by (?P<n>\d{{1,2}}) ?(?:%|percent)?)?", t):
        what = kind(m["w"] or m["w2"])
        if what == "brightness" or m["n"]:
            return what, {"change": "up" if m["u"] or m["u2"] else "down", **({"by": int(m["n"])} if m["n"] else {})}
    if m := _full(r"(?P<d>shut ?down|restart|reboot) (?:in|after) (?P<n>\d{1,3}) ?(?P<h>h|hrs?|hours?|m|mins?|minutes?)", t):
        return "power", {"do": "shutdown" if m["d"].startswith("shut") else "restart", "minutes": int(m["n"]) * (60 if m["h"][0] == "h" else 1)}
    if _full(r"(?:(?:what'?s|what is|how much|check|show|tell me) )?(?:is )?(?:battery|brightness|volume|power mode)(?: level| percentage| percent)?(?: (?:is )?(?:left|kitn[aei](?: hai)?|how much|remaining))?", t) and not _full(r"brightness|volume|power mode", t):
        return "laptop_status", {}
    return None


def build(core) -> list[Tool]:
    S, I = {"type": "string"}, {"type": "integer"}

    async def radio_later(kinds: str) -> None:
        await asyncio.sleep(8)  # so that the answer still gets out
        await radios(kinds, "Off")

    async def setting(a, ctx):
        what, to = a["what"], str(a["to"]).strip().lower()
        if what == "screen":
            if to == "off":
                threading.Thread(target=screen_off, daemon=True, name="screen off").start()
                return "Turning only the screen off. I stay awake; move the mouse or press a key to get it back. Windows then asks you to sign in."
            screen_on()
            return "The screen is on."
        if what == "power_mode":
            if to not in MODES:
                raise ValueError("the power mode must be efficiency, balanced or performance")
            now = await asyncio.to_thread(power_mode, to)
            if now != to:
                raise RuntimeError(f"Windows kept the {MODE_NAMES.get(now, now)} mode")
            return f"Power mode: {MODE_NAMES[to]}."
        if what in ("screen_timeout", "sleep_timeout"):
            minutes = 0 if to in ("never", "off") else int(re.sub(r"\D", "", to) or -1)
            if not 0 <= minutes <= 600:
                raise ValueError("give minutes from 1 to 600, or never")
            for supply in ("ac", "dc"):
                code, text = await tools_pc.run_process(["powercfg", "/change", f"{'monitor' if what == 'screen_timeout' else 'standby'}-timeout-{supply}", str(minutes)], timeout=15)
                if code:
                    raise RuntimeError(text.strip()[:200])
            thing, does = ("screen", "turns off") if what == "screen_timeout" else ("laptop", "goes to sleep")
            return f"The {thing} {does} after {minutes} minutes without use." if minutes else f"The {thing} never {does} by itself."
        if to not in ("on", "off"):
            raise ValueError("say on or off")
        # Airplane mode here means both radios off. Windows has no official way in for its own airplane switch.
        state, kinds = ("Off" if (to == "off") != (what == "airplane") else "On"), KINDS[what]
        name = {"bluetooth": "Bluetooth", "wifi": "Wi-Fi", "airplane": "Wi-Fi and Bluetooth"}[what]
        if state == "Off" and "WiFi" in kinds:
            if ctx.channel == "telegram":
                core.db.kv_set("wifi_back", time.time() + 600)
                core._radio = asyncio.create_task(radio_later(kinds))
                return f"{name} goes off in a few seconds. You couldn't reach me here without it, so I switch Wi-Fi back on after 10 minutes."
            core.db.kv_set("wifi_back", 0)
            core._radio = asyncio.create_task(radio_later(kinds))
            return f"{name} goes off in a few seconds. Without internet I can't talk or use Telegram; type wifi on in my window or use the taskbar to get it back."
        if "WiFi" in kinds:
            core.db.kv_set("wifi_back", 0)
        now = await radios(kinds, state)
        if any(now.get(k) != state for k in kinds.split(",")):
            raise RuntimeError(f"{name} did not switch: {now or 'none found'}")
        return f"{name} {'are' if what == 'airplane' else 'is'} {state.lower()}."

    async def status(a, ctx):
        battery = psutil.sensors_battery()
        sound, light, mode, radio = await asyncio.gather(asyncio.to_thread(winaudio.speakers), tools_pc.screen_brightness(), asyncio.to_thread(power_mode), radios(), return_exceptions=True)
        rows = [f"Battery {round(battery.percent)}%{', charging or plugged in' if battery.power_plugged else ''}" if battery else ""]
        rows.append(f"volume {round(sound['volume'] * 100)}%{' (muted)' if sound['muted'] else ''}" if isinstance(sound, dict) else "")
        rows.append(f"brightness {light}%" if isinstance(light, int) else "")
        rows.append(f"power mode {MODE_NAMES.get(mode, mode)}" if isinstance(mode, str) else "")
        rows += [f"{'Wi-Fi' if k == 'WiFi' else k} {v.lower()}" for k, v in radio.items()] if isinstance(radio, dict) else []
        return ", ".join(r for r in rows if r) + "."

    def risk(a, ctx):
        radio = a.get("what") in KINDS
        named = re.search(r"(?i)wi-? ?fi|blue ?tooth|(?:air|aero)plane|flight", ctx.said or "")
        return Risk.ASK if radio and not named else Risk.LOW

    return [Tool("laptop_setting", "Change a setting of the laptop directly. screen: on or off (only the display, the laptop keeps running). power_mode: efficiency, balanced or performance. bluetooth, wifi, airplane: on or off. screen_timeout and sleep_timeout: minutes or never", setting,
                 {"what": {**S, "enum": ["screen", "power_mode", "bluetooth", "wifi", "airplane", "screen_timeout", "sleep_timeout"]}, "to": S}, ("what", "to"), risk=risk, needs_ctx=True, taint_safe=True, timeout=60),
            Tool("laptop_status", "Battery, volume, brightness, power mode, Wi-Fi and Bluetooth right now", status, timeout=60)]


async def bring_wifi_back(core) -> None:
    """After an order from the phone Wi-Fi is never left off, also not when SHADOW was restarted meanwhile."""
    at = core.db.kv_get("wifi_back", 0)
    if at and time.time() > at:
        core.db.kv_set("wifi_back", 0)
        if (await radios("WiFi", "On")).get("WiFi") != "On":
            core.db.kv_set("wifi_back", time.time() + 60)
