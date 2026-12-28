"""Stay awake: the laptop stays usable from far away. And routines: one name for several orders."""
from __future__ import annotations

import asyncio
import contextvars
import ctypes
import datetime as dt
import logging
import re
import threading
import time

import psutil

from . import laptop, tools_pc, winaudio
from .actions import Risk, Tool

log = logging.getLogger(__name__)
DIM, AWAY, LOW, LONGEST = 10, 180, 20, 24 * 60


def idle() -> float:
    """Seconds since the last key or mouse movement."""
    return ((ctypes.windll.kernel32.GetTickCount() - laptop._last_input()) & 0xFFFFFFFF) / 1000


def hold(on: bool) -> None:
    """Asks Windows to keep the laptop and its screen on. It belongs to the calling thread, so always the main one."""
    if not ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(0x80000003 if on else 0x80000000)):
        raise RuntimeError("Windows did not accept that")


async def light(percent: int) -> None:
    await tools_pc.powershell("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | Select-Object -First 1) | "
                              "Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{Timeout=1;Brightness=[byte]$a.level} | Out-Null", env_args={"level": str(percent)})


class Awake:
    def __init__(self, core) -> None:
        self.core, self.job = core, None

    @property
    def until(self) -> float:
        return self.core.db.kv_get("awake", 0)

    async def begin(self, minutes: int = 0) -> str:
        minutes = max(5, min(LONGEST, minutes or 12 * 60))
        hold(True)
        self.core.db.kv_set("awake", time.time() + minutes * 60)
        self._run()
        battery = psutil.sensors_battery()
        power = "" if not battery or battery.power_plugged else f" It runs on battery, {round(battery.percent)}%, so plug it in if you can; at {LOW}% I stop."
        shut = "" if await asyncio.to_thread(self._usable) else " Right now it is locked, though: I can answer you, but not use apps until you sign in."
        return (f"Staying awake until {self._clock()}. The screen stays on and unlocked so I can use apps for you, and I dim it while you're away.{power}{shut} "
                "Keep the lid open, closing it still puts the laptop to sleep. Anyone next to it can use it too; say lock my laptop if that's a problem.")

    def _usable(self) -> bool:
        try:
            return bool(self.core.hands.front()[0])
        except Exception:
            return True

    def _clock(self) -> str:
        return dt.datetime.fromtimestamp(self.until).strftime("%I:%M %p").lstrip("0")

    async def end(self) -> bool:
        """Back to the owner's own Windows settings."""
        was = bool(self.until)
        self.core.db.kv_set("awake", 0)
        hold(False)
        if self.job and self.job is not asyncio.current_task():
            self.job.cancel()
        self.job = None
        await self._bright()
        return was

    def status(self) -> str:
        return f"Yes, I'm keeping the laptop awake until {self._clock()}." if self.until else "No, stay-awake mode is off. The laptop follows its own Windows settings."

    def resume(self) -> None:
        """After a restart of SHADOW."""
        if self.until:
            hold(True)
        if self.until or self.core.db.kv_get("awake_dim", 0):
            self._run()

    def _run(self) -> None:
        if not self.job or self.job.done():
            self.job = self.core.spawn(self._loop())

    async def _loop(self) -> None:
        last = time.time()
        while self.until:
            now = time.time()
            if now - last > 180:
                at = lambda t: dt.datetime.fromtimestamp(t).strftime("%I:%M %p").lstrip("0")
                hold(True)
                if now > self.until + 180:  # the mode ran out during that sleep; whoever opened the laptop now wants to use it
                    await self.end()
                    return
                await self.core.notify(f"The laptop was asleep from about {at(last)} to {at(now)}, maybe the lid was closed. I couldn't get your messages then.", brief=self.core.PLAIN)
            last = now
            try:
                if await self.look():
                    return
            except Exception:
                log.exception("stay awake")
            await asyncio.sleep(3 if self.core.db.kv_get("awake_dim", 0) else 20)
        await self._bright()

    async def look(self) -> bool:
        """One look at time, battery and whether someone is there. True when the mode is over."""
        away, battery = idle(), psutil.sensors_battery()
        low = battery and not battery.power_plugged and battery.percent <= LOW
        if low or time.time() >= self.until:
            await self.end()
            off = away > AWAY
            if off:  # nobody is there: not left bright and open
                threading.Thread(target=laptop.screen_off, daemon=True, name="screen off").start()
            why = f"Your laptop is at {round(battery.percent)}% and not plugged in" if low else "The time for staying awake is over"
            await self.core.notify(f"{why}, so I ended stay-awake mode" + (" and turned the screen off. I still answer you here, but I can't use apps until someone signs in." if off else "."), bool(low), brief=self.core.PLAIN)
            return True
        if away > AWAY and not self.core.db.kv_get("awake_dim", 0):
            now = await tools_pc.screen_brightness()
            if now > DIM:
                self.core.db.kv_set("awake_dim", now)
                await light(DIM)
        elif away < AWAY / 2:
            await self._bright()
        return False

    async def _bright(self) -> None:
        if before := self.core.db.kv_get("awake_dim", 0):
            self.core.db.kv_set("awake_dim", 0)
            try:
                if await tools_pc.screen_brightness() <= DIM + 5:  # otherwise somebody has set it since
                    await light(before)
            except Exception as exc:
                log.warning("brightness stayed: %s", type(exc).__name__)


