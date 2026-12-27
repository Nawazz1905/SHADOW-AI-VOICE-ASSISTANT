"""The clock: the time, timers, alarms and a stopwatch. No AI is needed for any of it, and an alarm rings until somebody stops it."""
from __future__ import annotations

import asyncio
import datetime as dt
import re
import time

from .db import new_id
from .actions import Risk, Tool
from .basics import CITIES

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_ONES = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(), 1)}
_TENS = {w: i * 10 for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_LEAD = r"\W*(?:(?:hey|ok|okay|shadow|please|pls|can you|could you|will you|now|just|also)\b\W*)*"
_TAIL = r"(?:\W+(?:please|pls|now|rn|right|right now|okay|ok|for me|yaar|bro|shadow|thanks|then))*\W*"
_DUR = r"(?:\d+(?:\.\d+)?)[ -]*(?:hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\b"
LONG = re.compile(rf"(?i){_DUR}(?:\s*(?:,|and)?\s*{_DUR})*")
PART = re.compile(r"(?i)(\d+(?:\.\d+)?)[ -]*([hms])")
AT = re.compile(r"(?i)\b(?P<h>\d{1,2})(?:[:. ](?P<m>[0-5]\d))?\s*(?P<ap>a\.?m\b\.?|p\.?m\b\.?|o'?clock|baje|in the (?:morning|afternoon|evening)|at night|tonight)?(?![\d%])")
TIMER, ALARM = re.compile(r"(?i)\b(?:timers?|count ?downs?)\b"), re.compile(r"(?i)\b(?:alarms?|wake me|utha (?:do|dena)|jaga (?:do|dena))\b")
OTHER = re.compile(r"(?i)\b(?:rest|focus|study|pomodoro|sleep) ?timer\b|\bremind\b|\band (?:then )?(?:open|close|play|send|text|turn|lock|show|tell)\b")
SET = re.compile(rf"(?i){_LEAD}(?:(?:i )?(?:want|need)|give me|set|start|put|make|create|add|run|begin|keep|timer|count ?down|alarm|wake me|an? |\d|every\b|laga\w*)|\b(?:laga|utha|jaga|set kar|start kar)\w* ?(?:do|de|dena|dijiye)?\W*$")
NOT_SET = re.compile(r"(?i)\b(?:why|did|didn'?t|don'?t|do not|never|how|what|when|if|asked|have you|was|were)\b")
CANCEL = re.compile(rf"(?i){_LEAD}(?:stop|cancel|delete|remove|turn off|end|clear|kill|switch off|band kar\w*)\b.{{0,40}}\b(?:timers?|alarms?|count ?downs?)\b|.{{0,40}}\b(?:timers?|alarms?) (?:band|cancel|delete)\b")
HOLD = re.compile(rf"(?i){_LEAD}(?P<do>pause|hold|resume|continue|unpause)\b.{{0,20}}\btimers?{_TAIL}")
MORE = re.compile(rf"(?i){_LEAD}(?:add|extend|give)\b.{{0,20}}?(?P<n>{_DUR})(?: more)?(?: (?:to|on|for))?.{{0,12}}\btimers?{_TAIL}")
SEE = re.compile(rf"(?i){_LEAD}(?:let me |i want to |want to )?(?:show|see|check|open|read|list|tell me|where|how (?:much|long)|any|do i have|is (?:the|my|there)|are (?:the|my|there)|what(?:'?s| is| are| about)|which)\b(?!.*\b(?:app|website|video)\b).{{0,40}}\b(?:timers?|alarms?|count ?downs?)\b.*|{_LEAD}(?:my |the |all )*(?:timers|alarms|timer|alarm)(?: status| left)?{_TAIL}")
LEFT = re.compile(rf"(?i){_LEAD}how (?:much|long)(?: time)?(?: is)? (?:left|remaining|more){_TAIL}")
WATCH = re.compile(rf"(?i){_LEAD}(?:(?P<do>start|begin|stop|end|pause|resume|continue|reset|clear|lap|restart|show|check|open|see|how long (?:is|on))\b\W*)?(?:me )?(?:the |my |a |an? new )*stop ?watch(?: (?P<do2>lap|reset|stop|start|time))?{_TAIL}")
LAP = re.compile(rf"(?i){_LEAD}(?:new |next )?lap{_TAIL}")
SNOOZE = re.compile(rf"(?i){_LEAD}(?:let me sleep |give me |i need )?(?:snooze(?: (?:it|the alarm|alarm))*(?: for)?(?:\s*(?P<a>{_DUR}))?|(?P<b>\d+ more (?:minutes?|mins?))){_TAIL}")
QUIET = re.compile(rf"(?i){_LEAD}(?:stop|enough|quiet|shut up|shh+|off|turn (?:it|that) off|stop (?:it|that|ringing|the (?:sound|noise|alarm|timer))|okay|ok|got it|i'?m (?:awake|up)|i am (?:awake|up)|uth ga\w+|bas|dismiss){_TAIL}")
TIME = re.compile(rf"(?i){_LEAD}(?:(?:no,? )?i (?:asked|said|meant)(?: you)?,? )?(?:(?:tell me |what(?:'?s| is) )?(?:the )?(?:current )?time|what time is it|time kya (?:hua|ho raha)(?: hai)?|kitne baje(?: hai| hain| hue)?|(?:show |tell )?(?:me )?(?:the |your )?clock){_TAIL}")
FILL = re.compile(rf"(?i)^(?:me|now|today|tonight|it|right|okay|ok|please|the|a)?{_TAIL}$")


def numbers(text: str) -> str:
    """"An hour and a half" and "half past seven" as figures, so one reader is enough."""
    text = re.sub(rf"(?i)\b(?:({'|'.join(_TENS)})(?:[ -]({'|'.join(list(_ONES)[:9])}))?|({'|'.join(sorted(_ONES, key=len, reverse=True))}))\b", lambda m: str(_ONES[m[3].lower()] if m[3] else _TENS[m[1].lower()] + _ONES.get((m[2] or "").lower(), 0)), text)
    for old, now in ((r"\bhalf past (\d{1,2})\b", r"\1:30"), (r"\bquarter past (\d{1,2})\b", r"\1:15"), (r"\bquarter to (\d{1,2})\b", lambda m: f"{(int(m[1]) - 2) % 12 + 1}:45"), (r"\bnoon\b", "12 pm"), (r"\bmidnight\b", "12 am"),
                     (r"\b(?:an|1) hour and a half\b", "90 minutes"), (r"\b(\d+) and a half (hours?|minutes?)\b", r"\1.5 \2"), (r"\b(\d+) (hours?|minutes?) and a half\b", r"\1.5 \2"), (r"\b(?:a )?half (?:an? )?hour\b", "30 minutes"),
                     (r"\b(?:a )?quarter (?:of )?an hour\b", "15 minutes"), (r"\bhalf a minute\b", "30 seconds"), (r"\ban? (hour|minute|min|second)\b", r"1 \1"), (r"\b(\d+) ghante?\b", r"\1 hours")):
        text = re.sub(f"(?i){old}", now, text)
    return text


def seconds(text: str) -> float:
    return sum(float(n) * {"h": 3600, "m": 60, "s": 1}[u.lower()] for n, u in PART.findall(text))


def repeats(text: str) -> list[int]:
    if re.search(r"(?i)\b(?:every ?day|daily|each day|every (?:single )?(?:day|morning|night|evening)|roz)\b", text):
        return list(range(7))
    if re.search(r"(?i)\b(?:(?:every |on )?week ?days?)\b", text):
        return list(range(5))
    if re.search(r"(?i)\b(?:(?:every |on )?week ?ends?)\b", text):
        return [5, 6]
    return [i for i, d in enumerate(DAYS) if re.search(rf"(?i)\b{d}s?\b", text)] if re.search(r"(?i)\bevery\b", text) else []


def label(text: str) -> str:
    """What it is for, from what is left once the time is taken out."""
    text = re.sub(r"(?i)\b(?:every ?day|daily|each day|every (?:single )?(?:day|morning|night|evening)|(?:every |on )?week ?(?:days?|ends?)|tomorrow|today|tonight|every|(?:on )?(?:" + "|".join(DAYS) + r")s?)\b", " ", text)
    m = re.search(r"(?i)\b(?:for|to|called|named|saying|because of)\s+(?!(?:for|at|in|on|to|the|and)\b\s*\W*$)(?!(?:for|at|in|on)\s)([^\W\d].*)$", text)
    what = re.sub(rf"(?i){_TAIL}$", "", m[1]).strip(" .,!?") if m else ""
    return "" if FILL.fullmatch(what) or re.fullmatch(r"(?i)(?:at|in|on|and|me|my|up|\W)+", what) else what[:80]


def parse(text: str) -> tuple | None:
    """What a sentence asks of the clock. Nothing is done here."""
    if len(text) > 160:
        return None
    if TIME.fullmatch(text):
        return ("time",)
    if (m := WATCH.fullmatch(text)):
        do = (m["do"] or m["do2"] or "show").lower()
        return ("watch", {"begin": "start", "restart": "start", "end": "stop", "pause": "stop", "continue": "resume", "clear": "reset"}.get(do, do if do in ("start", "stop", "resume", "reset", "lap") else "show"))
    if LAP.fullmatch(text):
        return ("watch", "lap")
    said = numbers(text)
    if OTHER.search(said):
        return None
    if LEFT.fullmatch(said):
        return ("left",)
    kind = "timer" if TIMER.search(said) else "alarm" if ALARM.search(said) else ""
    if not kind:
        return None
    if CANCEL.match(said):
        return ("cancel", kind, said)
    if m := HOLD.fullmatch(said):
        return ("hold", m["do"].lower() in ("pause", "hold"))
    if m := MORE.fullmatch(said):
        return ("more", seconds(m["n"]))
    if SEE.fullmatch(said):
        return ("see",)
    if not SET.search(said) or NOT_SET.search(said):
        return None
    if m := LONG.search(said):
        return ("ring", seconds(m[0]), label(said[:m.start()] + " " + said[m.end():]), kind == "alarm")
    if kind == "timer":
        return ("ask", "timer") if re.fullmatch(rf"(?i){_LEAD}(?:set|start|put|make|create|run|begin|i (?:want|need))(?: me)?(?: an?| the| another| new)* (?:timer|count ?down){_TAIL}", said) else None
    if m := AT.search(said):
        return ("at", int(m["h"]), int(m["m"] or 0), (m["ap"] or "").lower().replace(".", ""), said, label(said[:m.start()] + " " + said[m.end():]))
    return ("ask", "alarm") if re.fullmatch(rf"(?i){_LEAD}(?:set|put|make|create|add|i (?:want|need))(?: me)?(?: an?| the| another| new)* alarm{_TAIL}", said) else None


class Clock:
    def __init__(self, core) -> None:
        self.core, self.db, self.jobs, self.ringing, self.rang, self.asked = core, core.db, {}, None, (0.0, None), (0.0, "")

    def now(self) -> dt.datetime:
        return self.core.basics.now()

    def rows(self) -> list[dict]:
        return self.db.kv_get("timers", [])

    def _save(self, rows: list[dict]) -> None:
        self.db.kv_set("timers", rows[-30:])
        self.core.life._changed()

    @staticmethod
    def span(s: float) -> str:
        s = round(s)
        parts = [(s // 3600, "hour"), (s % 3600 // 60, "minute"), (s % 60, "second")]
        return " ".join(f"{n} {u}{'s' if n != 1 else ''}" for n, u in parts if n) or "0 seconds"

    def tell(self, at: float) -> str:
        when, today = dt.datetime.fromtimestamp(at, self.now().tzinfo), self.now().date()
        day = "" if when.date() == today else " tomorrow" if when.date() == today + dt.timedelta(days=1) else f" on {when:%A}"
        return f"{when:%I:%M %p}".lstrip("0") + day

    @staticmethod
    def often(days: list[int]) -> str:
        return "" if not days else "every day" if len(days) == 7 else "on weekdays" if days == [0, 1, 2, 3, 4] else "at the weekend" if days == [5, 6] else "every " + " and ".join(DAYS[d].capitalize() for d in days)

    # -- timers and alarms, to the second ----------------------------------------
    def ring(self, gap: float, what: str = "", alarm: bool = False, days: list[int] | None = None) -> str:
        if not 1 <= gap <= (8 if alarm else 1) * 86400:
            raise ValueError("a timer can be 1 second to 24 hours")
        one = {"id": new_id("clk"), "at": time.time() + gap, "what": what[:80], "alarm": alarm, "total": gap, "days": days or []}
        self._save([*self.rows(), one])
        self._wait(one)
        named = f" for {what}" if what else ""
        if alarm:
            return f"Alarm set{named}, {self.often(days)} from {self.tell(one['at'])}. The laptop has to stay on for it." if days else f"Alarm set for {self.tell(one['at'])}{named}. The laptop has to stay on for it."
        return f"Timer on: {self.span(gap)}{named}, until {self.tell(one['at'])}."

    def at(self, hour: int, minute: int, half: str = "", said: str = "", what: str = "") -> str:
        """The next such time. Without am or pm it is the nearer one."""
        if hour > 23 or minute > 59 or half[:2] in ("am", "pm") and not 1 <= hour <= 12:
            return "That's not a time I know. Say it like: set an alarm for 6:30 am."
        now, days = self.now(), repeats(said)
        morning, late = bool(re.search(r"(?i)\bmorning\b|\bsubah\b", half + " " + said)), bool(re.search(r"(?i)\b(?:afternoon|evening|tonight|night|shaam|raat)\b", half + " " + said))
        half = "am" if half.startswith("am") or morning else "pm" if half.startswith("pm") or late and hour < 12 else ""
        hours = [hour % 12 + (12 if half == "pm" else 0)] if half and hour <= 12 else [hour] if hour > 12 or hour == 0 else [hour] if days or re.search(r"(?i)\btomorrow\b|\bkal\b", said) else [hour % 12, hour % 12 + 12]
        one_day = next((i for i, d in enumerate(DAYS) if re.search(rf"(?i)\b{d}\b", said)), None) if not days else None

        def due(h: int) -> dt.datetime:
            d = now.replace(hour=h, minute=minute, second=0, microsecond=0)
            if re.search(r"(?i)\btomorrow\b|\bkal\b", said):
                return d + dt.timedelta(days=1)
            while d <= now or days and d.weekday() not in days or one_day is not None and d.weekday() != one_day:
                d += dt.timedelta(days=1)
            return d
        return self.ring((min(map(due, hours)) - now).total_seconds(), what, True, days)

    def _wait(self, one: dict) -> None:
        async def later():
            while (left := one["at"] - time.time()) > 0:
                await asyncio.sleep(min(left, 30))
            if not any(t["id"] == one["id"] for t in self.rows()):
                return
            late, clock = time.time() - one["at"], self.tell(one["at"]).split(" on ")[0].replace(" tomorrow", "")
            rest = [t for t in self.rows() if t["id"] != one["id"]]
            if days := one.get("days"):
                at = dt.datetime.fromtimestamp(one["at"], self.now().tzinfo) + dt.timedelta(days=1)
                while at.weekday() not in days or at.timestamp() <= time.time():
                    at += dt.timedelta(days=1)
                again = {**one, "at": at.timestamp()}
                self._save([*rest, again])
                self._wait(again)
            else:
                self.jobs.pop(one["id"], None)
                self._save(rest)
            text = (f"⏰ Alarm! It's {clock}{', ' + one['what'] if one['what'] else ''}." if one["alarm"] else f"⏰ Time's up{': ' + one['what'] if one['what'] else ''}!") + (" It's late, the laptop was asleep or off." if late > 90 else "")
            self.ringing, self.rang = one, (time.time(), one)
            self.core.life._changed()
            try:
                await self.core.notify(text, True, brief=text)
                for _ in range(40 if one["alarm"] and late < 90 else 3):
                    if self.ringing is not one:
                        break
                    await asyncio.to_thread(beep)
                    await asyncio.sleep(1)
            finally:
                if self.ringing is one:
                    self.ringing = None
                    self.core.life._changed()
        self.jobs[one["id"]] = self.core.spawn(later())

    def resume(self) -> None:
        for one in self.rows():
            if one.get("at"):
                self._wait(one)

    def hush(self) -> bool:
        """Stop the ringing, not the alarms still to come."""
        was, self.ringing = self.ringing, None
        if was:
            self.core.life._changed()
        return bool(was)

    def snooze(self, gap: float = 0) -> str:
        at, one = self.rang
        if not one or time.time() - at > 900:
            return ""
        self.hush()
        self.rang = (0.0, None)
        self.ring(gap or 540, one["what"], one["alarm"])
        return f"Okay, {self.span(gap or 540)} more."

    def left(self) -> str:
        rows = sorted(self.rows(), key=lambda t: t.get("at") or 1e12)
        out = []
        for t in rows:
            name = f"{'Alarm' if t['alarm'] else 'Timer'}{' for ' + t['what'] if t['what'] else ''}"
            out.append(f"{name}: paused, {self.span(t['held'])} left" if t.get("held") else f"{name}: {self.tell(t['at'])}" + (f", {self.often(t['days'])}" if t.get("days") else f", in {self.span(max(0, t['at'] - time.time()))}") if t["alarm"] else f"{name}: {self.span(max(0, t['at'] - time.time()))} left")
        return "\n".join(out) or "No timer or alarm is running."

    def drop(self, ids: set[str]) -> int:
        gone = [t for t in self.rows() if t["id"] in ids]
        self._save([t for t in self.rows() if t["id"] not in ids])
        for t in gone:
            if job := self.jobs.pop(t["id"], None):
                job.cancel()
        return len(gone)

    def cancel(self, kind: str = "", said: str = "") -> str:
        rows = [t for t in self.rows() if not kind or t["alarm"] == (kind == "alarm")]
        rang = self.hush()
        if not re.search(r"(?i)\ball\b", said):
            words = set(re.findall(r"[a-z]{3,}", said.lower())) - {"the", "for", "timer", "alarm", "cancel", "stop", "delete", "remove"}
            clock = next((m for m in AT.finditer(said)), None)
            fits = [t for t in rows if t["what"] and words & set(re.findall(r"[a-z]{3,}", t["what"].lower()))]
            if clock and kind == "alarm":
                same = lambda t: (d := dt.datetime.fromtimestamp(t["at"], self.now().tzinfo)).hour % 12 == int(clock["h"]) % 12 and d.minute == int(clock["m"] or 0) and (not (clock["ap"] or "")[:1] in ("a", "p") or (d.hour >= 12) == clock["ap"].lower().startswith("p"))
                fits = [t for t in rows if same(t)]
                if not fits:
                    return f"There's no alarm at that time.\n{self.left()}"
            rows = fits or (rows if not rang else [])
        n = self.drop({t["id"] for t in rows})
        if not n:
            return "Stopped." if rang else f"No {kind or 'timer or alarm'} is running."
        return f"{(kind or 'timer').capitalize()} cancelled." if n == 1 else f"{n} {kind or 'timer'}s cancelled."

    def hold(self, on: bool, which: str = "") -> str:
        rows = [t for t in self.rows() if not t["alarm"] and bool(t.get("held")) != on and (not which or t["id"] == which)]
        if not rows:
            return "No timer is running." if on else "No timer is paused."
        for t in rows:
            if on:
                t.update(held=max(1, t["at"] - time.time()), at=0)
                if job := self.jobs.pop(t["id"], None):
                    job.cancel()
            else:
                t.update(at=time.time() + t.pop("held"))
        changed = {t["id"]: t for t in rows}
        self._save([changed.get(t["id"], t) for t in self.rows()])
        for t in rows if not on else ():
            self._wait(t)
        return "Timer paused." if on else f"Going on: {self.span(rows[0]['at'] - time.time())} left."

    def more(self, gap: float, which: str = "") -> str:
        t = next((t for t in reversed(self.rows()) if not t["alarm"] and (not which or t["id"] == which)), None)
        if not t:
            return "No timer is running."
        t["total"] = t.get("total", 0) + gap
        t["held" if t.get("held") else "at"] += gap
        self._save([t if x["id"] == t["id"] else x for x in self.rows()])
        if job := self.jobs.pop(t["id"], None):
            job.cancel()
        if t.get("at"):
            self._wait(t)
        return f"Added {self.span(gap)}: {self.span(t.get('held') or t['at'] - time.time())} left."

    # -- stopwatch ------------------------------------------------------------------
    def _watch(self) -> dict:
        kept = self.db.kv_get("stopwatch", 0)
        return kept if isinstance(kept, dict) else {"began": kept or 0, "kept": 0, "laps": []}

    def watch(self, do: str) -> str:
        w = self._watch()
        total = w["kept"] + (time.time() - w["began"] if w["began"] else 0)
        if do == "start":
            w = {"began": time.time(), "kept": 0, "laps": []}
        elif do == "resume" and not w["began"]:
            w = {**w, "began": time.time()}
        elif do == "stop" and w["began"]:
            w = {**w, "began": 0, "kept": total}
        elif do == "reset":
            w = {"began": 0, "kept": 0, "laps": []}
        elif do == "lap" and w["began"]:
            w = {**w, "laps": [*w["laps"], total][-50:]}
        elif not total:
            return "The stopwatch isn't running."
        else:
            return f"{self.span(total)}." if w["began"] else f"Stopped at {self.span(total)}."
        self.db.kv_set("stopwatch", w)
        self.core.life._changed()
        return {"start": "Stopwatch is running.", "resume": "Going on.", "stop": f"{self.span(total)}.", "reset": "Stopwatch is back at zero.", "lap": f"Lap {len(w['laps'])}: {self.span(total - (w['laps'][-2] if len(w['laps']) > 1 else 0))}."}[do]

    # -- words and the page ---------------------------------------------------------
    def answer(self, text: str, channel: str = "telegram") -> str:
        said = numbers(text)
        if m := SNOOZE.fullmatch(said):
            if told := self.snooze(seconds(m["a"] or (m["b"] or "").replace(" more", ""))):
                return told
        if self.ringing and QUIET.fullmatch(text) and self.hush():
            return "Okay, it's quiet."
        (when, kind), self.asked = self.asked, (0.0, "")
        if time.time() - when < 120:
            if (m := LONG.search(said)) and re.fullmatch(rf"(?i){_LEAD}(?:for |in |make it )?{re.escape(m[0])}{_TAIL}", said):
                return self._ring(seconds(m[0]), "", kind == "alarm")
            if kind == "alarm" and (m := AT.search(said)) and re.fullmatch(rf"(?i){_LEAD}(?:for |at |make it )?{re.escape(m[0].strip())}(?: tomorrow| every ?day)?{_TAIL}", said):
                return self.at(int(m["h"]), int(m["m"] or 0), (m["ap"] or "").lower().replace(".", ""), said)
            if kind == "timer" and (m := re.fullmatch(r"\W*(\d{1,3})\W*", said)):
                return self._ring(int(m[1]) * 60)
        hit = parse(text)
        if not hit:
            return ""
        do, *a = hit
        if do == "time":
            return f"It's {self.now():%I:%M %p}.".replace(" 0", " ")
        if do == "left":
            return self.left() if self.rows() else ""  # it can be about anything else
        if do == "see":
            if channel != "telegram":
                self.core.reveal("Clock", channel)
            return self.left()
        if do == "ask":
            self.asked = (time.time(), a[0])
            return "For how long?" if a[0] == "timer" else "For what time?"
        return {"watch": self.watch, "cancel": self.cancel, "hold": self.hold, "more": self.more, "ring": self._ring, "at": self.at}[do](*a)

    def _ring(self, gap: float, what: str = "", alarm: bool = False) -> str:
        return self.ring(gap, what, alarm) if 1 <= gap <= 86400 else "A timer can be one second to 24 hours. For later than that, say remind me."

    def page(self) -> dict:
        zones = {}
        for name, zone in CITIES.items():
            zones.setdefault(zone, name.title() if len(name) > 3 else name.upper())
        zones["America/New_York"] = "New York"
        chosen = self.db.kv_get("world_clock", ["Europe/London", "America/New_York", "Asia/Dubai", "Asia/Tokyo"])
        return {"now": time.time(), "zone": str(self.now().tzinfo), "timers": sorted(self.rows(), key=lambda t: t.get("at") or 1e12), "ringing": self.ringing, "watch": self._watch(),
                "world": [{"zone": z, "name": zones[z]} for z in chosen if z in zones], "cities": sorted(({"zone": z, "name": n} for z, n in zones.items() if z not in chosen), key=lambda c: c["name"])}

    def do(self, a: dict) -> str:
        """The buttons of the page."""
        do, which = str(a.get("do")), str(a.get("id") or "")
        if do == "timer":
            return self._ring(float(a["seconds"]), str(a.get("what") or "").strip())
        if do == "alarm":
            hour, minute = map(int, str(a["at"]).split(":")[:2])
            days, now = [d for d in range(7) if d in (a.get("days") or [])], self.now()
            at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            while at <= now or days and at.weekday() not in days:
                at += dt.timedelta(days=1)
            return self.ring((at - now).total_seconds(), str(a.get("what") or "").strip(), True, days)
        if do == "cancel":
            return "Gone." if self.drop({which}) else "That one is already over."
        if do in ("pause", "resume"):
            return self.hold(do == "pause", which)
        if do == "more":
            return self.more(60, which)
        if do == "hush":
            return "Quiet." if self.hush() else ""
        if do == "snooze":
            return self.snooze()
        if do == "watch":
            self.watch(str(a["what"]))
            return ""
        if do in ("city", "no_city"):
            if which not in CITIES.values():
                raise ValueError("I don't know that city")
            have = [z for z in self.db.kv_get("world_clock", ["Europe/London", "America/New_York", "Asia/Dubai", "Asia/Tokyo"]) if z != which]
            self.db.kv_set("world_clock", [*have, which][-8:] if do == "city" else have)
            self.core.life._changed()
            return ""
        raise ValueError("unknown button")


def beep() -> None:
    import winsound
    for tone in (880, 1175):
        winsound.Beep(tone, 220)


def build(core) -> list[Tool]:
    core.clock, S = Clock(core), {"type": "string"}

    def clock(a, ctx):
        c, do = core.clock, a["do"]
        if do == "timer":
            return c.ring(float(a.get("minutes") or 0) * 60, a.get("what", ""))
        if do == "alarm":
            hour, minute = map(int, a.get("time", "").split(":")[:2])
            return c.at(hour, minute, "am" if hour < 12 and hour else "", a.get("repeat", ""), a.get("what", ""))
        if do == "show":
            return c.left() + "\nStopwatch: " + c.watch("show")
        if do in ("cancel_timers", "cancel_alarms"):
            return c.cancel(do[7:-1], a.get("what", "") or "all")
        return c.watch(do.removeprefix("stopwatch_"))
    return [Tool("clock", "Your own clock on this laptop: set, show or cancel timers and alarms that really ring, and a stopwatch. A timer needs minutes, an alarm a time. Use this, not remind_me, when they say timer, alarm or wake me", clock,
                 {"do": {**S, "enum": ["timer", "alarm", "show", "cancel_timers", "cancel_alarms", "stopwatch_start", "stopwatch_stop", "stopwatch_reset"]}, "minutes": {"type": "number"}, "time": {**S, "description": "HH:MM, 24 hours"},
                  "repeat": {**S, "description": "tomorrow, every day, weekdays, every monday; empty for the next such time"}, "what": {**S, "description": "what it is for"}}, ("do",), Risk.LOW, taint_safe=True)]
