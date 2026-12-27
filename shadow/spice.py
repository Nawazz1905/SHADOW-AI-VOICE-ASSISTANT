"""Three small extras: the escape text, messages to the future self, and one secret dare a day."""
from __future__ import annotations

import asyncio
import calendar
import datetime as dt
import logging
import random
import re
import time

from .db import new_id

log = logging.getLogger("shadow.spice")
_CALL = r"\W*(?:(?:hey |ok(?:ay)? )?shadow\W+)?(?:(?:please|pls|can you|could you)\s+)*"
# -- escape
WORD = re.compile(rf"(?i){_CALL}(?:change|set|make) (?:my |the )?(?:escape|code|secret)[ -]?(?:code )?word (?:to|as|:)\s*(?P<x>[\w ]{{3,30}}?)\W*")
URGENT = ("🚨 Please come right now, it's urgent. Call me as soon as you see this.", "🚨 Where are you? Something came up at the room and I need you here immediately.", "🚨 Emergency at home, please leave now and call me on the way.")
AGAIN = ("Are you coming?? Please hurry.", "Still waiting, this can't wait. Please leave now.", "Please pick up. It's really urgent.")
# -- future self
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MON = r"(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*"
_WHEN = rf"(?:(?:in|after)\s+(?P<c>\d+|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+(?P<u>day|week|month|year)s?(?: from now)?|on\s+(?:the )?(?:(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of )?(?P<m>{_MON})|(?P<m2>{_MON})\s+(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?)(?:,?\s+(?P<y>20\d\d))?)"
FUTURE = re.compile(rf"(?is){_CALL}(?:(?:send|save|write|leave|keep) )?(?:(?:a |this )?(?:message|note|letter|text) )?(?:to |for )?(?:my )?future (?:me|self|you)(?:\s*,?\s*{_WHEN})?\s*(?:[:,—–-]|saying|that)?\s*(?P<x>.*)")
LETTERS = re.compile(rf"(?i){_CALL}(?:(?:show|list)(?: me)? )?(?:my )?(?:future messages|messages to (?:my )?future (?:me|self))\W*")
# -- dares
DARE = re.compile(rf"(?i){_CALL}(?:dare me|(?:give|send|tell) me (?:a |my |today'?s |another )?(?:secret )?dare|(?:another|new|secret|today'?s) (?:secret )?dare)\W*")
DID = re.compile(r"(?i)\W*(?:(?:i )?(?:did|finished|completed) (?:the |my |today'?s )?(?:secret )?dare|(?:secret )?dare (?:is )?(?:done|completed|finished)|done with (?:the |my )?dare)\W*")
PASS = re.compile(r"(?i)\W*(?:skip|pass)(?: on)? (?:the |my |this |today'?s )?dare\W*")
SCORE = re.compile(rf"(?i){_CALL}(?:(?:what(?:'?s| is)|show(?: me)?) )?(?:my )?dares? (?:score|points|count)\W*")
DARES_OFF = re.compile(rf"(?i){_CALL}(?:(?P<off>stop|no more|turn off)|start|turn on) (?:the |my |daily |sending )*(?:secret )?dares\W*")
DARES = ("Compliment a stranger today, a real one.", "Eat one meal with your other hand.", "Call someone you haven't spoken to in months. No reason needed.", "Walk backwards for 20 steps where nobody asks why.", "Speak only in questions for the next 10 minutes.", "Send a friend a voice note singing one line.",
         "Learn to say hello in a language you've never spoken and use it once.", "No phone for one full hour, starting whenever you're ready.", "Draw your best friend in 60 seconds and send it to them.", "Do 30 squats the moment you read this.", "Take the longest way home today.", "Tell one really bad joke with a completely serious face.",
         "Write down three things you're good at. No being humble.", "Take a photo of something purple.", "Hold a plank for the length of one chorus.", "Drink a full glass of water without stopping. Easy points.", "Give your room a two-minute speed clean.", "Text your mum or dad one thing you're thankful for.", "Use the word spectacular in three conversations today.",
         "Learn one magic trick and fool one person.", "Take a cold shower for the last 30 seconds.", "Sit somewhere new for lunch.", "Make a paper plane and land it on a target five steps away.", "Greet the next three people you meet by name.", "Do your next set of stairs like a movie hero.", "Write a two-line poem about your laptop.", "Sleep before midnight tonight. Hard mode.",
         "Ask someone older for the best advice they ever got.", "Dance to one whole song, alone or not.", "Stare at the sky for three minutes. No phone.", "Say no to one thing you'd usually say yes to.", "Do something kind and tell nobody. Not even me.", "Balance on one leg while you brush your teeth.", "Name five things you can hear right now.", "Teach somebody one thing you learned this week.")


