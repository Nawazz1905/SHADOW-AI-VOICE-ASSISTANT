"""The hidden dashboard: a student planner that opens only when it is asked for. Notes, goals, habits, day counters, mood, steps, supplements, a life wheel and an event calendar."""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
import time
from zoneinfo import ZoneInfo

from .actions import Context, Risk, Tool, Untrusted
from .db import new_id
from .orders import _LEAD

log = logging.getLogger(__name__)
KINDS = {"note": "note", "goal": "goal", "habit": "habit", "without": "day counter", "supplement": "supplement"}
AREAS = ("Body", "Mind", "Money", "Love", "Family", "Study", "Growth", "Fun")
TINY = {"Body": "Stretch for 5 minutes", "Mind": "10 quiet minutes without phone", "Money": "Write down what I spend", "Love": "One kind message a day", "Family": "Call home", "Study": "25 focused minutes", "Growth": "Read 5 pages", "Fun": "One thing just for fun"}
MOODS = ("awful", "low", "okay", "good", "great")
TOOK = re.compile(r"(?i)\b(?:took|taken|did take|have had|had|(?:le|kha|khaa) (?:li|liya|liye))\b")
NOT_TOOK = re.compile(r"(?i)\?|\b(?:not|never|haven'?t|didn'?t|hasn'?t|nahi|remind|forgot|should|if|when|before|yesterday|kal|will|stop|add|wish)\b")
CARDS = ("plan", "sleep", "water", "supplements", "steps", "mood", "habits", "without", "focus", "breathe", "money", "notes", "journal", "events")
PAGES = {"Today": "today", "Week": "week", "Calendar": "calendar", "Notes": "notes", "Coaches": "coaches", "Goals": "goals", "Life": "life", "Edit": "edit"}
COACHES = {"sleep": "a sleep coach", "water": "a food and water coach", "gym": "a gym coach", "study": "a study coach", "money": "a money coach"}