# -- the owner's words ---------------------------------------------------------
_PC = r"(?:(?:the|my|mera|mere) )?(?:laptop|pc|computer|system)"
_HEY = r"(?:(?:hey |ok(?:ay)? )?shadow )?(?:(?:please|pls|can you|now) )?"
STAY = re.compile(rf"{_HEY}(?:stay awake(?: mode)?(?: on)?|keep (?:{_PC}|yourself|it) awake|keep {_PC} on|(?:turn on|switch on|start|enable|activate) (?:the )?(?:stay ?awake|awake)(?: mode)?|"
                  rf"(?:don'?t|do not|never) (?:let {_PC} (?:go to )?sleep|(?:go to )?sleep)|{_PC} ko (?:jag\w*|on|awake) (?:rakh\w*|rkh\w*)|{_PC} ko sone mat (?:de|do|dena))"
                  r"(?: for (?P<n>\d{1,3}(?:\.\d)?) ?(?P<u>h|hrs?|hours?|m|mins?|minutes?)| (?:till|until|til) (?P<h>\d{1,2})(?::(?P<m>\d\d))? ?(?P<ap>am|pm)?)?(?: (?:please|pls|now|ok))?")
UNSTAY = re.compile(rf"{_HEY}(?:stop (?:staying|keeping (?:{_PC}|it)) awake|(?:turn off|switch off|stop|end|disable|cancel) (?:the )?(?:stay ?awake|awake)(?: mode)?|stay ?awake(?: mode)? (?:off|band(?: karo)?)|let {_PC} sleep(?: again)?|you can sleep(?: now)?)")
STAYING = re.compile(rf"{_HEY}(?:is (?:the )?(?:stay ?awake)(?: mode)?(?: still)? on|stay ?awake(?: mode)? status|are you (?:still )?(?:staying|keeping {_PC}) awake)")


def awake_order(text: str, now: dt.datetime | None = None) -> dict | None:
    t = " ".join(re.sub(r"[^\w':. ]", " ", text.lower().replace("’", "'").replace("stay-awake", "stay awake")).split()).strip(" .")
    if UNSTAY.fullmatch(t):
        return {"do": "off"}
    if STAYING.fullmatch(t):
        return {"do": "status"}
    if not (m := STAY.fullmatch(t)):
        return None
    if m["n"]:
        return {"do": "on", "minutes": round(float(m["n"]) * (60 if m["u"][0] == "h" else 1))}
    if m["h"]:
        now, hour, minute = now or dt.datetime.now(), int(m["h"]), int(m["m"] or 0)
        if hour > 23 or minute > 59 or m["ap"] and not 1 <= hour <= 12:
            return None
        hours = [hour % 12 + (12 if m["ap"] == "pm" else 0)] if m["ap"] else [hour] if hour > 12 or hour == 0 else [hour % 12, hour % 12 + 12]
        ahead = [(((h * 60 + minute) - (now.hour * 60 + now.minute)) % 1440) or 1440 for h in hours]
        return {"do": "on", "minutes": min(ahead)}
    return {"do": "on"}


# -- routines --------------------------------------------------------------------
_KIND = r"(?:mode|routine|protocol)"
_NAME = r"[\"'“]?(?P<name>[\w][\w' -]{1,38}?)[\"'”]?"
RESERVED = {"dark", "light", "airplane", "aeroplane", "flight", "exam", "stay awake", "awake", "sleep", "focus", "guest", "power", "performance", "best performance", "high performance", "balanced", "power saver", "battery saver", "efficiency", "eco", "turbo", "the", "this", "that", "new"}
_LEAD = r"\W*(?:(?:hey |ok(?:ay)? )?shadow\W+)?(?:(?:please|pls|can you|now)\s+)?"
MAKE = [re.compile(p, re.I | re.S) for p in (
    rf"{_LEAD}(?:when(?:ever)?|if|jab(?: bhi)?) (?:i say|i tell you|main bol\w*|mai bol\w*) {_NAME} {_KIND}\W+(?:then |you (?:should |have to )?|to |tab |i want you to )?(?P<steps>.+)",
    rf"{_LEAD}(?:make|create|save|set up|add)(?: me)? (?:an? |my |the )?(?:new )?{_KIND} (?:called |named |for )?{_NAME}(?: {_KIND})?(?:\s*[:,-]\s*| (?:to|that|which|with|where you) )(?P<steps>.+)",
    rf"{_LEAD}(?:make|create|save|set up|add|change)(?: me)? (?:an? |my |the )?(?:new )?{_NAME} {_KIND}(?:\s*[:,-]\s*| (?:to|that|which|with|where you|means) )(?P<steps>.+)",
    rf"{_LEAD}(?:my )?{_NAME} {_KIND}(?:\s*[:=]\s*| (?:means|should|is when you|matlab) )(?P<steps>.+)")]