class Spice:
    def __init__(self, core) -> None:
        self.core, self.db, self.second = core, core.db, None

    def now(self) -> dt.datetime:
        return self.core.planner.now()

    # -- escape --------------------------------------------------------------------
    def escape(self, minutes: int = 0, phone: bool = True) -> str:
        first, then = random.choice(URGENT), random.choice(AGAIN)

        async def send() -> None:
            try:
                if minutes or not phone:
                    await asyncio.sleep(minutes * 60 or 5)
                    await self.core.telegram.tell(first)
                await asyncio.sleep(60)
                await self.core.telegram.tell(then)
            except Exception as exc:
                log.warning("escape text: %s", type(exc).__name__)
        if self.second and not self.second.done():
            self.second.cancel()
        if self.core.telegram:
            self.second = self.core.spawn(send())
        return "👍" if minutes or not phone else first

    # -- the future self --------------------------------------------------------------
    def date(self, m: re.Match) -> dt.date | None:
        today = self.now().date()
        if m["c"]:
            words = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")
            n = 1 if m["c"].lower() in ("a", "an") else words.index(m["c"].lower()) + 1 if m["c"].lower() in words else int(m["c"])
            unit = m["u"].lower()
            if unit in ("day", "week"):
                return today + dt.timedelta(days=n * (7 if unit == "week" else 1)) if n <= 5000 else None
            total = today.year * 12 + today.month - 1 + n * (12 if unit == "year" else 1)
            y, mon = total // 12, total % 12 + 1
            return dt.date(y, mon, min(today.day, calendar.monthrange(y, mon)[1])) if y <= today.year + 20 else None
        if m["d"] or m["d2"]:
            mon = MONTHS.index((m["m"] or m["m2"])[:3].lower()) + 1
            for y in [int(m["y"])] if m["y"] else [today.year, today.year + 1]:
                try:
                    if (day := dt.date(y, mon, int(m["d"] or m["d2"]))) > today:
                        return day
                except ValueError:
                    continue
        return None

    def letter(self, text: str, day: dt.date) -> str:
        self.db.run("INSERT INTO board(id,kind,title,at,created) VALUES(?,'future',?,?,?)", new_id("brd"), text.strip()[:3000], day.isoformat(), time.time())
        return f"Sealed 💌 You get it on {day:%d %B %Y}. I won't show it to you before that."

    # -- dares -----------------------------------------------------------------------
    def dare(self) -> str:
        have = self.db.kv_get("dare", {}) or {}
        used = have.get("used", [])
        pick = random.choice([i for i in range(len(DARES)) if i not in used] or range(len(DARES)))
        self.db.kv_set("dare", {**have, "day": self.now().date().isoformat(), "text": DARES[pick], "open": True, "used": [*used, pick][-(len(DARES) - 6):]})
        return f"🤫 Secret dare: {DARES[pick]}\nSay dare done for a point."

    def scored(self) -> str:
        have = self.db.kv_get("dare", {}) or {}
        if not have.get("open"):
            return "There's no open dare. Say dare me."
        today, last = self.now().date(), have.get("last", "")
        run = have.get("run", 0) + 1 if last == (today - dt.timedelta(days=1)).isoformat() else max(1, have.get("run", 0)) if last == today.isoformat() else 1
        have |= {"open": False, "points": have.get("points", 0) + 1, "run": run, "last": today.isoformat()}
        self.db.kv_set("dare", have)
        return f"Legend 😎 That's {have['points']} point{'s' if have['points'] > 1 else ''}" + (f", {run} days in a row." if run > 1 else ".")

    # -- time ------------------------------------------------------------------------
    async def tick(self) -> None:
        now = self.now()
        if now.hour >= 9:
            for r in self.db.all("SELECT * FROM board WHERE kind='future' AND done=0 AND at<=?", now.date().isoformat()):
                self.db.run("UPDATE board SET done=? WHERE id=?", time.time(), r["id"])
                text = f"💌 A message from you, written on {dt.datetime.fromtimestamp(r['created'], now.tzinfo):%d %B %Y}:\n\n{r['title']}"
                await self.core.notify(text, True, brief=text)
        have = self.db.kv_get("dare", {}) or {}
        if self.db.kv_get("dares_on", False) and have.get("day") != now.date().isoformat() and random.Random(now.toordinal()).randint(11, 18) <= now.hour < 21:
            text = self.dare()
            await self.core.notify(text, True, brief=text)


