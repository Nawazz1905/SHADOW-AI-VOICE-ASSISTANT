"""One honest line before bed, and "I'm leaving": the laptop stays usable for orders from the phone until the owner is back."""
from __future__ import annotations

import datetime as dt
import re
import time

import psutil

from .actions import Tool
from .db import new_id

ASK = ("One honest line about today before you sleep? 📝", "Before bed: how was today, really? One line is enough 💜", "Journal time. One honest line about today?")
SAVE = re.compile(r"(?is)\W*(?:(?:hey |ok )?shadow\W+)?(?:(?:add|write|put|save)(?: this)? (?:in|to|into) (?:my )?(?:journal|diary)\s*[:,-]?\s*|(?:dear diary|journal|diary)\s*[:,-]\s*|dear diary\s+)(?P<x>.{3,600})")
SHOW = re.compile(r"(?i)\W*(?:(?:hey |ok )?shadow\W+)?(?:(?:show|read|open|tell)(?: me)? )?(?:my |the )?(?:journal|diary)(?: (?:entries|lines|please|pls))*\W*")
NO = re.compile(r"(?i)\W*(?:no|nah|nope|skip|not (?:now|today|tonight)|later|nahi|pass)\b.{0,25}")
LEAVING = re.compile(r"(?i)\W*(?:(?:hey |ok(?:ay)? |and |so |bye )*shadow\W+|okay\W+|ok\W+|so\W+|bye\W+)*(?:i(?:'?m| am|m) (?:leaving|heading out|going out|off)(?: now| the (?:room|house|hostel)| my room| home| for (?:the )?(?:college|gym|work|class|lunch|dinner|a walk|the day|some time|a while)| to (?:the )?(?:college|gym|work|class))*|(?:start |turn on |activate )?(?:i'?m )?leaving mode(?: on)?|main? (?:ja|jaa) ?rah[ai] (?:hu|hoon|hun))(?:\W+(?:bye|okay|see you|now|shadow|take care|for now))*\W*")
LEFT_OFF = re.compile(r"(?i)\W*(?:stop|end|turn off|cancel) (?:the )?leaving mode\W*|\W*leaving mode off\W*")


class Evening:
    def __init__(self, core) -> None:
        self.core, self.db = core, core.db

    # -- journal -----------------------------------------------------------------
    def day(self) -> str:
        """The day belongs to the evening before until four in the morning."""
        return (self.core.planner.now() - dt.timedelta(hours=4)).date().isoformat()

    def rows(self, n: int = 14) -> list[dict]:
        return self.db.all("SELECT id,title,value,at FROM board WHERE kind='journal' ORDER BY created DESC, rowid DESC LIMIT ?", n)

    def ask(self, bedtime: bool = False) -> str:
        """The question, once a day, late in the evening or when they say good night."""
        now, told = self.core.planner.now(), self.db.kv_get("journal", {})
        if told.get("day") == self.day() or not bedtime and not (now.hour == 22 and now.minute >= 30 or now.hour == 23):
            return ""
        if self.db.one("SELECT 1 FROM board WHERE kind='journal' AND at=?", self.day()):
            return ""
        self.db.kv_set("journal", {"day": self.day(), "at": time.time()})
        return ASK[now.toordinal() % len(ASK)]

    def save(self, text: str) -> str:
        text = " ".join(text.split())[:600]
        if not text:
            raise ValueError("write one line first")
        mood = self.core.board._last("mood")
        self.db.run("INSERT INTO board(id,kind,title,at,value,created) VALUES(?,'journal',?,?,?,?)", new_id("brd"), text, self.day(), mood, time.time())
        self.db.kv_set("journal", {"day": self.day(), "at": 0, "mood": 0 if mood else time.time()})
        self.core.board._changed()
        from .board import MOODS

        return f"Saved in your journal 💜 Mood today: {MOODS[mood - 1]}." if mood else "Saved in your journal 💜 And how did today feel, 1 (awful) to 5 (great)?"

    def text(self) -> str:
        from .board import MOODS
        rows = self.rows(7)
        return "Your journal:\n" + "\n".join(f"- {dt.date.fromisoformat(r['at']):%a %d %b}: {r['title']}" + (f" ({MOODS[int(r['value']) - 1]})" if r["value"] else "") for r in rows) if rows else "Your journal is empty. Say: journal, today was good because..."

    # -- leaving -----------------------------------------------------------------
    async def leave(self) -> str:
        awake, battery = self.core.awake, psutil.sensors_battery()
        mine = not awake.until
        if mine:
            await awake.begin(12 * 60)
        self.db.kv_set("leaving", {"at": time.time(), "mine": mine})
        power = "" if not battery or battery.power_plugged else f" It's on battery, {round(battery.percent)}%, so plug it in if you can; at 20% I let it sleep."
        return f"Okay, go. I'm keeping the laptop awake and unlocked for your Telegram orders until you talk to me here again.{power} Leave the lid open. Anyone next to it can use it too, so say lock my laptop if that worries you."

    async def back(self) -> str:
        """The first word at the laptop after that: everything as it was."""
        state = self.db.kv_get("leaving", None)
        if not state or time.time() - state["at"] < 120:
            return ""
        self.db.kv_set("leaving", None)
        if state["mine"] and await self.core.awake.end():
            return "Welcome back 💜 Leaving mode is off, the laptop follows its normal settings again."
        return ""


