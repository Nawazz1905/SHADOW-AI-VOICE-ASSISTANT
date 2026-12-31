"""Work that goes on in the background: starting a research in plain words, and what has really become of it.

On 29 December 2026 a finished research was called "still digging" for ten minutes and denied the next morning, because a model answered
from the chat. How far something is, that it is done and what was found now come from the task list only.
"""
from __future__ import annotations

import datetime as dt
import logging
import re
import time
from zoneinfo import ZoneInfo

from .actions import Tool
from . import orders, report
from .gateway import NoProvider
from .security import unmark, wrap_untrusted

log = logging.getLogger("shadow.work")
_R = r"\bresearch(?:es|ing|ed)?\b"
# "Make a word document of that research", "send me the pdf of the report".
AS_FILE = re.compile(r"(?is)(?=.*\b(?:make|create|give|send|convert|turn|put|export|need|want|share)\b)(?=.*\b(?:word|docx?|pdf|documents?|files?)\b)(?=.*\b(?:(?:that|this|the|your|last) (?:\w+ )?(?:research|report|findings)|research (?:you|report))\b).{8,160}")
PAPER = re.compile(r"(?i)\bresearch (?:papers?|proposal|intern\w*|project|methodology|scholar|fellow\w*|assistant)\b|\bmy research\b")
ORDERED = r"\b(?:i|that i|which i) (?:just |had |have |already )?(?:gave|give|given|assigned|asked|told)\b"
_STATE = r"\b(?:updates?|status|progress|done|finish\w*|complete[d]?|ready|results?|summary|report|found|find out|far|going|happened|time|long|show|where|tell me)\b"
# "What is the update on the work I assigned you?", "you said, the Roblox research I asked you to do, right?"
ABOUT_IT = re.compile(rf"(?is)(?=.*{_R})(?=.*(?:{_STATE}|{ORDERED}|\b(?:that|the|your) research\b)).*|(?=.*\b(?:work|tasks?|things?|jobs?)\b.{{0,24}}{ORDERED})(?=.*{_STATE}).*")
# The same without a word about what is meant; only while something runs or was just talked about.
LOOSE = re.compile(r"(?i)\W*(?:(?:okay|ok|so|and|now|hey|shadow|but|cool|well|just|can you|could you|please|why did you do)\W+)*(?:(?:any|quick|a|the|what'?s the|what is the|give me (?:a|an|the)|show me (?:a|an|the)) ?(?:quick |new |latest )?updates?|(?:the )?(?:approx\w*|estimated)\W+(?:how much )?time\b.*|how (?:much (?:more )?time|long|far)\b.*|(?:give|show|tell|read) (?:me )?(?:the |a |your )?(?:quick |short |whole |full )?(?:summary|report|results?|plan|findings)\b.*|show me the work\b.*|what did you (?:find|get)(?: out)?|(?:is|are) (?:it|you|that) (?:done|finished|ready|complete)(?: yet| with (?:it|that))?|(?:you said )?i asked you to do (?:it|that|this|some\w*)\b.*)\W*")
FULL = re.compile(r"(?i)\b(?:whole|full|complete|entire|send|telegram|phone)\b.{0,40}\b(?:it|report|plan|research|thing|summary|findings|results?|telegram|phone)\b")
# "I want you to do a little bit of research on ..."
# "a proper report on cloud jobs by morning" is a research too, whatever it is called.
REPORT_ON = re.compile(r"(?is)(?=.*\b(?:make|write|do|create|prepare|need|want|give|get)\b)(?=.*\b(?:proper|detailed|professional|full|deep|complete|research)\b[^.?!]{0,30}\breports?\b[^.?!]{0,12}\b(?:on|about|of|for)\b).*")
START = re.compile(rf"(?is)(?=.*\b(?:do|doing|start|run|carry out|need|want)\b(?:(?!\b(?:did|don'?t|not)\b).){{0,70}}{_R}).*|\W*(?:(?:hey|ok|okay|shadow|please|can you|could you|now|and|so)\W+)*research\s+(?!is\b|was\b|has\b)\w.*")
NOT_START = re.compile(rf"(?i)\b(?:did|didn'?t|have|has) (?:you|u|i)\b|\b(?:don'?t|do not|stop|cancel) (?:do|start|the|your|that|any|re)|^\W*(?:why|how did|what|when|where|who|is|was|are|were)\b|{ORDERED}|\b(?:how|where) (?:do|can|to) (?:i|we) (?:do|start) {_R}")
DEEP = re.compile(r"(?i)\b(?:proper\w*|deep(?:ly|er)?|thorough\w*|detailed|each and every|every (?:possible|single)|overnight|tomorrow|tonight|by (?:the )?morning|while i(?:'?m)? (?:sleep\w*|asleep)|take your time|chat ?gpt|gemini|claude|reddit)\b")
LATER = re.compile(r"(?i)\b(?:overnight|tomorrow|tonight|(?:by|in) (?:the )?morning|sleep\w*|asleep)\b")
GO_ON = re.compile(rf"(?is)(?=.*\b(?:continue|keep|carry on|go on|resume)\b.{{0,30}}(?:{_R}|\bdigging\b|\bthe work\b)).*")
LAPTOP = re.compile(r"(?i)(?=.*\b(?:should i|if i|can i|do i|i'?m|i am|i'?ll|i will)\b)(?=.*(?:\b(?:shut(?:ting)?|turn(?:ing)?|switch(?:ing)?|power(?:ing)?) (?:(?:it|my|the|this|laptop|pc) )*(?:down|off)\b|\bkeep (?:(?:it|my|the|this|laptop|pc) )*(?:on|open|running)\b|\bclos(?:e|ing) (?:the |my )?(?:lid|laptop)\b)).*")
# Words that say how to do it, not what it is about.
_HOW = set("""a about access again all also am an and any anything approx are as at back bit but by can chatgpt chat gpt check claude come complete completely cool cost could deep deeper detailed did do doing done don't down each else every find
for free from gemini get give giving go going good google got hello help hey hi how hurry i i'll i'm if in internet into is it it's join just kind know laptop let like listen little look lot make me mess mean morning much my need night no not now of
of okay ok on one online only or out overnight part permission permissions plan please possible proper properly quick quickly quite ready really reddit report research researches researching right room search shadow should site sites sleep so some
something source sources start sure take tell than that the them then there thing things this thorough through time to today tomorrow tonight up update use using want way ways web website websites we well what whatever when where which while who whole will with work works yeah yes yet you your youtube""".split())
# "I'm digging into it right now, give me twenty minutes": true only while something really runs.
CLAIMS = re.compile(r"(?i)\b(?:i'?m|i am|i'?ll|i will|still|let me|already|while i|just started|i started|getting)\b[^.!?]{0,40}\b(?:digg?(?:ing)?|research(?:ing)?|compil(?:e|ing)|gather(?:ing)?|investigat(?:e|ing)|div(?:e|ing) (?:in|deep)|pull(?:ing)? (?:it|the|everything|things)\b[^.!?]{0,20}\btogether|map(?:ping|ped)? (?:it|the|everything) out|crunch\w*)\b"
                    r"|\bgive me (?:a few|a couple(?: of)?|about|\w+|\d+)(?: more)? (?:minutes?|mins?|hours?)\b|\b(?:have|get) (?:it|that|this|something|everything|the \w+(?: \w+)?|a (?:\w+ )?(?:plan|summary|report)) (?:all )?(?:ready|mapped|done|organi[sz]ed)\b|\bkeep (?:working|digging) on (?:it|your|the|that)\b|\btake my time\b.*|\bhandle everything from here\b")