async def direct(core, text: str, channel: str) -> str:
    s = core.spice
    word = core.db.kv_get("escape_word", "pineapple")
    if len(text) < 60 and (m := re.fullmatch(rf"(?i)\W*{re.escape(word)}(?:\s+(?:in )?(?P<n>\d{{1,3}})\s*(?:m|mins?|minutes?)?)?\W*", text)):
        return s.escape(min(180, int(m["n"] or 0)), channel == "telegram")
    if m := WORD.fullmatch(text):
        core.db.kv_set("escape_word", " ".join(m["x"].lower().split()))
        return f"Your escape word is {m['x'].lower()} now. Text it to me and I send something urgent."
    if LETTERS.fullmatch(text):
        rows = core.db.all("SELECT at FROM board WHERE kind='future' AND done=0 ORDER BY at")
        return f"{len(rows)} sealed: " + ", ".join(f"{dt.date.fromisoformat(r['at']):%d %b %Y}" for r in rows) + ". No peeking." if rows else "Nothing is sealed yet. Say: message to future me in 3 months, and then your words."
    if m := FUTURE.fullmatch(text):
        day, words = s.date(m), m["x"].strip()
        if not day:
            return "On which day should future you get it? Say it like: message to future me in 3 months: and then your words."
        if len(words) < 3:
            core.db.kv_set("future_ask", {"at": time.time(), "day": day.isoformat()})
            return f"For {day:%d %B %Y}. Go on, what do you want to tell yourself?"
        return s.letter(words, day)
    ask = core.db.kv_get("future_ask", None)
    if ask and time.time() - ask["at"] < 600:
        core.db.kv_set("future_ask", None)
        return "Okay, nothing saved." if re.fullmatch(r"(?i)\W*(?:no|cancel|never ?mind|nothing|stop)\b.{0,15}", text) else s.letter(text, dt.date.fromisoformat(ask["day"]))
    if DARE.fullmatch(text):
        return s.dare()
    have = core.db.kv_get("dare", {}) or {}
    if have.get("open") and re.fullmatch(r"(?i)\W*(?:done|did it|i did it)\W*", text):
        last = core.db.one("SELECT content FROM messages WHERE role='assistant' ORDER BY ts DESC, id DESC LIMIT 1")
        if last and "Secret dare" in last["content"]:
            return s.scored()
    if DID.fullmatch(text):
        return s.scored()
    if PASS.fullmatch(text):
        core.db.kv_set("dare", {**have, "open": False})
        return "Chicken 🐔 New one tomorrow."
    if SCORE.fullmatch(text):
        return f"{have.get('points', 0)} dare points" + (f", best run now {have['run']} days." if have.get("run", 0) > 1 else ".")
    if m := DARES_OFF.fullmatch(text):
        core.db.kv_set("dares_on", not m["off"])
        return "No more daily dares. Say dare me when you're brave." if m["off"] else "One secret dare a day, at a random time 🤫"
    return ""


def build(core) -> list:
    core.spice = Spice(core)
    return []