async def direct(core, text: str, channel: str) -> str:
    e = core.evening
    if channel != "telegram" and len(text) < 90 and LEAVING.fullmatch(text):
        return await e.leave()
    if LEFT_OFF.fullmatch(text):
        state = core.db.kv_get("leaving", None)
        core.db.kv_set("leaving", None)
        return "Leaving mode is off." if state and (not state["mine"] or await core.awake.end()) else "Leaving mode wasn't on."
    if m := SAVE.fullmatch(text):
        return e.save(m["x"])
    if SHOW.fullmatch(text):
        return e.text()
    told = core.db.kv_get("journal", {})
    if (m := re.fullmatch(r"(?i)\W*(?:(?:i'?d say|i would say|i say|like|maybe|around|probably|it was|today was|a|an?)\W+)*([1-5])(?!\s*(?:[:.]\d|\d|am\b|pm\b|h\b|hours?|min|days?|kgs?\b|reps?|sets?|glass|cups?|%|more|times))(?:\s*(?:/|out of|of)\s*5)?(?:\W.{0,120})?", text)) and time.time() - told.get("mood", 0) < 1200:
        core.db.kv_set("journal", {**told, "mood": 0})
        core.db.run("UPDATE board SET value=? WHERE id=(SELECT id FROM board WHERE kind='journal' ORDER BY created DESC, rowid DESC LIMIT 1)", int(m[1]))
        return core.board.mood(int(m[1]))
    if time.time() - told.get("at", 0) < 5400:
        from .core import GOODNIGHT, ORDER
        core.db.kv_set("journal", {**told, "at": 0})  # only the very next message can be the answer
        if NO.fullmatch(text):
            return "Okay, no journal tonight. Sleep well 💜"
        if len(text.split()) >= 3 and "?" not in text and not ORDER.search(text) and not GOODNIGHT.search(text) and not re.search(r"(?i)https?://|^\W*(?:what|when|where|who|why|how|can|could|do|does|is|are|shadow|hey|kya|kab|kaise)\b", text):
            e.save(text)
            core.aside = ("You asked them about their day a moment ago, and this is their answer. It is saved in their journal. React to what they told you like a close friend: feel with them and say something real and specific about it. "
                          "If they are alone or low, stay with them and talk on. Mention the journal in three words at most or not at all, and ask for no score.")
    return ""


def build(core) -> list[Tool]:
    core.evening = Evening(core)
    return []