AGENTS_ASKED = ("research", "product", "shopping", "career", "coding", "study", "youtube")


def topical(text: str) -> list[str]:
    """What is left when the words about how and when are gone."""
    return [w for w in re.findall(r"[a-z0-9][a-z0-9'+#.-]*[a-z0-9+#]|[a-z0-9]", text.lower().replace("’", "'")) if w not in _HOW and len(w) > 2]


class Work:
    def __init__(self, core) -> None:
        self.core, self.db, self.talked = core, core.db, 0.0

    def _clock(self, ts: float) -> str:
        zone = ZoneInfo(self.core.settings.get("timezone"))
        at, now = dt.datetime.fromtimestamp(ts, zone), dt.datetime.now(zone)
        return f"{at:%I:%M %p}".lstrip("0") + ("" if at.date() == now.date() else " yesterday" if at.date() == now.date() - dt.timedelta(days=1) else f" on {at:%A}")

    # -- what is there ---------------------------------------------------------------
    def tasks(self, hours: float = 36) -> list[dict]:
        marks = ",".join("?" * len(AGENTS_ASKED))
        return self.db.all(f"SELECT * FROM tasks WHERE agent IN ({marks}) AND parent_id IS NULL AND source IN ('voice','desktop','telegram') AND created>? AND status!='cancelled' ORDER BY created DESC LIMIT 5", *AGENTS_ASKED, time.time() - hours * 3600)

    def mission(self) -> dict:
        s = self.core.missions.state
        return s if s and time.time() - s.get("asked", 0) < 48 * 3600 and s.get("status") != "stopped" else {}

    def active(self) -> bool:
        return self.mission().get("status") in ("waiting", "running") or bool(self.db.one("SELECT 1 FROM tasks WHERE agent!='owner' AND status IN ('queued','running','waiting_provider','waiting_approval')"))

    def hot(self) -> bool:
        """Is it plain what a bare "any update?" is about?"""
        rows = self.tasks(2)
        return time.time() - self.talked < 600 or self.mission().get("status") in ("waiting", "running") or any(r["status"] not in ("done", "failed") or time.time() - r["updated"] < 1800 for r in rows)

    def lines(self) -> list[str]:
        """For her own notes: what runs and what is finished. No words from outside, because titles of such work may contain some."""
        out = [f"- a research for them, started {self._clock(r['created'])}: " + ({"done": f"finished {self._clock(r['updated'])}, the answer was given to them", "failed": "it failed"}.get(r["status"], "still running")) for r in self.tasks() if r["tainted"]]
        s = self.mission()
        return out + ([f"- the big research (mission), asked {self._clock(s['asked'])}: {s['status']}"] if s else [])

    # -- what to say -------------------------------------------------------------------
    async def short(self, key: str, report: str) -> str:
        """A few sentences to be said aloud. Kept, so that asking twice costs nothing."""
        kept = self.db.kv_get("work_short", {}) or {}
        if kept.get("key") == key:
            return kept["text"]
        text = ""
        try:
            text = unmark((await self.core.gateway.chat([{"role": "system", "content": "Tell a friend what this report found, to be said aloud: four short sentences in plain English, the most useful first, with the names that matter. Only what the report says. No links, lists, headings or symbols, and no opening words."},
                                                         {"role": "user", "content": wrap_untrusted("report", report[:9000])}], agent="core", purpose="chat", private=True, max_tokens=400))["content"]).strip()
        except NoProvider as exc:
            log.info("no short version: %s", exc.reason)
        if len(text) < 40:
            body = [re.sub(r"[*#`|_>-]+", " ", t).strip() for t in report.split("\n") if len(t) > 60 and not t.lstrip().startswith(("|", "#"))]
            return " ".join(" ".join(body[:3]).split())[:450]
        self.db.kv_set("work_short", {"key": key, "text": text[:900]})
        return text[:900]

    async def _phone(self, text: str) -> bool:
        bot = self.core.telegram
        if not bot or not self.core.auth.devices():
            return False
        try:
            await bot.tell(text)
            return True
        except Exception as exc:
            log.warning("the report did not reach the phone: %s", type(exc).__name__)
            return False

    async def story(self, text: str, channel: str) -> str:
        self.talked, m, rows = time.time(), self.mission(), self.tasks()
        busy = next((r for r in rows if r["status"] not in ("done", "failed")), None)
        if m.get("status") in ("waiting", "running"):
            told = self.core.missions.status()
            done = next((r for r in rows if r["status"] == "done" and time.time() - r["updated"] < 6 * 3600), None)
            return told + (" The report comes to your Telegram in the morning." if m.get("morning") else " The report comes to your Telegram.") + (" The first quick one is already there." if done and self.core.settings.get("telegram_details") else "")
        if busy:
            minutes = max(1, round((time.time() - busy["created"]) / 60))
            how = {"waiting_provider": "it waits because my free AI limits are used up for the moment, and goes on by itself", "waiting_approval": "it waits for your yes in the Approval Centre"}.get(busy["status"], "I'm still on it. It usually takes 3 to 5 minutes, longer when my free AI limits are busy")
            return f"I started {minutes} minute{'s' * (minutes != 1)} ago, and {how}."
        ended = m.get("ended", m.get("asked", 0)) if m.get("status") == "done" else 0
        last = rows[0] if rows else None
        if ended and (not last or ended >= last["updated"]):
            key, report, at = f"mission:{m['asked']}", m.get("report", ""), ended
        elif last and last["status"] == "done":
            key, report, at = last["id"], last["result"] or "", last["updated"]
        elif last or m.get("status") == "failed":
            why = str((last or {}).get("error") or m.get("why") or "no reason was given")
            return f"It didn't work out: {why[:160]}. Say do the research again and I'll retry."
        else:
            return "Nothing is running, and I finished no research in the last days. Tell me the topic and I'll start now."
        if channel == "telegram":
            return f"Done since {self._clock(at)}.\n\n{report}"
        sent = bool(FULL.search(text)) and await self._phone(report)
        where = " I sent the whole thing to your Telegram just now." if sent else " The whole report is on your Telegram." if self.core.settings.get("telegram_details") and self.core.telegram else " Say send me the full report, and it comes to your phone."
        return f"It's done, since {self._clock(at)}. {await self.short(key, report)}{where}"

    # -- starting -------------------------------------------------------------------------
    def topic(self, text: str) -> str:
        """What to look into; from the last order when this one only says how."""
        before = self.db.kv_get("research_topic", {}) or {}
        if len(set(topical(text))) >= 2 or len(set(topical(text))) == 1 and len(text) < 80:
            told = [s for s in re.split(r"(?<=[.!?])\s+", " ".join(text.split())) if len(set(topical(s))) >= 1]  # without "listen, I need your help" and "okay?"
            return re.sub(r"(?i)^\W*(?:(?:hey|ok|okay|shadow|please|listen|and|so)\W+)+", "", " ".join(told))[:700]
        return before["text"] if time.time() - before.get("ts", 0) < 12 * 3600 else ""

    async def start(self, text: str, channel: str, gate=None) -> str:
        goal = self.topic(text)
        if not goal:
            return "Sure. What exactly should I look into?"
        if gate:
            await gate("delegate")  # they may still go on talking; nothing begins twice
        self.talked = time.time()
        self.db.kv_set("research_topic", {"text": goal, "ts": time.time()})
        if DEEP.search(text) or REPORT_ON.fullmatch(text):
            if self.mission().get("status") in ("waiting", "running"):
                return await self.story(text, channel)
            return self.core.missions.begin(goal, not LATER.search(text))
        words = set(topical(goal))
        if same := next((r for r in self.tasks(3) if r["status"] not in ("done", "failed") and len(words & set(topical(r["detail"]))) >= .5 * len(words)), None):
            return f"I'm already on that, since {self._clock(same['created'])}. It comes to your Telegram when it's done."
        ask = f"{goal}\n\n(These are the owner's own words, perhaps spoken; names may be misheard, so search for what fits. Look at three sources at least, then write a clear plan they can follow, with links. The program itself brings your answer to them.)"
        self.core.tasks.create(goal, "research", goal, source=channel, checkpoint={"messages": [{"role": "user", "content": ask}], "tainted": False, "private": False, "urls": [], "steps": 0})
        self.core._wake.set()
        return "On it, I'm searching the web now. It usually takes 3 to 5 minutes, and the result comes to your Telegram. For a full report with ChatGPT and Gemini, as Word and PDF, say do a proper research."

    async def as_file(self) -> str:
        """The last research as Word and PDF, here and on the phone."""
        from pathlib import Path
        m, last = self.mission(), next((r for r in self.tasks(24 * 14) if r["status"] == "done" and r["agent"] == "research"), None)
        if m.get("status") == "done" and m.get("paths") and (not last or m.get("ended", 0) >= last["updated"]):
            paths = [Path(p) for p in m["paths"] if Path(p).is_file()]
        elif last:
            body = unmark(last["result"] or "")
            title = re.search(r"(?m)^#\s+(.{4,110})$", body)
            paths = await report.files(self.core.settings, title[1].strip("* ") if title else " ".join(last["title"].split())[:70], "", re.sub(r"(?m)^#\s+.*\n?", "", body))
        else:
            return "I have no finished research yet. Tell me the topic, like: do a proper research on cloud jobs for freshers."
        if not paths:
            return "The research is there, but I couldn't make the files just now."
        sent, bot = False, self.core.telegram
        if getattr(bot, "state", "") == "connected" and self.core.auth.devices():
            try:
                for p in paths:
                    await bot.deliver(p.name, p.read_bytes(), False, "Your research report")
                sent = True
            except Exception as exc:
                log.warning("the report files did not reach the phone: %s", type(exc).__name__)
        return f"Here it is as {' and '.join({'.docx': 'Word', '.pdf': 'PDF'}[p.suffix] for p in paths)}, in your SHADOW files folder{' and on your Telegram' if sent else ''}: {paths[0].stem}."

    async def finished(self, row: dict) -> None:
        """Said aloud when they are there; the whole text has gone to the phone already."""
        voice = getattr(self.core, "voice", None)
        self.talked = time.time()
        if row["source"] != "voice" or not voice or not voice.wanted or self.core.hushed() or self.core.principal != "owner" or self.core.engine.locked:
            return
        last = self.db.one("SELECT max(ts) AS ts FROM messages WHERE channel='voice' AND role='user'")["ts"] or 0
        if time.time() - last < 900 and voice.state == "waiting for wake word" and not (voice.talk and voice.talk.active):
            await voice.speak("Your research is done. Say hey Shadow, give me the summary.")