LIST = re.compile(rf"(?i){_LEAD}(?:(?:show|list|tell)(?: me)? |what are |which )?(?:all )?(?:my |saved |the )*(?:routines|protocols|modes)(?: do i have| have i saved| list)?\W*")
SHOW = re.compile(rf"(?i){_LEAD}(?:what does (?:my |the )?{_NAME} {_KIND} do|(?:show|explain)(?: me)? (?:my |the )?{_NAME.replace('name', 'name2')} {_KIND}|what(?:'s| is) in (?:my |the )?{_NAME.replace('name', 'name3')} {_KIND})\W*")
DROP = re.compile(rf"(?i){_LEAD}(?:delete|remove|forget) (?:my |the )?{_NAME} {_KIND}\W*")
EXTEND = re.compile(rf"(?is){_LEAD}add (?P<step>.+) to (?:my |the )?{_NAME} {_KIND}\W*")
LESS = re.compile(rf"(?is){_LEAD}(?:remove|take out|drop) (?P<step>.+) from (?:my |the )?{_NAME} {_KIND}\W*")
OFF = re.compile(rf"(?i){_LEAD}(?:(?:stop|end|exit|leave|turn off|switch off|deactivate) (?:the |my )?{_NAME} {_KIND}|(?:the |my )?{_NAME.replace('name', 'name2')} {_KIND} (?:off|over|done|band(?: karo)?))\W*")
_DO = r"(?:open|close|mute|unmute|set|turn|switch|stay|keep|play|pause|show|tell|send|start|stop|lock|dim|remind|text|message|ask|read|check|give|brief|focus|volume|brightness|sound|launch|put|make|bluetooth|wifi|dark|light|go|what|who|how|when)"
_BOUND = re.compile(r"(?i)^(?:open|launch|go to)\b[^,;\n]*$")  # "open YouTube and play lofi" is one job
_running: contextvars.ContextVar[bool] = contextvars.ContextVar("routine", default=False)


def split(steps: str) -> list[str]:
    """One order each. When it isn't clear that "and" starts a new one, it stays together."""
    out: list[str] = []
    for part in re.split(r"\s*(?:\n|;|,(?!\d)|(?<!\d)\.\s|\b(?:and )?then\b)\s*", steps):
        part = re.sub(r"^(?:\d+[.)]|[-*•])\s*", "", part.strip())
        part = re.sub(r"(?i)^(?:and|also|please|aur)\s+", "", part).strip(" .")
        while part:
            m = re.search(rf"(?i)\s+(?:and|aur)\s+(?={_DO}\b)", part)
            if not m or _BOUND.match(part[:m.start()]) and re.match(r"(?i)(?:play|send|ask|text|message|tell|start|read|check|show|go|put)\b", part[m.end():]):
                out.append(part)
                break
            out.append(part[:m.start()])
            part = part[m.end():]
    return out[:12]


def listed(steps: str) -> str:
    return "\n".join(f"{n}. {s}" for n, s in enumerate(split(steps), 1))


async def run(core, name: str, steps: str, channel: str, gate=None) -> str:
    """Every step is an order of its own, with the same limits and approvals, and is told with what really came back."""
    sound = None
    try:
        sound = await asyncio.to_thread(winaudio.speakers)
    except Exception:
        pass
    awake, mark, told = bool(core.awake.until), _running.set(True), []
    try:
        for step in split(steps):
            try:
                said = await core.handle(step, channel, gate=gate)
            except Exception as exc:
                log.warning("routine step failed: %s", type(exc).__name__)
                said = f"That didn't work: {str(exc)[:150]}"
            told.append((step, (said or "No answer.").strip()))
    finally:
        _running.reset(mark)
    core.db.kv_set("routine_on", {"name": name, "sound": sound, "awake": bool(core.awake.until) and not awake})
    if channel == "voice":
        bad = [s for s, t in told if re.match(r"(?i)(?:i couldn'?t|i can'?t|that didn'?t|i need your yes|honestly, nothing)", t)]
        return f"{name.capitalize()} mode is on." if not bad else f"{name.capitalize()} mode ran, but this did not work: {', '.join(bad)}."
    return f"{name.capitalize()} mode:\n" + "\n".join(f"• {s}: {t[:900]}" for s, t in told)


