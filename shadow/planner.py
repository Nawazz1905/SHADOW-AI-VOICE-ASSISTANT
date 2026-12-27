"""The owner's digital planner: what is planned for each day, once or every week, with ticks, clashes and reminders."""
from __future__ import annotations

import datetime as dt
import re
import time
from zoneinfo import ZoneInfo

from .actions import Risk, Tool, Untrusted
from .db import new_id
from .life import _DATE, MONTHS

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
S, I = {"type": "string"}, {"type": "integer"}
_CALL, _END = r"\W*(?:(?:hey |ok(?:ay)? )?shadow\W+)?(?:please |can you |could you )?", r"(?: please| pls| yaar)?\W*"
_DAY = r"(?P<day>today|tonight|tomorrow|this week|the week|week|aaj|kal|monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
_PLAN = r"(?:plan(?:s|ner)?|schedule|timetable|agenda)"
SHOW = re.compile(rf"(?i){_CALL}(?:(?:what(?:'?s| is| are)|show(?: me)?|tell me|read(?: me)?|check)\s+(?:on |in )?(?:my |the )?(?:{_DAY}(?:'s)?\s+)?{_PLAN}(?:\s+(?:for |on )?{_DAY.replace('?P<day>', '?P<day2>')})?|(?:aaj|kal) ka (?:kya )?{_PLAN}(?: kya hai)?|what do i have (?:planned )?(?:for |on )?{_DAY.replace('?P<day>', '?P<day3>')}){_END}")
WORKOUT = re.compile(rf"(?i)\W*(?:so |and )?{_CALL}(?:what(?:'?s| is)?|which|tell me)\s+(?:my |the )?(?:workout|split)(?: is)?(?: (?:do i have|for|on|is it))?\s*(?:mine )?(?:for |on )?{_DAY}{_END}")