async def direct(core, text: str, channel: str, gate=None) -> str:
    w = core.work
    if len(text) > 900:
        return ""
    if w.active() and len(text) < 160 and LAPTOP.search(text):
        return "Keep it on: plugged in, lid open. If it sleeps or shuts down I stop, and go on once it's back."
    if PAPER.search(text):
        return ""
    if len(text) < 300 and GO_ON.fullmatch(text) and not NOT_START.search(text):
        first = ""
        if tab := re.match(r"(?i)\W*(?:please |okay,? |now )*(close (?:this|the|that) (?:tab|page))\b", text):
            first = (await orders.windows(core, tab[1], channel) or "") + " "
        if w.mission().get("status") in ("waiting", "running") or any(r["status"] not in ("done", "failed") for r in w.tasks()):
            return first + await w.story(text, channel)
        return first + await w.start(text + " properly", channel, gate) if w.topic("") else ""
    if len(text) < 260 and AS_FILE.fullmatch(text) and not re.search(rf"(?i){_R} (?:on|about|into)\b", text):
        return await w.as_file()
    if START.fullmatch(text) and not NOT_START.search(text) or REPORT_ON.fullmatch(text) and not NOT_START.search(text) and not re.search(r"(?i)\b(?:evening|weekly|status|bug|mission|sales|lab|weather)\b[^.]{0,8}report", text):
        return await w.start(text, channel, gate)
    if len(text) < 260 and (ABOUT_IT.fullmatch(text) or w.hot() and LOOSE.fullmatch(text)):
        return await w.story(text, channel)
    return ""


def build(core) -> list[Tool]:
    core.work = Work(core)
    return []