async def stop(core, name: str) -> str:
    state = core.db.kv_get("routine_on", {}) or {}
    if state.get("name") != name:
        return f"{name.capitalize()} mode isn't on."
    core.db.kv_set("routine_on", {})
    done = []
    if state.get("awake") and await core.awake.end():
        done.append("stay-awake is off")
    if sound := state.get("sound"):
        try:
            await asyncio.to_thread(winaudio.speakers, sound["volume"], sound["muted"])
            done.append(f"the volume is back at {round(sound['volume'] * 100)}%" + (" and muted, as before" if sound["muted"] else ""))
        except Exception as exc:
            log.warning("sound stayed: %s", type(exc).__name__)
    return f"{name.capitalize()} mode is off" + (f": {' and '.join(done)}" if done else "") + ". What it opened stays open."


async def direct(core, text: str, channel: str, gate=None) -> str | None:
    if _running.get() or len(text) > 2000:
        return None  # a routine never starts or changes routines
    known = core.db.kv_get("protocols", {})
    clean = lambda n: re.sub(rf"(?:^(?:my|the|a) )|(?: {_KIND}$)", "", " ".join((n or "").lower().split()))
    if LIST.fullmatch(text) and re.search(r"(?i)routines|protocols|my modes|modes do i|saved modes", text):
        return "\n\n".join(f"{n.capitalize()} mode\n{listed(s)}" for n, s in known.items()) or "No routines yet. Tell me, for example: college mode means stay awake, mute, show my plan"
    if (m := SHOW.fullmatch(text)) and (name := clean(m["name"] or m["name2"] or m["name3"])) in known:
        return f"{name.capitalize()} mode:\n{listed(known[name])}"
    if (m := OFF.fullmatch(text)) and (name := clean(m["name"] or m["name2"])) in known:
        return await stop(core, name)
    if (m := DROP.fullmatch(text)) and (name := clean(m["name"])) in known:
        core.db.kv_set("protocols", {n: s for n, s in known.items() if n != name})
        return f"{name.capitalize()} mode is deleted. It was:\n{listed(known[name])}"
    if (m := EXTEND.fullmatch(text)) and (name := clean(m["name"])) in known:
        known[name] = "\n".join((split(known[name]) + split(m["step"]))[:12])
        core.db.kv_set("protocols", known)
        return f"Added. {name.capitalize()} mode now:\n{listed(known[name])}"
    if (m := LESS.fullmatch(text)) and (name := clean(m["name"])) in known:
        want = " ".join(m["step"].lower().split())
        left = [s for s in split(known[name]) if want not in s.lower()]
        if len(left) == len(split(known[name])) or not left:
            return f"I didn't change it. {name.capitalize()} mode is:\n{listed(known[name])}"
        known[name] = "\n".join(left)
        core.db.kv_set("protocols", known)
        return f"Removed. {name.capitalize()} mode now:\n{listed(known[name])}"
    if "?" not in text:
        for pattern in MAKE:
            if (m := pattern.fullmatch(text)) and 3 <= len(name := clean(m["name"])) <= 40 and name not in RESERVED and len(name.split()) <= 4 and (steps := split(m["steps"])):
                core.db.kv_set("protocols", {**known, name: "\n".join(steps)[:1500]})
                return f"Saved. Say \"{name} mode\" and I do this, one after another:\n{listed(chr(10).join(steps))}\nSay \"{name} mode off\" to end it."
    if steps := core.protocol(text):
        name = next(n for n, s in known.items() if s == steps and re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text.lower()))
        return await run(core, name, steps, channel, gate)
    return None


def build(core) -> list[Tool]:
    box = core.awake = Awake(core)

    async def stay(a, ctx):
        if a["do"] == "on":
            return await box.begin(a.get("minutes") or 0)
        if a["do"] == "status":
            return box.status()
        return "Stay-awake mode is off. The laptop follows its own Windows settings again." if await box.end() else "Stay-awake mode wasn't on."

    return [Tool("stay_awake", "Keep the laptop awake with its screen on and unlocked, so the owner can use it through you from far away; on, off or status. minutes: how long, 12 hours if not said", stay,
                 {"do": {"type": "string", "enum": ["on", "off", "status"]}, "minutes": {"type": "integer"}}, ("do",), Risk.LOW, taint_safe=False, timeout=60)]
