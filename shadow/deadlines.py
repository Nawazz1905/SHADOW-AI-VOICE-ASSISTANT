"""Assignments and their due dates: read from Google Classroom or told by the owner. On the last day she nags every hour until it is
handed in. Classroom access is read-only; she can never hand in or change anything there."""
from __future__ import annotations

import datetime as dt
import logging
import random
import re
import time
from urllib.parse import quote
from zoneinfo import ZoneInfo

import aiohttp

from .actions import Risk, Tool
from .db import new_id

log = logging.getLogger("shadow.deadlines")
API = "https://classroom.googleapis.com/v1"
HANDED_IN = ("TURNED_IN", "RETURNED")
_CALL = r"\W*(?:(?:hey |ok(?:ay)? )?shadow\W+)?(?:(?:please|pls|can you|could you)\s+)*"
_WORK = r"(?:assignments?|homeworks?|submissions?|deadlines?|class ?room(?: work)?)"
SHOW = re.compile(rf"(?i){_CALL}(?:(?:what|which|show|list|check|tell|any|are|is|do|have|i|me|my|the|all|there|got|open|pending|upcoming|google|for)(?:'?s)?\s+)*{_WORK}(?:\s+(?:are|is|do|i|have|there|due|dues|pending|left|open|and|all|today|tomorrow|this|next|week|to|submit|now|please|pls))*\W*|{_CALL}what(?:'?s| is) due(?: today| tomorrow| this week| next)?\W*")
SYNC = re.compile(rf"(?i){_CALL}(?:sync|refresh|update|recheck) (?:my |the )?(?:google )?{_WORK}\W*")
DONE = re.compile(r"(?i)\W*(?:(?:okay|ok|yes|yeah|shadow|bro|done)\W+)*(?:i(?:'?ve| have| just|'?m)? ?(?:just |already |finally )*)?(?:submitted|turned in|handed in|done submitting)(?: (?:it|that|them|everything|all))?(?:\s+(?:my |the )?(?P<x>[^?]{2,60}?))?(?: (?:already|now|bro|yaar|finally))*\W*")
QUIET = re.compile(rf"(?i){_CALL}(?:stop|quit|no more) (?:nagging|reminding|texting|spamming|bugging)(?: me)?(?: (?:about|for|on) (?:my |the )?(?P<x>.{{2,60}}?))?\W*")
ADD = re.compile(rf"(?is){_CALL}(?:(?:add |new |save )?(?:an? |the |my )?(?:assignment|deadline|homework)\s*[:,-]\s*(?P<a>.{{2,120}}?)|(?:my |the |an? )?(?P<b>.{{2,80}}? (?:assignment|homework|report|project|essay|lab|record)))\s*(?:,|is|are|-)?\s*(?:due|deadline|to submit|submit)\s*(?:is |by |on |at |:)*\s*(?P<when>.{{3,50}}?)\W*")
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
NAG = ("{t} is still sitting there. {left} left. Even my loading screen works harder than you 💀", "Bold of you to scroll while {t} is due in {left}.", "{left} for {t}. The guy who always copies from you has probably submitted already 🙂",
       "Hey genius, {t}. {left}. Or is the plan to submit vibes?", "I could have written {t} forty times by now. You: zero. {left} left.", "{t} is still not submitted. Is this a strategy or are we just losing? {left}.",
       "{left} until {t} is due and you're reading this instead. Incredible.", "Respectfully, {t} is winning and it isn't even alive. {left} left.", "Your future self just called about {t}. They're not happy. {left}.",
       "Remember when you said 'I'll do it later'? It's later. {t}, {left}.", "A snail could have crossed your room by now. {t}: {left} left 🐌", "Main character energy, side quest results. Submit {t}. {left}.")
LATE = ("{t} is {left} late now. Submit it anyway, late beats never. Barely.", "Officially overdue: {t}, {left}. I'm not mad, just telling everyone. Submit it.", "{t}. {left} late. At this point I'm only here for the drama. Hand it in 🙄")
LOVE = ("Submitted {t}! Okay, that was kind of hot 😏", "{t} is in. Look at you being responsible. Proud of you 💜", "And {t} is done. I take back the snail thing. Smart looks good on you 😌", "{t} submitted! Brains and that face? Unfair 💜",
        "You did it, {t} is in. Go rest, champion, you earned it ✨", "{t}: handed in. I only bully people I like, you know that 😏")
AUTH = "I can't read your Google Classroom any more, Google wants a fresh sign-in. Open Integrations on the laptop and press Authorise again next to Google Classroom."


def span(seconds: float) -> str:
    minutes = max(1, round(abs(seconds) / 60))
    if minutes >= 2880:
        return f"{minutes // 1440} days"
    return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 and minutes % 60 else f"{minutes // 60} hour{'s' if minutes >= 120 else ''}" if minutes >= 60 else f"{minutes} minute{'s' if minutes > 1 else ''}"