class Board:
    def __init__(self, core) -> None:
        self.core, self.db, self.life, self._google = core, core.db, core.life, {}

    def now(self) -> dt.datetime:
        return self.life.now()

    def _changed(self) -> None:
        self.life._changed()

    # -- things ------------------------------------------------------------------
    def rows(self, kind: str) -> list[dict]:
        if kind == "note":  # one list for everything: the same that "note: ..." fills and the morning brief reads
            return [{"id": r["id"], "title": r["title"], "note": "", "at": "", "value": 0, "created": r["created"], "done": r["updated"] if r["status"] == "done" else 0, "tainted": r["tainted"]}
                    for r in self.db.all("SELECT * FROM tasks WHERE agent='owner' AND deadline IS NULL AND status NOT IN ('cancelled','failed') AND (status!='done' OR updated>?) ORDER BY status='done', created DESC LIMIT 200", time.time() - 30 * 86400)]
        return self.db.all("SELECT * FROM board WHERE kind=? ORDER BY done>0, created DESC", kind)

    def add(self, kind: str, title: str, note: str = "", at: str = "", value: float = 0, tainted: bool = False) -> str:
        title = " ".join(str(title).split())[:300 if kind == "note" else 90]
        if kind not in KINDS or not title:
            raise ValueError("it needs a name")
        if any(r["title"].lower() == title.lower() and not r["done"] for r in self.rows(kind)):
            return f"{title} is already there."
        if len(self.rows(kind)) >= 200:
            raise ValueError("that list is full, delete something first")
        if kind == "note":
            self.core.tasks.create(title, "owner", status="paused", tainted=tainted)
            self._changed()
            return f"Noted: {title}."
        self.db.run("INSERT INTO board(id,kind,title,note,at,value,created,tainted) VALUES(?,?,?,?,?,?,?,?)", new_id("brd"), kind, title, " ".join(str(note).split())[:60], self.core.planner.clock(at) if at else "", float(value or 0), time.time(), int(tainted))
        self._changed()
        return f"Added to your {KINDS[kind]}s: {title}."

    def find(self, kind: str, which: str) -> dict:
        rows, said = self.rows(kind), " ".join(str(which).lower().split())
        hits = [r for r in rows if r["id"] == which] or [r for r in rows if r["title"].lower() == said] or [r for r in rows if said and said in r["title"].lower()]
        if len(hits) != 1:
            raise LookupError(f"{'several fit' if hits else 'nothing fits'} \"{which}\"; there are: {', '.join(r['title'] for r in rows[:12]) or 'none'}")
        return hits[0]

    def drop(self, kind: str, which: str) -> str:
        r = self.find(kind, which)
        if kind == "note":
            self.core.tasks.cancel(r["id"], "owner") or self.core.tasks.update(r["id"], status="cancelled")
        self.db.run("DELETE FROM board_marks WHERE item=?", r["id"])
        self.db.run("DELETE FROM board WHERE id=?", r["id"])
        self._changed()
        return f"Removed: {r['title']}."

    def done(self, kind: str, which: str, on: bool = True) -> str:
        """Notes and goals are finished once, habits and supplements anew every day."""
        r, day = self.find(kind, which), self.now().date().isoformat()
        if kind == "supplement":
            self._quiet(r["title"], on)
        if kind == "note":
            self.core.tasks.update(r["id"], status="done" if on else "paused", progress=100 if on else 0)
        elif kind in ("habit", "supplement"):
            self.db.run("INSERT OR IGNORE INTO board_marks(item,day) VALUES(?,?)" if on else "DELETE FROM board_marks WHERE item=? AND day=?", r["id"], day)
        else:
            self.db.run("UPDATE board SET done=?, value=? WHERE id=?", time.time() if on else 0, 100 if on and kind == "goal" else r["value"], r["id"])
        self._changed()
        return f"{r['title']}: {'done ✅' if on else 'open again'}."

    def _quiet(self, title: str, on: bool = True) -> None:
        """What was taken needs no reminder any more today."""
        today, known = (self.now() - dt.timedelta(hours=4)).date().isoformat(), self.db.kv_get("habits", [])
        for h in known:
            if self._means(title, h["what"]):
                h["last"] = today if on else "" if h["last"] == today else h["last"]
        self.db.kv_set("habits", known)

    @staticmethod
    def _means(text: str, name: str) -> bool:
        plain = lambda t: {re.sub(r"s$", "", w) for w in re.findall(r"[a-z]{3,}", t.lower())} - {"take", "your", "the", "and", "have", "took", "todays", "today"}
        said = plain(text) | ({"multivitamin"} if re.search(r"(?i)\bvitamins?\b(?! [a-k]\d*\b)", text) else set())  # what they call them
        return bool(plain(name)) and plain(name) <= said

    def yesterday(self, text: str) -> str:
        """"Yesterday I took creatine and drank 4 litres": written down for yesterday, not for today."""
        from .life import DRANK, number
        if len(text) > 260 or not re.search(r"(?i)\byesterday\b", text) or re.search(r"(?i)\?|\b(?:not|never|\w+n'?t|nahi|remind|forgot|should|if|will|petrol|milk|oil)\b", text):
            return ""
        day, told = (self.now() - dt.timedelta(days=1)).date(), []
        for r in self.rows("supplement") if TOOK.search(text) else []:
            if self._means(text, r["title"]):
                self.db.run("INSERT OR IGNORE INTO board_marks(item,day) VALUES(?,?)", r["id"], day.isoformat())
                told.append(r["title"].lower())
                if day == (self.now() - dt.timedelta(hours=4)).date():  # after midnight their evening is still going on
                    self._quiet(r["title"])
        life = self.core.life
        if said := [m for m in DRANK.finditer(text) if m["w"]]:
            amount, had = min(10000, number(said[-1]["n"]) * 1000), life.total("water", "yesterday")
            if amount > had and amount >= 500:
                self.db.run("INSERT INTO counts(ts,kind,amount,note,tainted) VALUES(?,?,?,'',0)", life.span("yesterday")[1] - 60, "water", amount - had)
            told.append(f"{max(amount, had) / 1000:g} litres of water")
        if not told:
            return ""
        self._changed()
        return f"Written down for yesterday: {', '.join(told[:-1]) + ' and ' if told[1:] else ''}{told[-1]} ✅"

    def took(self, text: str) -> str:
        """"Done, took creatine and multivitamins": ticked for today, and nobody asks again."""
        if told := self.yesterday(text):
            return told
        water = self.core.life.drank(text)
        if len(text) > 260 or not TOOK.search(text) or NOT_TOOK.search(text):
            return water
        rows = [r["title"] for r in self.rows("supplement")]
        ticked = [t for t in rows if self._means(text, t)]
        if re.search(r"(?i)\b(?:medicines?|meds|tablets?)\b", text) and not any(re.search(r"(?i)medicine|tablet", t) for t in rows):  # what they call their medicine
            ticked += [t for t in rows if re.search(r"(?i)vitamin", t) and t not in ticked]
        for title in ticked:
            self.done("supplement", title)
        for h in self.db.kv_get("habits", []):
            if self._means(text, h["what"]) and not any(self._means(h["what"], t) for t in ticked):
                self._quiet(h["what"])
                ticked.append(re.sub(r"(?i)^(?:take|have) (?:your |my |the )?", "", h["what"]))
        done = f"Ticked for today: {' and '.join(t.lower() for t in ticked)} ✅ I won't remind you again today." if ticked else ""
        return f"{done} {water}".strip()

    def progress(self, which: str, percent: float) -> str:
        r, percent = self.find("goal", which), max(0, min(100, float(percent)))
        self.db.run("UPDATE board SET value=?, done=? WHERE id=?", percent, time.time() if percent >= 100 else 0, r["id"])
        self._changed()
        return f"{r['title']}: {percent:g}%."

    def restart(self, which: str) -> str:
        r = self.find("without", which)
        self.db.run("UPDATE board SET created=? WHERE id=?", time.time(), r["id"])
        self._changed()
        return f"{r['title']} starts again from day 0. No drama, today counts."

    def put(self, kind: str, amount: float) -> None:
        self.db.run("INSERT INTO counts(ts,kind,amount,note,tainted) VALUES(?,?,?,'',0)", self.now().timestamp(), kind, amount)
        self._changed()

    def mood(self, n: int) -> str:
        if not 1 <= int(n) <= 5:
            raise ValueError("1 to 5")
        self.put("mood", int(n))
        return f"Noted: {MOODS[int(n) - 1]}." + (" Be gentle with yourself today." if int(n) < 3 else "")

    def energy(self, n: int) -> str:
        if not 1 <= int(n) <= 5:
            raise ValueError("1 to 5")
        self.put("energy", int(n))
        left = [r for r in self.core.planner.items(self.now().date()) if not r["done"] and r["kind"] == "plan"]
        return f"Energy {int(n)} of 5." + (f" You still have {len(left)} things planned. Say \"make today lighter\" and I move what can wait." if int(n) <= 2 and len(left) > 2 else "")

    def steps(self, n: int) -> str:
        if not 1 <= int(n) <= 100_000:
            raise ValueError("that number does not look right")
        self.put("steps", int(n))
        return f"{self.life.total('steps'):,.0f} of {self.life.goal('steps') or 7500:,.0f} steps today."

    def lighter(self) -> str:
        """Keeps what has a time or repeats, and the first open thing; the rest waits until tomorrow."""
        p, today = self.core.planner, self.now().date()
        loose = [r for r in p.items(today) if not r["done"] and r["kind"] == "plan" and not r["days"] and not r["start"]][1:]
        for r in loose:
            p.move(r["id"], today, (today + dt.timedelta(days=1)).isoformat())
        return f"Moved to tomorrow: {', '.join(r['title'] for r in loose)}. One thing at a time." if loose else "Today is already light: nothing without a fixed time can move."

    def rate(self, area: str, n: int) -> str:
        name = next((a for a in AREAS if a.lower() == str(area).lower().strip()), None)
        if not name or not 1 <= int(n) <= 10:
            raise ValueError(f"an area ({', '.join(AREAS)}) and 1 to 10")
        self.db.kv_set("wheel", {**(self.db.kv_get("wheel", {}) or {}), name: int(n)})
        self._changed()
        return f"{name}: {int(n)} of 10."

    # -- the page --------------------------------------------------------------------
    def _last(self, kind: str) -> int:
        """Today's latest check-in, 0 when there is none."""
        row = self.db.one("SELECT amount FROM counts WHERE kind=? AND ts>=? ORDER BY ts DESC, id DESC LIMIT 1", kind, self.life.span("today")[0])
        return int(row["amount"]) if row else 0

    def _seed(self) -> None:
        """Once: the daily reminders for creatine and the like show up as supplements by themselves."""
        if not self.db.kv_get("board_seeded", False):
            self.db.kv_set("board_seeded", True)
            for h in self.db.kv_get("habits", []):
                if re.search(r"(?i)creatine|vitamin|omega|magnesium|protein|zinc|medicine|tablet|supplement", h["what"]):
                    self.add("supplement", re.sub(r"(?i)^(?:take|have) (?:your |my |the )?", "", h["what"]).capitalize(), at=h["moment"] if ":" in h["moment"] else "")

    def page(self) -> dict:
        self._seed()
        p, today = self.core.planner, self.now().date()
        days = [(today - dt.timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
        marks: dict[str, set] = {}
        for m in self.db.all("SELECT item,day FROM board_marks WHERE day>?", (today - dt.timedelta(days=366)).isoformat()):
            marks.setdefault(m["item"], set()).add(m["day"])

        def daily(r: dict) -> dict:
            mine, n, day = marks.get(r["id"], set()), 0, today
            if today.isoformat() not in mine:
                day -= dt.timedelta(days=1)
            while day.isoformat() in mine:
                n, day = n + 1, day - dt.timedelta(days=1)
            return {"id": r["id"], "title": r["title"], "at": r["at"], "note": r["note"], "today": today.isoformat() in mine, "week": [d in mine for d in days], "streak": n}
        plain = lambda r: {"id": r["id"], "title": r["title"], "note": r["note"], "value": r["value"], "done": bool(r["done"])}
        zone = self.now().tzinfo
        since = lambda r: max(0, (today - dt.datetime.fromtimestamp(r["created"], zone).date()).days)
        life, items = self.life.page(), p.items(today)
        slept, mood, energy = life["sleep"]["week"][-1], self._last("mood"), self._last("energy")
        parts = [x for x in (min(1, slept / 8) if slept else None, mood / 5 if mood else None, energy / 5 if energy else None) if x is not None]
        week = [{"day": d, "steps": 0, "mood": 0} for d in days]
        for r in self.db.all("SELECT kind, date(ts,'unixepoch','localtime') AS d, sum(amount) AS n, avg(amount) AS a FROM counts WHERE kind IN ('steps','mood') AND ts>? GROUP BY kind, d", time.time() - 8 * 86400):
            for w in week:
                if w["day"] == r["d"]:
                    w[r["kind"]] = r["n"] if r["kind"] == "steps" else round(r["a"], 1)
        wheel = self.db.kv_get("wheel", {}) or {}
        low = min((a for a in AREAS if a in wheel), key=lambda a: wheel[a], default="")
        return {"today": today.isoformat(), "now": f"{self.now():%H:%M}", "items": items, "life": life, "form": round(100 * sum(parts) / len(parts)) if parts else None, "of": [n for n, v in (("sleep", slept), ("mood", mood), ("energy", energy)) if v],
                "plan": round(100 * sum(r["done"] for r in items) / len(items)) if items else None, "mood": mood, "energy": energy, "steps": {"today": self.life.total("steps"), "goal": self.life.goal("steps") or 7500}, "days": week,
                "notes": [plain(r) for r in self.rows("note")], "goals": [plain(r) for r in self.rows("goal")], "habits": [daily(r) for r in self.rows("habit")], "supplements": sorted((daily(r) for r in self.rows("supplement")), key=lambda r: r["at"] or "99"),
                "without": [{"id": r["id"], "title": r["title"], "days": since(r)} for r in self.rows("without")], "wheel": [{"name": a, "n": wheel.get(a, 0), "tiny": TINY[a]} for a in AREAS], "low": low,
                "lists": self.db.kv_get("lists", {}) or {}, "journal": self.core.evening.rows(), "journal_today": self.core.evening.day(), "hidden": self.db.kv_get("board_hidden", []), "cards": CARDS, "google": self.core.google.status("calendar")}

    # -- the calendar -------------------------------------------------------------------
    async def _from_google(self, first: dt.date, last: dt.date) -> tuple[list[dict], str]:
        """(events, problem). Read at most every five minutes for the same month."""
        if self.core.google.status("calendar") != "connected":
            return [], ""
        kept = self._google.get(first)
        if kept and time.time() - kept[0] < 300:
            return kept[1], ""
        from .google_tools import CALENDAR
        zone = ZoneInfo(self.core.settings.get("timezone"))
        edge = lambda d: dt.datetime.combine(d, dt.time(), zone).isoformat()
        try:
            found = await self.core.google.api("calendar", "GET", CALENDAR, params={"timeMin": edge(first), "timeMax": edge(last + dt.timedelta(days=1)), "singleEvents": "true", "orderBy": "startTime", "maxResults": 250})
        except Exception as exc:
            log.warning("calendar: %s", type(exc).__name__)
            return kept[1] if kept else [], "Google Calendar isn't answering right now."
        out = []
        for e in found.get("items", []):
            start, end = e.get("start", {}), e.get("end", {})
            title = str(e.get("summary") or "(no title)")[:120]
            if start.get("dateTime"):
                a, b = (dt.datetime.fromisoformat(x["dateTime"]).astimezone(zone) for x in (start, end))
                out.append({"day": a.date().isoformat(), "start": f"{a:%H:%M}", "minutes": max(0, round((b - a).total_seconds() / 60)), "title": title, "kind": "google"})
            elif start.get("date"):
                day, stop = dt.date.fromisoformat(start["date"]), dt.date.fromisoformat(end.get("date", start["date"]))
                while day < max(stop, dt.date.fromisoformat(start["date"]) + dt.timedelta(days=1)) and day <= last:
                    out.append({"day": day.isoformat(), "start": "", "minutes": 0, "title": title, "kind": "google"})
                    day += dt.timedelta(days=1)
        self._google[first] = (time.time(), out)
        return out, ""

    async def month(self, month: str = "") -> dict:
        today = self.now().date()
        begin = dt.date.fromisoformat(month + "-01") if re.fullmatch(r"\d{4}-\d\d", month or "") else today.replace(day=1)
        first = begin - dt.timedelta(days=begin.weekday())
        last = first + dt.timedelta(days=41)
        events, problem = await self._from_google(first, last)
        days = []
        for i in range(42):
            day = first + dt.timedelta(days=i)
            iso = day.isoformat()
            theirs = [e for e in events if e["day"] == iso]
            twins = {(e["title"].lower(), e["start"]) for e in theirs}  # saved in both places, shown once
            mine = [{"id": r["id"], "title": r["title"], "start": r["start"], "minutes": r["minutes"], "kind": r["kind"], "done": r["done"], "weekly": bool(r["days"])} for r in self.core.planner.items(day) if (r["title"].lower(), r["start"]) not in twins]
            mine += self.core.deadlines.day(day)
            special = [{"title": self.life.called(d), "start": "", "minutes": 0, "kind": "date"} for d in self.life.dates() if (d["month"], d["day"]) == (day.month, day.day)]
            days.append({"day": iso, "in": day.month == begin.month, "events": special + sorted(theirs + mine, key=lambda e: e["start"] or "00")})
        return {"month": f"{begin:%Y-%m}", "name": f"{begin:%B %Y}", "today": today.isoformat(), "days": days, "google": self.core.google.status("calendar"), "problem": problem, "bunny": self.core.bunny.page()}

    async def event(self, title: str, day: str, start: str = "", minutes: int = 0, ctx: Context | None = None, tainted: bool = False) -> str:
        """Into the planner, and into Google Calendar too when that is connected and there is a time."""
        told = self.core.planner.add(title, day, start, minutes or (60 if start else 0), tainted=tainted)
        clock = self.core.planner.clock(start)
        if clock and self.core.google.status("calendar") == "connected" and told.startswith("Planned"):
            at = dt.datetime.combine(self.core.planner.date(day), dt.time.fromisoformat(clock), ZoneInfo(self.core.settings.get("timezone")))
            said = ctx.said if ctx else f"add event {title}"
            out = await self.core.engine.request("calendar_create", {"title": title, "start": at.isoformat(), "minutes": minutes or 60}, Context("core", "owner", ctx.channel if ctx else "desktop", said=said))
            self._google.clear()
            log.info("calendar: %s", out.status); told += " It's in Google Calendar too." if out.status == "done" else " Google Calendar waits for your yes." if out.status == "waiting" else " Google Calendar did not take it."
        return told

    # -- coaches ---------------------------------------------------------------------------
    async def coach(self, which: str) -> str:
        if which not in COACHES:
            raise ValueError("no such coach")
        life, c = self.life.page(), None
        c = life["counts"]
        facts = {"sleep": f"Hours of sleep in the last 7 days, 0 means not logged: {[round(n, 1) for n in life['sleep']['week']]}. Goal 7 to 9.",
                 "water": f"Water in ml in the last 7 days: {c['water']['week']}, goal {c['water']['goal']:g}. Supplements: {', '.join(r['title'] for r in self.rows('supplement')) or 'none'}.",
                 "gym": f"{life['coach']}\nStreaks: {'; '.join(life['streaks']) or 'none'}. Steps today: {self.life.total('steps'):g}.",
                 "study": f"{life['focus']['text']} Plan for the next days:\n{self.core.planner.week(self.now().date())[:1800]}",
                 "money": f"Spent per day in rupees, last 7 days: {c['money']['week']}. This month: {c['money']['month']:g}. By purpose: {[(m['note'] or 'other', round(m['n'])) for m in life['money']]}."}[which]
        reply = await self.core.gateway.chat([{"role": "system", "content": f"You are SHADOW, the owner's close friend, being {COACHES[which]} for a moment. Use only the facts given; where nothing is logged, say so and name the one easiest thing to log. "
                                               "Three short sentences at most: what you see, what it means, one small step for today. Plain, warm English, no lists, no medical claims."}, {"role": "user", "content": facts}], agent="core", purpose="chat", private=True, max_tokens=500)
        return reply["content"].strip()[:900]

    async def do(self, a: dict) -> str:
        """The buttons of the page."""
        do, what, kind = str(a.get("do")), str(a.get("id") or a.get("title") or ""), str(a.get("kind") or "")
        if do == "add":
            return self.add(kind, what, str(a.get("note") or ""), str(a.get("at") or ""))
        if do in ("done", "open"):
            return self.done(kind, what, do == "done")
        if do == "delete":
            return self.drop(kind, what)
        if do == "event":
            return await self.event(what, str(a["day"]), str(a.get("start") or ""), int(a.get("minutes") or 0))
        if do == "coach":
            return await self.coach(what)
        if do == "hide":
            gone = [c for c in self.db.kv_get("board_hidden", []) if c != what]
            self.db.kv_set("board_hidden", gone + [what] if a.get("on") and what in CARDS else gone)
            self._changed()
            return ""
        if do == "steps_reset":
            self.db.run("DELETE FROM counts WHERE kind='steps' AND ts>=?", self.life.span("today")[0])
            self._changed()
            return "Steps are back at 0 for today."
        one = {"restart": self.restart, "mood": self.mood, "energy": self.energy, "steps": self.steps}.get(do)
        if one:
            return one(what if do == "restart" else int(a["n"]))
        if do == "progress":
            return self.progress(what, a["n"])
        if do == "rate":
            return self.rate(what, a["n"])
        if do == "lighter":
            return self.lighter()
        if do == "journal":
            return self.core.evening.save(what)
        if do == "wear":
            return self.core.bunny.wear(what)
        if do == "name":
            return self.core.bunny.call(what)
        raise ValueError("unknown button")


# -- plain words ---------------------------------------------------------------------
_END = r"(?:\s+(?:please|pls|now|yaar))*\W*"
SAY = [(re.compile(rf"(?i){_LEAD}(?:{p}){_END}", re.S), f) for p, f in (
    (r"(?:add|create|start|set)(?: a| an)?(?: new)? habit(?: of| called|:)? (?P<x>.+?)", lambda b, m: b.add("habit", m["x"])),
    (r"(?:add|create|set)(?: a| an)?(?: new)? goal(?: of| called| to|:)? (?P<x>.+?)", lambda b, m: b.add("goal", m["x"])),
    (r"(?:add|create)(?: a| an)?(?: new)? supplement(?: called|:)? (?P<x>.+?)(?: at (?P<t>\d{1,2}(?::\d\d)? ?(?:am|pm)?))?", lambda b, m: b.add("supplement", m["x"], at=m["t"] or "")),
    (r"(?:start )?count(?:ing)? days without (?P<x>.+?)", lambda b, m: b.add("without", f"No {m['x']}")),
    (r"(?:i )?(?:walked|did|add)(?: another)? (?P<n>\d[\d,]*) steps(?: today)?", lambda b, m: b.steps(int(m["n"].replace(",", "")))),
    (r"(?:my )?mood(?: is)? (?P<n>[1-5])(?: (?:of|out of|/) ?5)?", lambda b, m: b.mood(int(m["n"]))), (r"(?:my )?energy(?: is)? (?P<n>[1-5])(?: (?:of|out of|/) ?5)?", lambda b, m: b.energy(int(m["n"]))),
    (r"make (?:my day|today|the day) (?:lighter|easier|light)|lighten my day", lambda b, m: b.lighter()),
    (rf"rate (?P<x>{'|'.join(AREAS)}) (?P<n>10|[1-9])(?: (?:of|out of|/) ?10)?", lambda b, m: b.rate(m["x"], int(m["n"]))),
    (r"(?:show|read|what are)(?: me)? my notes", lambda b, m: "Your notes:\n" + "\n".join(f"- {r['title']}" for r in b.rows("note") if not r["done"]) if any(not r["done"] for r in b.rows("note")) else "No open notes."))]


def direct(core, text: str, channel: str) -> str:
    if len(text) > 400:
        return ""
    for pattern, answer in SAY:
        if m := pattern.fullmatch(text):
            if "notes" in pattern.pattern and channel != "telegram" and re.search(r"(?i)\bshow", text):
                return core.reveal("Notes", channel)
            try:
                return answer(core.board, m)
            except (ValueError, LookupError) as exc:
                return f"I couldn't: {exc}."
    return ""


def build(core) -> list[Tool]:
    b = core.board = Board(core)
    S = {"type": "string"}

    async def board(a, ctx):
        do, what, n = a["do"], a.get("what") or "", a.get("number")
        if do == "show":
            p = b.page()
            text = (f"Notes: {[r['title'] for r in p['notes'] if not r['done']]}\nGoals: {[(r['title'], r['value']) for r in p['goals'] if not r['done']]}\nHabits (done today, streak): {[(r['title'], r['today'], r['streak']) for r in p['habits']]}\n"
                    f"Supplements: {[(r['title'], r['at'], r['today']) for r in p['supplements']]}\nDays without: {[(r['title'], r['days']) for r in p['without']]}\nMood {p['mood'] or 'not logged'}, energy {p['energy'] or 'not logged'}, steps {p['steps']['today']:g}\nLists: {p['lists']}")
            return Untrusted(text) if any(r["tainted"] for k in KINDS for r in b.rows(k)) else text
        if do == "event":
            return await b.event(what, a.get("day") or "today", a.get("time") or "", int(n or 0), ctx, ctx.tainted)
        if do == "add":
            return b.add(a.get("kind") or "note", what, at=a.get("time") or "", tainted=ctx.tainted)
        if do in ("done", "not_done"):
            return b.done(a.get("kind") or "note", what, do == "done")
        if do == "delete":
            return b.drop(a.get("kind") or "note", what)
        if do == "restart":
            return b.restart(what)
        if n is None and do != "lighter":
            raise ValueError("a number is needed")
        return {"mood": lambda: b.mood(n), "energy": lambda: b.energy(n), "steps": lambda: b.steps(n), "progress": lambda: b.progress(what, n), "rate": lambda: b.rate(what, n), "lighter": b.lighter}[do]()

    return [Tool("board", "The owner's dashboard: notes, goals, habits, supplements, days without something (kind without), calendar events, mood and energy from 1 to 5, steps, rating of a life area from 1 to 10. lighter moves what can wait to tomorrow", board,
                 {"do": {**S, "enum": ["add", "done", "not_done", "delete", "restart", "event", "mood", "energy", "steps", "progress", "rate", "lighter", "show"]}, "kind": {**S, "enum": list(KINDS)}, "what": S, "number": {"type": "integer", "description": "for an event: minutes"},
                  "day": {**S, "description": "today, tomorrow, a weekday or YYYY-MM-DD"}, "time": {**S, "description": "HH:MM"}}, ("do",), Risk.LOW, taint_safe=True, private=True, timeout=60)]