_NUMBER = {"one": 1, "a": 1, "an": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_VERB = r"study|revise|practi[cs]e|learn|read|prepare|do|solve"
UNTIL = re.compile(rf"(?i)\b(?:till|until|to|up ?to|through) (?:the )?{_DATE}")
EVERY = re.compile(r"(?i)\b(?:every ?day|daily|each day|roz)\b")
LONG = re.compile(r"(?i)\b(?:(?P<half>one and (?:a )?half|an hour and a half|1 ?1/2)(?: hours?)?|(?P<n2>two|three|four) and (?:a )?half hours?|(?P<thirty>half an hour|half hour)|(?P<n>\d+(?:\.\d+)?|an?|one|two|three|four|five|six) ?-?(?P<u>hours?|hrs?|h|minutes?|mins?))\b")


class Planner:
    def __init__(self, core) -> None:
        self.core, self.db, self.version = core, core.db, 0

    def now(self) -> dt.datetime:
        return dt.datetime.now(ZoneInfo(self.core.settings.get("timezone")))

    def date(self, word: str = "") -> dt.date:
        """today, tomorrow, a weekday (the next one, today included) or an ISO date."""
        word, today = (word or "today").strip().lower(), self.now().date()
        if word in ("today", "tonight", "aaj"):
            return today
        if word in ("tomorrow", "kal"):
            return today + dt.timedelta(days=1)
        if word[:3] in DAYS and re.fullmatch(r"[a-z]+", word):
            return today + dt.timedelta(days=(DAYS.index(word[:3]) - today.weekday()) % 7)
        try:
            return dt.date.fromisoformat(word[:10])
        except ValueError:
            raise ValueError("the day must be today, tomorrow, a weekday or a date like 2026-12-31") from None

    @staticmethod
    def clock(text: str) -> str:
        if not (text or "").strip():
            return ""
        m = re.fullmatch(r"(?i)\s*(\d{1,2})(?:[:.](\d\d))?\s*(am|pm)?\s*", text)
        hour, minute = (int(m[1]), int(m[2] or 0)) if m else (99, 0)
        if m and m[3] and 1 <= hour <= 12:
            hour = hour % 12 + (12 if m[3].lower() == "pm" else 0)
        if hour > 23 or minute > 59:
            raise ValueError("the time must look like 18:30")
        return f"{hour:02}:{minute:02}"

    @staticmethod
    def repeats(value) -> str:
        """Weekday numbers, such as "024"; empty for once."""
        if isinstance(value, str):
            value = re.split(r"[,\s]+", value)
        words = [str(v).lower().strip() for v in value or [] if str(v).strip()]
        if any(w in ("daily", "everyday", "every", "day") for w in words):
            return "0123456"
        if any(w.startswith("weekday") for w in words):
            return "01234"
        if bad := [w for w in words if w[:3] not in DAYS]:
            raise ValueError(f"I don't know the day {bad[0]}")
        return "".join(sorted({str(DAYS.index(w[:3])) for w in words}))

    def _changed(self) -> None:
        self.version += 1
        self.core.emit("plan", self.version)

    # -- reading -----------------------------------------------------------
    def items(self, day: dt.date) -> list[dict]:
        iso, out = day.isoformat(), []
        marks = {m["plan_id"]: m for m in self.db.all("SELECT * FROM plan_marks WHERE day=?", iso)}
        for r in self.db.all("SELECT * FROM plan WHERE day=? OR (days!='' AND day<=?)", iso, iso):
            mark = marks.get(r["id"]) or {}
            if r["days"] and str(day.weekday()) not in r["days"] or mark.get("skipped"):
                continue
            out.append({"id": r["id"], "title": r["title"], "start": r["start"], "minutes": r["minutes"], "remind": r["remind"], "days": r["days"], "done": bool(mark.get("done")), "told": bool(mark.get("told")), "tainted": r["tainted"], "kind": "plan"})
        zone = ZoneInfo(self.core.settings.get("timezone"))
        begin = dt.datetime.combine(day, dt.time(), zone).timestamp()
        end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), zone).timestamp()
        for r in self.db.all("SELECT id,title,deadline,status,tainted FROM tasks WHERE agent='owner' AND status!='cancelled' AND deadline>=? AND deadline<? AND NOT (title LIKE 'Timer:%' AND deadline<?)", begin, end, time.time()):
            at = dt.datetime.fromtimestamp(r["deadline"], zone)
            out.append({"id": r["id"], "title": r["title"], "start": f"{at:%H:%M}", "minutes": 0, "remind": -1, "days": "", "done": r["status"] == "done", "told": True, "tainted": r["tainted"], "kind": "reminder"})
        return sorted(out, key=lambda r: (r["start"] or "99", r["title"].lower()))

    @staticmethod
    def _minutes(start: str) -> int:
        return int(start[:2]) * 60 + int(start[3:])

    def clashes(self, day: dt.date, start: str, minutes: int, but: str = "") -> list[str]:
        if not start:
            return []
        a = self._minutes(start)
        return [r["title"] for r in self.items(day) if r["start"] and r["id"] != but and r["kind"] == "plan" and not r["done"]
                and a < self._minutes(r["start"]) + max(1, r["minutes"]) and self._minutes(r["start"]) < a + max(1, minutes)]

    def line(self, r: dict) -> str:
        at = f"{dt.time.fromisoformat(r['start']):%I:%M %p}".lstrip("0") + ": " if r["start"] else ""
        long = f" ({r['minutes'] // 60} h {r['minutes'] % 60} min)".replace(" 0 min", "").replace("(0 h ", "(") if r["minutes"] else ""
        return f"{'✅' if r['done'] else '-'} {at}{r['title']}{long}"

    def text(self, day: dt.date, empty: bool = True) -> str:
        rows, away = self.items(day), (day - self.now().date()).days
        name = {0: "Today", 1: "Tomorrow"}.get(away, f"{day:%A, %d %B}")
        if not rows:
            return f"{name}: nothing planned." if empty else ""
        return f"{name}, {sum(r['done'] for r in rows)} of {len(rows)} done:\n" + "\n".join(self.line(r) for r in rows)

    def week(self, day: dt.date) -> str:
        return "\n\n".join(t for i in range(7) if (t := self.text(day + dt.timedelta(days=i), False))) or "Nothing is planned for the next seven days."

    # -- changing ----------------------------------------------------------
    def add(self, title: str, day: str = "", start: str = "", minutes: int = 0, every=None, remind: int = 10, tainted: bool = False) -> str:
        title = " ".join(str(title).split())[:140]
        if not title:
            raise ValueError("it needs a name")
        days, start, minutes = self.repeats(every), self.clock(start), max(0, min(1440, int(minutes or 0)))
        first = self.date(day)
        if days:
            while str(first.weekday()) not in days:
                first += dt.timedelta(days=1)
        for r in self.items(first):
            if r["kind"] == "plan" and r["title"].lower() == title.lower() and r["start"] == start:
                return f"Already in the planner: {self.line(r)[2:]}"
        clash = self.clashes(first, start, minutes)
        pid = new_id("pln")
        self.db.run("INSERT INTO plan(id,title,day,start,minutes,days,remind,tainted,created) VALUES(?,?,?,?,?,?,?,?,?)", pid, title, first.isoformat(), start, minutes, days,
                    max(-1, min(1440, int(remind))), int(tainted), time.time())
        self._changed()
        often = "every day" if days == "0123456" else "every " + ", ".join(DAYS[int(d)].capitalize() for d in days) if days else f"{first:%a %d %b}"
        return f"Planned {title}, {often}{' at ' + start if start else ''}." + (f" It overlaps with {', '.join(clash)}." if clash else "")

    def course(self, text: str) -> str:
        """"From today till January 8th, every day, one and a half hours, automata I have to study": one entry for each of these days."""
        if len(text) > 260 or re.search(r"(?i)\?|\b(?:remind|did|don'?t|not|if)\b", text) or not EVERY.search(text) or not (end := UNTIL.search(text)):
            return ""
        rest = re.sub(r"\s+", " ", LONG.sub(",", EVERY.sub(",", UNTIL.sub(",", text))))
        what = re.search(rf"(?i)(?P<s>[\w+#-][\w+# -]{{1,40}}?) (?:i (?:have|need|want|got) to|i(?:'ll| will)) (?P<v>{_VERB})\b", rest) or re.search(rf"(?i)\b(?P<v>{_VERB})\b (?:for )?(?P<s>[\w+#-][\w+# -]{{1,40}}?)(?= (?:for|from|at|on)\b|\W*[.,]|\W*$)", re.sub(r"(?i)\bdo like\b", ",", rest))
        subject = re.sub(r"(?i)^(?:(?:for|like|and|so|the|my|from|today|onwards?|tomorrow|now|okay)\b ?)+", "", what["s"]).strip() if what else ""
        if len(subject) < 2:
            return ""
        minutes = 0
        if m := LONG.search(text):
            minutes = 90 if m["half"] else 30 if m["thirty"] else _NUMBER[m["n2"].lower()] * 60 + 30 if m["n2"] else round((_NUMBER.get(m["n"].lower()) or float(m["n"] if m["n"][0].isdigit() else 1)) * (60 if m["u"][0].lower() == "h" else 1))
        first = self.date("tomorrow" if re.search(r"(?i)\b(?:from|starting) tomorrow\b", text) else "today")
        try:
            last = dt.date(int(end["y"] or first.year), MONTHS.index((end["m"] or end["m2"])[:3].lower()) + 1, int(end["d"] or end["d2"]))
            last = last if end["y"] or last >= first else last.replace(year=first.year + 1)
        except ValueError:
            return ""
        at = re.search(r"(?i)\bat (\d{1,2}(?::\d\d)? ?(?:am|pm))\b", text)
        title = f"{what['v'].capitalize()} {subject}" if what["v"].lower() != "do" else subject.capitalize()
        return self.each_day(title, first, last, at[1] if at else "", minutes)

    def each_day(self, title: str, first: dt.date, last: dt.date, start: str = "", minutes: int = 0, every=None, remind: int = 10, tainted: bool = False) -> str:
        days = self.repeats(every) or "0123456"
        if not first <= last <= first + dt.timedelta(days=120):
            raise ValueError("the last day must come after the first, at most four months later")
        dates = [d for i in range((last - first).days + 1) if str((d := first + dt.timedelta(days=i)).weekday()) in days]
        fresh = sum(self.add(title, d.isoformat(), start, minutes, None, remind, tainted).startswith("Planned") for d in dates)
        long = f", {minutes // 60} h {minutes % 60} min each".replace(" 0 min", "").replace(" 0 h", "") if minutes else ""
        if not fresh:
            return f"{title} is already in your planner until {last.day} {last:%B}."
        return f"Planned: {title}{long}, on {fresh} day{'s' * (fresh != 1)} from {first.day} {first:%B} to {last.day} {last:%B}{', at ' + self.clock(start) if start else ''}."

    def find(self, which: str, day: dt.date) -> dict:
        rows, said = self.items(day), " ".join(which.lower().split())
        hits = [r for r in rows if r["id"] == which] or [r for r in rows if r["title"].lower() == said] or [r for r in rows if said and (said in r["title"].lower() or r["title"].lower() in said)]
        if not hits:
            raise LookupError(f"nothing called {which!r} is planned for {day:%A}; planned are: {', '.join(r['title'] for r in rows) or 'nothing'}")
        if len(hits) > 1:
            raise LookupError("several fit, ask which one: " + "; ".join(self.line(r)[2:] for r in hits))
        return hits[0]

    def _mark(self, pid: str, day: dt.date, field: str, value: int = 1) -> None:
        self.db.run("INSERT OR IGNORE INTO plan_marks(plan_id,day) VALUES(?,?)", pid, day.isoformat())
        self.db.run(f"UPDATE plan_marks SET {field}=? WHERE plan_id=? AND day=?", value, pid, day.isoformat())

    def tick(self, which: str, day: dt.date, done: bool = True) -> str:
        r = self.find(which, day)
        if r["kind"] == "reminder":
            self.core.tasks.update(r["id"], status="done" if done else "paused", progress=100 if done else 0)
        else:
            self._mark(r["id"], day, "done", int(done))
        self._changed()
        rows = self.items(day)
        return f"{r['title']} is {'done' if done else 'open again'}. {sum(x['done'] for x in rows)} of {len(rows)} done."

    def remove(self, which: str, day: dt.date, all_days: bool = False) -> str:
        r = self.find(which, day)
        if r["kind"] == "reminder":
            self.core.tasks.update(r["id"], status="cancelled")
        elif r["days"] and not all_days:
            self._mark(r["id"], day, "skipped")
        else:
            self.db.run("DELETE FROM plan_marks WHERE plan_id=?", r["id"])
            self.db.run("DELETE FROM plan WHERE id=?", r["id"])
        self._changed()
        return f"{r['title']} is off your plan" + (f" for {day:%A} only; it stays on the other days." if r["days"] and not all_days else ".")

    def move(self, which: str, day: dt.date, to: str = "", start: str = "", minutes: int | None = None) -> str:
        r = self.find(which, day)
        if r["kind"] == "reminder":
            raise ValueError("that one is a reminder; change it with manage_task")
        new, at, long = self.date(to) if to else day, self.clock(start) or r["start"], r["minutes"] if minutes is None else max(0, min(1440, int(minutes)))
        clash = self.clashes(new, at, long, r["id"])
        if r["days"]:  # only this one time; the weekly one stays as it is
            self._mark(r["id"], day, "skipped")
            self.db.run("INSERT INTO plan(id,title,day,start,minutes,days,remind,tainted,created) VALUES(?,?,?,?,?,'',?,?,?)", new_id("pln"), r["title"], new.isoformat(), at, long, r["remind"], r["tainted"], time.time())
        else:
            self.db.run("DELETE FROM plan_marks WHERE plan_id=?", r["id"])
            self.db.run("UPDATE plan SET day=?, start=?, minutes=? WHERE id=?", new.isoformat(), at, long, r["id"])
        self._changed()
        return f"Moved {r['title']} to {new:%A}{' at ' + at if at else ''}." + (f" It overlaps with {', '.join(clash)}." if clash else "")

    def carry(self, day: dt.date) -> str:
        """Everything of that day which is still open goes to the day after."""
        left = [r for r in self.items(day) if not r["done"] and r["kind"] == "plan" and not r["days"]]
        for r in left:
            self.move(r["id"], day, (day + dt.timedelta(days=1)).isoformat())
        return f"Moved {len(left)} to the next day: {', '.join(r['title'] for r in left)}." if left else "Nothing open to move."

    # -- reminding ---------------------------------------------------------
    def due(self) -> list[tuple[str, bool]]:
        now, out = self.now(), []
        for day in (now.date(), now.date() + dt.timedelta(days=1)):  # something shortly after midnight is announced before it
            for r in self.items(day):
                if not r["start"] or r["remind"] < 0 or r["done"] or r["told"]:
                    continue
                start = dt.datetime.combine(day, dt.time.fromisoformat(r["start"]), now.tzinfo)
                left = (start - now).total_seconds() / 60
                if -15 < left <= r["remind"]:
                    self._mark(r["id"], day, "told")
                    out.append((f"{r['title']} {'in ' + str(round(left)) + ' minutes' if left >= 2 else 'now'}, at {start:%I:%M %p}.".replace(" 0", " "), bool(r["tainted"])))
        return out