class Deadlines:
    def __init__(self, core) -> None:
        self.core, self.db, self.job = core, core.db, None

    def now(self) -> dt.datetime:
        return self.core.planner.now()

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.core.settings.get("timezone"))

    @property
    def linked(self) -> bool:
        return self.core.google.status("classroom") == "connected"

    # -- the list: value 1 means that she keeps quiet about it --------------------------
    def rows(self, all_: bool = False) -> list[dict]:
        rows = self.db.all("SELECT id,title,note,at,value,done,tainted FROM board WHERE kind='due'" + ("" if all_ else " AND done=0") + " ORDER BY at")
        return [{**r, "due": dt.datetime.fromisoformat(r["at"])} for r in rows]

    def day(self, day: dt.date) -> list[dict]:
        return [{"id": r["id"], "title": r["title"], "start": f"{r['due']:%H:%M}", "minutes": 0, "kind": "due", "done": bool(r["done"]), "weekly": False} for r in self.rows(True) if r["due"].date() == day]

    def when(self, text: str) -> dt.datetime:
        """'28 dec 11:59 pm', 'tomorrow at 5pm', 'friday' or an ISO date. Without a time it is the end of that day."""
        text, now = " ".join(text.lower().replace(",", " ").split()), self.now()
        try:
            day = dt.datetime.fromisoformat(text.upper().replace(" ", "T", 1))
            day = day if day.tzinfo else day.replace(tzinfo=self.zone)
            return day.replace(hour=23, minute=59) if re.fullmatch(r"\d{4}-\d\d-\d\d", text) else day
        except ValueError:
            pass
        clock = re.search(r"\b(\d{1,2}(?:[:.]\d\d)?\s*(?:am|pm)|\d{1,2}[:.]\d\d|midnight|noon)\b", text)
        rest = (text[:clock.start()] + " " + text[clock.end():] if clock else text)
        rest = " ".join(w for w in rest.split() if w not in ("at", "by", "on", "before", "the", "of", "this", "next", "is"))
        if m := re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)? ([a-z]{3})[a-z]*(?: (\d{4}))?|([a-z]{3})[a-z]* (\d{1,2})(?:st|nd|rd|th)?(?: (\d{4}))?", rest):
            name = m[2] or m[4]
            if name not in MONTHS:
                raise ValueError("I don't know that month")
            year = int(m[3] or m[6] or now.year)
            day = dt.date(year, MONTHS.index(name) + 1, int(m[1] or m[5]))
            if day < now.date() and not (m[3] or m[6]):
                day = day.replace(year=year + 1)
        elif m := re.fullmatch(r"(\d{1,2})[/.](\d{1,2})(?:[/.](\d{4}))?", rest):
            day = dt.date(int(m[3] or now.year), int(m[2]), int(m[1]))
        else:
            day = self.core.planner.date(rest)
        word = clock[1] if clock else ""
        hour = "23:59" if word in ("", "midnight") else "12:00" if word == "noon" else self.core.planner.clock(word)
        return dt.datetime.combine(day, dt.time.fromisoformat(hour), self.zone)

    def add(self, title: str, when: str, course: str = "", tainted: bool = False) -> str:
        title, due = " ".join(title.split()).strip(" .,:")[:120], self.when(when)
        if not title:
            raise ValueError("what is it called?")
        if due < self.now():
            raise ValueError("that date is already over; which day is it due?")
        if old := next((r for r in self.rows() if r["title"].lower() == title.lower()), None):
            self.db.run("UPDATE board SET at=? WHERE id=?", due.isoformat(), old["id"])
        else:
            self.db.run("INSERT INTO board(id,kind,title,note,at,created,tainted) VALUES(?,'due',?,?,?,?,?)", new_id("brd"), title, " ".join(course.split())[:60], due.isoformat(), time.time(), int(tainted))
        self.core.board._changed()
        return f"{'Moved' if old else 'Saved'}: {title}, due {self.said(due)}. On the last day I'll bug you every hour until it's submitted 😈"

    def said(self, due: dt.datetime) -> str:
        days = (due.date() - self.now().date()).days
        word = {0: "today", 1: "tomorrow"}.get(days, f"{due:%A %d %B}")
        return f"{word} at {due:%I:%M %p}".replace(" 0", " ")

    def find(self, which: str) -> list[dict]:
        words = [w for w in re.findall(r"\w+", which.lower()) if w not in ("my", "the", "assignment", "assignments", "homework", "it", "for", "on", "of")]
        return [r for r in self.rows() if words and sum(w in f"{r['title']} {r['note']}".lower() for w in words) >= max(1, .6 * len(words))]

    def text(self) -> str:
        now, rows = self.now(), self.rows()
        shown = [r for r in rows if (r["due"] - now).days < 60][:20]
        lines = [f"- {r['title']}" + (f" ({r['note']})" if r["note"] else "") + (f": overdue since {r['due']:%d %b}" if r["due"] < now else f": due {self.said(r['due'])}, {span((r['due'] - now).total_seconds())} left") for r in shown]
        out = "Still to submit:\n" + "\n".join(lines) if lines else "Nothing due. Suspicious, but okay 😌"
        return out + ("" if self.linked else "\n\nGoogle Classroom isn't connected yet: Integrations on the laptop, Google Classroom, Connect. Until then tell me like: assignment: DBMS report due Friday 5 pm")

    # -- Google Classroom ---------------------------------------------------------------
    async def _pages(self, url: str, key: str, **params) -> list[dict]:
        out = []
        for _ in range(8):
            body = await self.core.google.api("classroom", "GET", url, params=params)
            out += body.get(key, [])
            if not body.get("nextPageToken"):
                break
            params = {**params, "pageToken": body["nextPageToken"]}
        return out

    def _due(self, work: dict) -> dt.datetime | None:
        d, t = work.get("dueDate"), work.get("dueTime") or {}
        if not d or not all(d.get(k) for k in ("year", "month", "day")):
            return None
        if not t:  # only a date: the end of that day here
            return dt.datetime(d["year"], d["month"], d["day"], 23, 59, tzinfo=self.zone)
        return dt.datetime(d["year"], d["month"], d["day"], t.get("hours", 0), t.get("minutes", 0), tzinfo=dt.timezone.utc).astimezone(self.zone)

    async def sync(self) -> list[dict]:
        """Bring the list up to date. Returns what was handed in since the last look."""
        first, now, have = not self.db.kv_get("classroom_seen", False), self.now(), {r["id"]: r for r in self.rows(True)}
        done, new = [], []
        for course in await self._pages(f"{API}/courses", "courses", studentId="me", courseStates="ACTIVE", pageSize=50):
            base = f"{API}/courses/{quote(str(course['id']), safe='')}/courseWork"
            states = {s["courseWorkId"]: s.get("state", "") for s in await self._pages(f"{base}/-/studentSubmissions", "studentSubmissions", userId="me", pageSize=100)}
            for work in await self._pages(base, "courseWork", pageSize=100):
                due, key, handed = self._due(work), f"gc_{course['id']}_{work['id']}", states.get(work["id"], "") in HANDED_IN
                old = have.get(key)
                if not due or not old and (handed or due < now - dt.timedelta(days=1)):
                    continue
                title = " ".join(str(work.get("title", "Assignment")).split())[:120]
                if not old:
                    self.db.run("INSERT INTO board(id,kind,title,note,at,created,tainted) VALUES(?,'due',?,?,?,?,1)", key, title, " ".join(str(course.get("name", "")).split())[:60], due.isoformat(), time.time())
                    new.append({"title": title, "due": due})
                    continue
                self.db.run("UPDATE board SET title=?, at=? WHERE id=?", title, due.isoformat(), key)
                if handed and not old["done"]:
                    self.db.run("UPDATE board SET done=? WHERE id=?", time.time(), key)
                    done.append({**old, "title": title})
                elif old["done"] and not handed and not old["value"]:  # taken back in Classroom
                    self.db.run("UPDATE board SET done=0 WHERE id=?", key)
        self.db.kv_set("classroom_at", time.time())
        self.db.kv_set("classroom_seen", True)
        if new or done:
            self.core.board._changed()
        if new:
            rows = sorted(new, key=lambda r: r["due"])
            text = (f"Connected to your Classroom 🎓 {len(new)} to submit. Next: " if first else "New in Classroom: ") + "; ".join(f"{r['title']}, due {self.said(r['due'])}" for r in rows[:4]) + "."
            await self.core.notify(text, True, tainted=True, brief=text)
        return done

    async def refresh(self) -> list[dict]:
        """The same, but a failure never stops the rest. A sign-in that ran out is told once a day."""
        if not self.linked:
            return []
        try:
            return await self.sync()
        except (ConnectionError, aiohttp.ClientError, TimeoutError, OSError, KeyError) as exc:
            log.warning("classroom: %s", str(exc)[:200])
            self.db.kv_set("classroom_at", time.time())
            today = self.now().date().isoformat()
            if re.search(r"renewed|40[13]", str(exc)) and self.db.kv_get("classroom_told", "") != today:
                self.db.kv_set("classroom_told", today)
                blocked = "Google didn't let me into your Classroom. Your university may block outside apps, or the Classroom API isn't switched on in your Google project." if "403" in str(exc) else AUTH
                await self.core.notify(blocked, True, brief=blocked)
            return []

    # -- time ------------------------------------------------------------------------------
    def close(self) -> list[dict]:
        """What she nags about: due within a day, or late for less than a day."""
        now = self.now()
        return [r for r in self.rows() if not r["value"] and -86400 < (r["due"] - now).total_seconds() <= 86400]

    async def tick(self) -> None:
        if self.job and not self.job.done():
            return
        now, near = self.now(), self.close()
        stale = time.time() - self.db.kv_get("classroom_at", 0) > (600 if near else 3600)
        soon = any(0 < (r["due"] - now).total_seconds() < 3 * 3600 for r in near)
        awake = soon or not (now.hour < 7 or now.hour == 7 and now.minute < 30)
        nag = near and awake and time.time() - self.db.kv_get("due_nagged", 0) >= 3600
        if self.linked and self.core.online and (stale or nag) or nag:
            self.job = self.core.spawn(self.round(bool(nag)))

    async def round(self, nag: bool) -> None:
        for r in await self.refresh() if self.core.online else []:
            text = self.praise(r["title"])
            await self.core.notify(text, True, tainted=True, brief=text)
        near = self.close()  # looked at again: what was just handed in needs no nagging
        if nag and near:
            self.db.kv_set("due_nagged", time.time())
            text = self.nag(near)
            await self.core.notify(text, True, tainted=any(r["tainted"] for r in near), brief=text)

    def _line(self, lines: tuple, key: str) -> str:
        """Never the same line twice in a row."""
        last = self.db.kv_get(key, -1)
        pick = random.choice([i for i in range(len(lines)) if i != last])
        self.db.kv_set(key, pick)
        return lines[pick]

    def nag(self, near: list[dict]) -> str:
        now, first = self.now(), near[0]
        left = (first["due"] - now).total_seconds()
        text = self._line(LATE if left < 0 else NAG, "due_line").format(t=first["title"], left=span(left))
        return text[0].upper() + text[1:] + (f"\nAnd also: {', '.join(r['title'] for r in near[1:5])}." if len(near) > 1 else "")

    def praise(self, title: str) -> str:
        return self._line(LOVE, "love_line").format(t=title)

    async def submitted(self, which: str) -> str:
        """The owner says it is handed in. For Classroom work Classroom has the last word."""
        rows = self.find(which) if which else self.close()[:1] or self.rows()[:1]
        if not rows:
            return ""
        r = rows[0]
        if len(rows) > 1:
            return "Which one? " + ", ".join(x["title"] for x in rows[:6])
        if r["id"].startswith("gc_") and self.linked:
            await self.refresh()
            if not self.db.one("SELECT done FROM board WHERE id=?", r["id"])["done"]:
                return f"Nice try 😏 Classroom still says {r['title']} isn't turned in. Press Turn in there. If you handed it in some other way, say stop nagging about {r['title']}."
        self.db.run("UPDATE board SET done=? WHERE id=?", time.time(), r["id"])
        self.core.board._changed()
        return self.praise(r["title"])