def direct(core, text: str) -> str:
    """The plain questions, without any AI."""
    p = core.planner
    if planned := p.course(text):
        return planned
    if len(text) > 120:
        return ""
    if m := WORKOUT.fullmatch(text):
        if "week" in m["day"].lower():
            return p.week(p.date())
        day = p.date(m["day"])
        found = [r["title"] for r in p.items(day) if re.search(r"(?i)workout|gym|\b(push|pull|legs?|arms|upper|lower|chest|back|shoulders?|cardio)\b", r["title"])]
        return f"{day:%A}: {', '.join(found)}." if found else ""
    if m := SHOW.fullmatch(text):
        word = (m["day"] or m["day2"] or m["day3"] or ("kal" if re.search(r"(?i)\bkal\b", text) else "today")).lower()
        return p.week(p.date()) if "week" in word else p.text(p.date(word))
    return ""


def build(core) -> list[Tool]:
    p = core.planner = Planner(core)

    def add(a, ctx):
        if not a["items"] or len(a["items"]) > 40:
            raise ValueError("give between 1 and 40 items")
        return "\n".join(p.each_day(" ".join(str(i.get("title", "")).split())[:140], p.date(i.get("day", "")), p.date(i["until"]), i.get("start", ""), int(i.get("minutes") or 0), i.get("every"), i["remind"] if isinstance(i.get("remind"), int) else 10, ctx.tainted) if i.get("until") else
                         p.add(i.get("title", ""), i.get("day", ""), i.get("start", ""), i.get("minutes") or 0, i.get("every"), i["remind"] if isinstance(i.get("remind"), int) else 10, ctx.tainted) for i in a["items"])

    def show(a, ctx):
        day, days = p.date(a.get("day", "")), max(1, min(31, int(a.get("days") or 1)))
        rows = [r for i in range(days) for r in p.items(day + dt.timedelta(days=i))]
        text = "\n\n".join(p.text(day + dt.timedelta(days=i), days == 1) for i in range(days)).strip() or "Nothing planned."
        return Untrusted(text) if any(r["tainted"] for r in rows) else text

    def change(a, ctx):
        day, do = p.date(a.get("day", "")), a["do"]
        if do == "carry_over":
            return p.carry(day)
        if do in ("done", "not_done"):
            return p.tick(a.get("which", ""), day, do == "done")
        if do == "move":
            return p.move(a.get("which", ""), day, a.get("to_day", ""), a.get("start", ""), a.get("minutes"))
        return p.remove(a.get("which", ""), day, do == "delete_all_days")

    item = {"type": "object", "properties": {"title": S, "day": {**S, "description": "today, tomorrow, a weekday or YYYY-MM-DD"}, "start": {**S, "description": "HH:MM, 24 hours; leave out for any time"}, "minutes": I,
            "every": {"type": "array", "items": S, "description": "for repeating: weekdays such as mon, or daily"}, "until": {**S, "description": "last day YYYY-MM-DD, when it repeats only until then"}, "remind": {**I, "description": "minutes before; -1 for none"}}, "required": ["title"]}
    return [
        Tool("plan_add", "Put things into the owner's planner, one call for all of them. Use it to plan a day or week, for study blocks, workouts, classes and routines", add, {"items": {"type": "array", "items": item}}, ("items",), Risk.LOW, taint_safe=True),
        Tool("plan_show", "What is in the owner's planner for a day, or for several days", show, {"day": S, "days": I}, private=True),
        Tool("plan_change", "Tick off, move or remove something in the planner. delete takes a repeating thing off that one day only; carry_over moves all that is open to the next day", change,
             {"do": {**S, "enum": ["done", "not_done", "move", "delete", "delete_all_days", "carry_over"]}, "which": {**S, "description": "its name"}, "day": S, "to_day": S, "start": S, "minutes": I}, ("do",), Risk.LOW, taint_safe=True),
    ]