async def direct(core, text: str, channel: str) -> str:
    d = core.deadlines
    if len(text) > 250:
        return ""
    if SYNC.fullmatch(text) or SHOW.fullmatch(text):
        won = await d.refresh() if d.linked and (SYNC.fullmatch(text) or time.time() - core.db.kv_get("classroom_at", 0) > 300) else []
        return "\n".join([*(d.praise(r["title"]) for r in won), d.text()])
    if m := QUIET.fullmatch(text):
        rows = d.find(m["x"]) if m["x"] else d.close()
        if not rows:
            return ""
        for r in rows:
            core.db.run("UPDATE board SET value=1 WHERE id=?", r["id"])
        return f"Fine, I'm quiet about {', '.join(r['title'] for r in rows)}. It's still on your list."
    if (m := DONE.fullmatch(text)) and d.rows():
        return await d.submitted(m["x"] or "")
    if m := ADD.fullmatch(text):
        try:
            return d.add(m["a"] or m["b"], m["when"])
        except ValueError:
            return ""  # said some other way: the AI has the tool too
    return ""


def build(core) -> list[Tool]:
    d = core.deadlines = Deadlines(core)
    S = {"type": "string"}

    def add(a, ctx) -> str:
        return d.add(a["title"], a["due"], a.get("course", ""), ctx.tainted)

    return [
        Tool("deadline_add", "Save an assignment or other thing to hand in with its due date, for example from a notice the owner forwarded. The owner is nagged on the last day until it is submitted. Never guess a date that is not there", add,
             {"title": S, "due": {**S, "description": "YYYY-MM-DDTHH:MM, or YYYY-MM-DD when no time is given"}, "course": S}, ("title", "due"), Risk.LOW, taint_safe=True),
        Tool("deadlines", "The owner's open assignments and due dates, from Google Classroom and from what they told", lambda a, ctx: d.text(), {}, private=True, untrusted=True),
    ]
