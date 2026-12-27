"""Contacts, typing what is said, what was copied before, and finding a file by what is written in it. All of it stays on the laptop."""
from __future__ import annotations

import asyncio
import ctypes
import logging
import os
import re
import time
from collections import deque
from pathlib import Path

from .actions import Context, Risk, Tool
from .hands import closed
from .security import redact
from .tools_pc import PathGuard, _windows

log = logging.getLogger("shadow.handy")
_LEAD = r"\W*(?:(?:hey|ok|okay|shadow|please|pls|can you|could you|will you|now|just)\b\W*)*"
_TAIL = r"(?:\W+(?:please|pls|now|rn|for me|yaar|bro|shadow))*\W*"

# -- contacts ----------------------------------------------------------------------
PHONE, MAIL = r"(?P<phone>\+?\d(?:[\s-]?\d){9,14})", r"(?P<mail>[\w.+-]+@[\w-]+\.[\w.]+)"
_N = r"(?P<n>[^\W\d][\w .]{1,30}?)"
SAVE = [re.compile(rf"(?i){_LEAD}{p}{_TAIL}") for p in (
    rf"(?:save|add|store|note|remember|change|update)?(?: that)?\s*(?:the )?(?:contact )?{_N}(?:'?s)? (?:new )?(?:phone |mobile |contact |whats ?app )?(?:number|phone|mobile|contact|no\.?)(?: is| to|:| =)?\s*{PHONE}",
    rf"(?:save|add|store|create|new) (?:a )?(?:new )?contact:?,? {_N}[\s,:-]+{PHONE}", rf"(?:save|store|add) {PHONE} (?:as|for) {_N}",
    rf"(?:save|add|store|note|remember)?(?: that)?\s*{_N}(?:'?s)? (?:e-?mail|mail)(?: id| address)?(?: is| to|:| =)?\s*{MAIL}")]
ALL = re.compile(rf"(?i){_LEAD}(?:show|open|list|see|read)?(?: me)?(?: all)?(?: my| the)? ?contacts?(?: list)?{_TAIL}")
WHOSE = re.compile(rf"(?i){_LEAD}(?:what(?:'?s| is)|show(?: me)?|give me|send(?: me)?|tell me|do you (?:have|know)|find)\s+{_N}(?:'?s)? (?:phone |mobile |contact )?(?:number|phone|mobile|contact|e-?mail(?: id| address)?){_TAIL}")
FORGET = re.compile(rf"(?i){_LEAD}(?:delete|remove|forget) (?:the )?(?:contact (?:of )?{_N}|{_N.replace('?P<n>', '?P<n2>')}(?:'?s)? (?:phone |contact )?(?:number|contact)){_TAIL}")
CALL = re.compile(rf"(?i){_LEAD}(?P<v>call|dial|phone|ring)(?: up)? (?:my )?{_N}{_TAIL}")
NOBODY = re.compile(r"(?i)^(?:me|you|it|off|of|him|her|them|this|that|a|an|the|back|out|for|in|on|yourself|someone|us|everyone)\b")
WRITE = re.compile(r"(?is)\W*(?:(?:hey|ok|okay|shadow|please|pls|can you|could you)\b\W*)*(?:(?P<to>message|text|msg|tell|ping|whats ?app)\s+(?:my )?(?P<rest>.+)|(?:send|say|text|message)\s+(?P<msg>.+?)\s+to\s+(?:my )?(?P<who>[\w .]{2,30}?)\W*)")


class Contacts:
    def __init__(self, core) -> None:
        self.core, self.db = core, core.db

    def all(self) -> dict:
        return self.db.kv_get("contacts", {}) or {}

    @staticmethod
    def neat(phone: str) -> str:
        n = re.sub(r"[^\d+]", "", phone)
        return f"+91 {n[-10:]}" if len(n.lstrip("+0")) == 10 and not n.startswith("+") else n

    def find(self, name: str) -> dict | None:
        want, have = re.sub(r"(?i)^my |'s$", "", " ".join(name.lower().split())), self.all()
        return have.get(want) or next((c for k, c in have.items() if want and want in k.split()), None)

    def save(self, name: str, phone: str = "", mail: str = "") -> str:
        name = re.sub(r"(?i)^my |'s$", "", " ".join(name.split())).strip(" .")
        if phone and not 10 <= len(re.sub(r"\D", "", phone)) <= 15:
            raise ValueError("a phone number has 10 to 15 digits")
        old = self.find(name) if self.all().get(name.lower()) else None
        one = {"name": (old or {}).get("name") or (name.title() if name.islower() else name), "phone": self.neat(phone) if phone else (old or {}).get("phone", ""), "mail": mail or (old or {}).get("mail", "")}
        self.db.kv_set("contacts", {**self.all(), name.lower(): one})
        before = f" It was {old['phone']}." if old and phone and old["phone"] and old["phone"] != one["phone"] else ""
        return f"Saved: {self.line(one)}.{before}"

    @staticmethod
    def line(c: dict) -> str:
        return ", ".join(x for x in (c["name"], c["phone"], c["mail"]) if x)

    def drop(self, name: str) -> str:
        have = self.all()
        key = next((k for k, c in have.items() if c is self.find(name) or c == self.find(name)), None) if self.find(name) else None
        if not key:
            return f"There's no contact called {name}."
        gone = have.pop(key)
        self.db.kv_set("contacts", have)
        return f"Deleted: {self.line(gone)}."

    async def direct(self, text: str, channel: str) -> str:
        for pattern in SAVE if len(text) < 160 else ():
            if m := pattern.fullmatch(text):
                got = m.groupdict()
                return self.save(got["n"], got.get("phone") or "", got.get("mail") or "")
        if ALL.fullmatch(text):
            rows = sorted(self.all().values(), key=lambda c: c["name"].lower())
            if channel == "voice":
                return f"You have {len(rows)} contacts: {', '.join(c['name'] for c in rows[:12])}." if rows else "You have no contacts yet."
            return "Your contacts:\n" + "\n".join(f"- {self.line(c)}" for c in rows) if rows else "You have no contacts yet. Tell me like: Ravi's number is 98765 43210"
        if (m := FORGET.fullmatch(text)) and self.find(m["n"] or m["n2"]):
            return self.drop(m["n"] or m["n2"])
        if m := WHOSE.fullmatch(text):
            if c := self.find(m["n"]):
                return f"{self.line(c)}."
            return "" if NOBODY.match(m["n"]) or re.search(r"(?i)\b(?:my|your|serial|roll|model|order|phone)\b", m["n"]) else f"I don't have that for {m['n']}. Tell me like: {m['n']}'s number is 98765 43210"
        if len(text) < 60 and (m := CALL.fullmatch(text)):
            c = self.find(m["n"])
            if not c or not c["phone"]:
                return "" if not c and (NOBODY.match(m["n"]) or m["v"].lower() not in ("call", "dial") or len(m["n"].split()) > 2) else f"I don't have {m['n']}'s number yet. Tell me like: {m['n']}'s number is 98765 43210"
            if channel == "telegram":
                return f"Tap to call {c['name']}: {c['phone'].replace(' ', '')}"
            from .gym import to_phone
            try:
                await to_phone(self.core, f"Tap to call {c['name']}: {c['phone'].replace(' ', '')}")
            except Exception as exc:
                log.warning("the number did not reach the phone: %s", exc)
                return f"I can't place calls from the laptop, and your Telegram didn't answer. The number is {c['phone']}."
            return f"I can't call from the laptop itself, so {c['name']}'s number is on your Telegram. One tap there calls."
        if len(text) < 1500 and self.all() and (m := WRITE.fullmatch(text)) and not re.search(r"(?i)\b(?:telegram|gmail|e-?mail|instagram|insta|sms)\b", text):
            who, words = (self.find(m["who"]), m["msg"]) if m["who"] else (None, "")
            for n in (3, 2, 1) if m["rest"] else ():
                bits = m["rest"].split(None, n)
                if len(bits) > n and (who := self.find(" ".join(bits[:n]).strip(" ,:"))):
                    words = re.sub(r"(?i)^(?:(?:on|in|over|via) whats ?app\b\W*)?(?:(?:that|saying)\b\s*|[:,]\s*)?", "", bits[n])
                    break
            if who and words.strip(" .") and not re.fullmatch(r"(?i)(?:it|this|that|(?:this|that|the|my|last) \w+)", words.strip(" .")):
                from . import courier
                return await courier.direct(self.core, f"message {who['name']} on whatsapp saying {words.strip()}", channel)
        return ""


# -- typing what is said -------------------------------------------------------------
TYPE_ON = re.compile(rf"(?i){_LEAD}(?:(?:start|begin|turn on|open|enable) (?:the )?(?:voice )?(?:typing|dictation|dictating)(?: mode)?(?: what i (?:say|speak|tell you))?|(?:voice typing|dictation)(?: mode)?(?: on)?|(?:type|write) (?:whatever|what|everything|anything) (?:i|i'?ll|i will) (?:say|speak|tell you|tell|ask)(?: (?:from now(?: on)?|there|over there|here|in (?:that|there|it)|in (?:the )?chat ?gpt))*|i(?:'?ll| will) (?:speak|talk|dictate),? (?:and )?you type){_TAIL}")
TYPE_OFF = re.compile(rf"(?i){_LEAD}(?:(?:stop|end|finish|exit|quit|turn off) (?:the )?(?:voice )?(?:typing|dictation|dictating|writing)(?: mode)?|(?:voice typing|dictation) off|done typing|that'?s all){_TAIL}")
UNDO = re.compile(r"(?i)\W*(?:scratch that|delete that|undo that|remove that|no,? delete (?:it|that))\W*")
CLEAR_TYPE = re.compile(rf"(?i){_LEAD}(?:delete|clear|remove|erase) (?:this|that|it|all|everything|all of (?:it|that|this)|the (?:text|message|box))(?: (?:and|then|,)?\s*(?P<more>.*\b(?:type|write|tell you)\b.*))?{_TAIL}")
SEND_TYPE = re.compile(rf"(?i){_LEAD}(?:(?:and |now |okay |ok )*(?:send|submit|ask)(?: (?:it|this|that))?(?: (?:to )?(?:him|chat ?gpt|gemini))?|(?:press|hit|click)(?: on)? (?:enter|send)){_TAIL}")
NOT_BUT = re.compile(r"(?i)\W*(?:no\W+)?(?:it'?s|its|it is|i said|that'?s) not (?P<bad>[\w' ]{2,30}?)\W+(?:it'?s|its|it is|but|i said) (?P<good>[\w' ]{2,30}?)(?:\W+(?P<spelt>(?:\w[\s-]+){2,}\w))?\W*")
TYPE_THIS = re.compile(rf"(?i){_LEAD}(?:type|write|send|put) (?:this|that|it)(?: (?:and|then) send(?: it)?)? (?:to|in|into|on) (?:the )?chat ?gpt{_TAIL}")
AIS = re.compile(r"(?i)\b(?:chat ?gpt|gemini)\b")  # nobody but an AI reads what is sent there
LINES = re.compile(r"(?i)[\s,.]*\b(new paragraph|next paragraph|new line|next line)\b[\s,.]*")


class Dictation:
    def __init__(self, core) -> None:
        self.core, self.window, self.at, self.last, self.text = core, 0, 0.0, 0, ""

    @property
    def on(self) -> bool:
        return bool(self.window) and time.time() - self.at < 90

    def _why_not(self, program: str, title: str) -> str:
        if program == "claude":
            return "I never type inside Claude, that one stays yours."
        if closed(program, title):
            return "I don't type in that window: terminals, password and money pages stay yours."
        thing = self.core.hands.focus()
        return "That's a password field, so that one is yours." if thing and thing.secret else ""

    async def start(self) -> str:
        handle, program, title = await asyncio.to_thread(self.core.hands.front)
        if not handle:
            return "The laptop is locked, so I can't type."
        if title in ("SHADOW", "Program Manager", ""):  # they just had something opened in the browser
            from .tools_pc import browser_to_front
            if self.core.db.one("SELECT 1 FROM actions WHERE agent='core' AND tool='open_website' AND status='done' AND created>?", time.time() - 300) and await asyncio.to_thread(browser_to_front, self.core):
                handle, program, title = await asyncio.to_thread(self.core.hands.front)
        if title in ("SHADOW", "Program Manager", ""):
            return "My own window is in front. Click where the words should go, then say start typing."
        if why := await asyncio.to_thread(self._why_not, program, title):
            return why
        await self._into(handle, title)
        self.window, self.at, self.last, self.text = handle, time.time(), 0, ""
        return f"Okay, talk and I type in {title.split(' - ')[-1][:40] or program}. Say {'send it, ' if AIS.search(title) else ''}scratch that, or stop typing."

    async def _into(self, handle: int, title: str) -> None:
        """The message box of ChatGPT or Gemini gets the cursor; anywhere else it stays where the owner put it."""
        if (ai := AIS.search(title)) and getattr(self.core, "courier", None):
            box = await self.core.courier._composer(handle, "gemini" if "gem" in ai[0].lower() else "chatgpt")
            if box:
                await asyncio.to_thread(self.core.hands.click, handle, box.middle)
                await asyncio.sleep(0.2)

    async def clear(self) -> None:
        await asyncio.to_thread(self.core.hands.press, 0x11, 0x41)
        await asyncio.to_thread(self.core.hands.press, 0x08)
        self.last, self.text = 0, ""

    def stop(self) -> str:
        was, self.window = self.on, 0
        return "Stopped typing." if was else "I wasn't typing."

    async def heard(self, text: str) -> str:
        """One spoken sentence. Silence means it was typed."""
        if TYPE_OFF.fullmatch(text):
            return self.stop()
        handle, program, title = await asyncio.to_thread(self.core.hands.front)
        if handle != self.window:
            self.window = 0
            return "You switched to another window, so I stopped typing. Say start typing to go on there."
        if why := await asyncio.to_thread(self._why_not, program, title):
            self.window = 0
            return why + " I stopped typing."
        self.at = time.time()
        if UNDO.fullmatch(text):
            for _ in range(self.last):
                await asyncio.to_thread(self.core.hands.press, 0x08)
            self.last, self.text = 0, ""
            return ""
        if AIS.search(title) and SEND_TYPE.fullmatch(text):
            await asyncio.to_thread(self.core.hands.press, 0x0D)
            self.last, self.text = 0, ""
            return "Sent. Tell me the next one, or say stop typing."
        if AIS.search(title) and (m := CLEAR_TYPE.fullmatch(text)):
            await self.clear()
            return "Cleared. Go on."
        if self.text and (m := NOT_BUT.fullmatch(text)):  # "It's not Kabeer, it's Kabir, K-A-B-I-R"
            good = re.sub(r"[\s-]", "", m["spelt"]).capitalize() if m["spelt"] else m["good"].strip()
            import difflib
            key = lambda w: re.sub(r"\W", "", w).lower()
            found = re.findall(r"[\w'’-]+", self.text)
            near = max(found, key=lambda w: difflib.SequenceMatcher(None, key(w), key(m["bad"])).ratio(), default="") if " " not in m["bad"].strip() else m["bad"].strip()
            if near and near.lower() in self.text.lower() and difflib.SequenceMatcher(None, key(near), key(m["bad"])).ratio() >= 0.6:
                right = re.sub(re.escape(near), lambda _: good, self.text, flags=re.I)
                for _ in range(self.last):
                    await asyncio.to_thread(self.core.hands.press, 0x08)
                await asyncio.to_thread(self.core.hands.write, right)
                self.last, self.text = len(right), right
                return f"Fixed, {good}."
        typed = 0
        parts = LINES.split(text.strip())
        for i, part in enumerate(parts):
            if i % 2:
                for _ in range(2 if "paragraph" in part.lower() else 1):  # with Shift, so no chat is ever sent by it
                    await asyncio.to_thread(self.core.hands.press, 0x10, 0x0D)
                    typed += 1
            elif part:
                line = part + ("" if i + 1 < len(parts) else " ")
                await asyncio.to_thread(self.core.hands.write, line)
                typed += len(line)
        self.last, self.text = typed, "" if len(parts) > 1 else text.strip() + " "
        return ""


# -- what was copied before -----------------------------------------------------------
CLIPS = re.compile(rf"(?i){_LEAD}(?:(?:show|see|read|check|give)(?: me)? (?:my |the )?(?:clipboard|copy|copied)(?: history| list| texts?| things)?|(?:my |the )?clipboard(?: history| list)?|what (?:all )?(?:did|have) i cop(?:y|ied)(?: today| before| earlier| last| recently)?){_TAIL}")
COPY = re.compile(rf"(?i){_LEAD}copy (?:(?:number|no\.?|item) ?(?P<n>\d+)|(?:the )?(?P<w>first|second|third|fourth|fifth|last)(?: one)?)(?: again| back)?{_TAIL}")
CLEAR = re.compile(rf"(?i){_LEAD}(?:clear|empty|delete|forget) (?:my |the )?(?:clipboard(?: history)?|copy history|copied (?:things|texts)){_TAIL}")
CLIP_SWITCH = re.compile(rf"(?i){_LEAD}(?:(?P<a>turn on|turn off|start|stop) )?(?:my |the )?(?:clipboard history|saving what i copy|remembering what i copy)(?: (?P<b>on|off))?{_TAIL}")
NTH = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5}


def secret(text: str) -> bool:
    """A password, code or key somebody copied. Better one text too few than one of those."""
    t = text.strip()
    if redact(t) != t or re.fullmatch(r"\d[\d\s-]{2,18}", t):
        return True
    kinds = sum(bool(re.search(p, t)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^\w\s]"))
    return 6 <= len(t) <= 200 and not re.search(r"\s", t) and kinds >= 3 and not re.match(r"(?i)https?://|www\.|[a-z]:\\|[\w.+-]+@[\w-]+\.\w+$", t)


class Clips:
    def __init__(self, core) -> None:
        self.core, self.kept, self.shown = core, deque(maxlen=30), []  # in memory only, gone when she stops

    def add(self, text: str) -> bool:
        text = text.strip()[:20_000]
        if not text or secret(text):
            return False
        for old in [c for c in self.kept if c[1] == text]:
            self.kept.remove(old)
        self.kept.appendleft((time.time(), text))
        return True

    async def watch(self) -> None:
        user = ctypes.windll.user32
        private = [user.RegisterClipboardFormatW(n) for n in ("ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory", "Clipboard Viewer Ignore")]  # what password managers mark
        seen = user.GetClipboardSequenceNumber()
        while True:
            await asyncio.sleep(2)
            now = user.GetClipboardSequenceNumber()
            if now == seen:
                continue
            seen = now
            if self.core.db.kv_get("clips_off", False) or self.core.principal != "owner" or self.core.engine.locked or any(user.IsClipboardFormatAvailable(f) for f in private) or not user.IsClipboardFormatAvailable(13):
                continue
            try:
                self.add(await asyncio.to_thread(self.core.courier.clipboard.text))
            except (OSError, RuntimeError):
                pass

    def text(self, short: bool = False) -> str:
        self.shown = [t for _, t in self.kept]
        if not self.shown:
            return "Nothing copied since I started, or it looked like a password, which I never keep."
        line = lambda t: " ".join(t.split())[:60 if short else 160]
        rows = [f"{i}. {line(t)}" for i, t in enumerate(self.shown[:4 if short else 15], 1)]
        return "What you copied, newest first:\n" + "\n".join(rows) + ("" if short else "\nSay copy number 2 to have it back.")

    async def direct(self, text: str, channel: str) -> str:
        if CLIPS.fullmatch(text):
            return self.text(channel == "voice")
        if (m := COPY.fullmatch(text)) and self.kept:
            rows = self.shown or [t for _, t in self.kept]
            n = int(m["n"]) if m["n"] else len(rows) if m["w"].lower() == "last" else NTH[m["w"].lower()]
            if not 1 <= n <= len(rows):
                return f"I have {len(rows)} of them."
            await asyncio.to_thread(self.core.courier.clipboard.put_text, rows[n - 1])
            return "Copied again, just paste it."
        if CLEAR.fullmatch(text):
            self.kept.clear()
            self.shown = []
            return "Forgotten, everything you copied."
        if (m := CLIP_SWITCH.fullmatch(text)) and (m["a"] or m["b"]):
            off = (m["a"] or "").lower() in ("turn off", "stop") or (m["b"] or "").lower() == "off"
            self.core.db.kv_set("clips_off", off)
            if off:
                self.kept.clear()
            return "Okay, I no longer keep what you copy." if off else "Okay, I keep the last 30 texts you copy, only until I restart, never passwords."
        return ""


# -- a file by what is written in it -----------------------------------------------------
_KIND = r"(?:files?|pdfs?|documents?|docs?|ppts?|slides?|presentations?|excels?|sheets?|notes files?|word files?)"
FIND = [re.compile(rf"(?i){_LEAD}{p}{_TAIL}") for p in (
    rf"(?:find|search|locate|look for|show|get|which|what|where(?:'?s| is))\b(?: me)?(?: my| the| a| any| that| all| for)*\s+{_KIND}(?: (?:is it|on my laptop|in my laptop|of mine))?\s+(?:(?:that|which|where|who)\s+)?(?:about|says?|saying|mentions?|mentioning|has|have|contains?|containing|with|talks? about|talking about|i wrote(?: about)?|is about)\s+(?:the words? |the text )?(?P<q>.{{3,100}}?)",
    rf"(?:search|look) (?:inside|in|through) (?:all )?(?:my |the )?{_KIND} for (?P<q>.{{3,100}}?)", rf"(?:in )?which {_KIND} (?:did i write|have i written)(?: about)? (?P<q>.{{3,100}}?)")]
PICK = re.compile(rf"(?i){_LEAD}(?P<do>open|send(?: me)?|show)(?: me)? (?:(?:the )?(?:number|no\.?|file)? ?(?P<n>\d)|the (?P<w>first|second|third|fourth|fifth)(?: one| file)?){_TAIL}")
ALLOW = re.compile(rf"(?i){_LEAD}(?:allow|let me use|you (?:can|may) (?:use|see|look in(?:to)?))(?: the| my)*(?: folder)? (?P<f>desktop|documents|downloads|pictures|movies|videos|music)(?: folder)?{_TAIL}")
STOP = {"the", "and", "for", "with", "about", "that", "this", "from", "was", "are", "has", "have", "file", "files", "word", "words", "some", "something", "written"}
PLAIN = {".txt", ".md", ".csv", ".json", ".html", ".htm", ".py", ".js", ".ts", ".java", ".c", ".cpp", ".h", ".css", ".xml", ".yaml", ".yml", ".log", ".tex", ".ipynb", ".sql", ".srt", ".rtf"}
PAPERS = {".pdf", ".docx", ".xlsx", ".xlsm", ".pptx"}


def rate(text: str, query: str) -> tuple[float, str]:
    """(how well it fits, the passage). Nothing when too few of the words are in it."""
    low, words = text.lower(), [w for w in dict.fromkeys(re.findall(r"\w{2,}", query.lower())) if w not in STOP] or query.lower().split()
    if (at := low.find(" ".join(query.lower().split()))) >= 0:
        return 10, " ".join(text[max(0, at - 60):at + 140].split())
    there = [w for w in words if w in low]
    if len(there) < (len(words) if len(words) <= 2 else .6 * len(words)):
        return 0, ""
    spots = [m.start() for w in there for m in list(re.finditer(re.escape(w), low))[:40]]
    best = max(spots, key=lambda s: sum(w in low[max(0, s - 40):s + 260] for w in there))
    near = sum(w in low[max(0, best - 40):best + 260] for w in there)
    return len(there) / len(words) + near / len(words), " ".join(text[max(0, best - 40):best + 160].split())


class Finder:
    def __init__(self, core) -> None:
        self.core, self.guard, self.known, self.found = core, PathGuard(core.settings), {}, (0.0, [])

    async def _read(self, path: Path) -> str:
        info = path.stat()
        key = (str(path), info.st_mtime)
        if key not in self.known:
            try:
                if path.suffix.lower() in PAPERS:
                    text = (await self.core.inbox.read(path, look=False))[0]
                else:
                    text = (await asyncio.to_thread(path.read_bytes))[:600_000].decode("utf-8", "replace")
            except Exception:
                text = ""  # damaged or protected: it only cannot be searched
            if sum(map(len, self.known.values())) > 25_000_000:
                self.known.clear()
            self.known[key] = text[:300_000]
        return self.known[key]

    async def search(self, query: str, limit: float = 40) -> str:
        if not self.core.settings.get("authorised_folders", []):
            return "I may not look in any folder yet. Tell me: allow the folder Documents."

        def collect() -> list[tuple[float, Path]]:
            rows = []
            for here, _, files in self.guard.walk(8):
                for name in files:
                    path = here / name
                    if path.suffix.lower() not in PLAIN | PAPERS or name.startswith("~$"):
                        continue
                    try:
                        self.guard.check(str(path))
                        info = path.stat()
                    except (OSError, PermissionError):
                        continue
                    if 0 < info.st_size < (15_000_000 if path.suffix.lower() in PAPERS else 600_000):
                        rows.append((info.st_mtime, path))
            return sorted(rows, reverse=True)
        files, hits, end, read = await asyncio.to_thread(collect), [], time.monotonic() + limit, 0
        queue = iter(files)

        async def worker() -> None:
            nonlocal read
            for _, path in queue:
                if time.monotonic() > end:
                    return
                try:
                    text = await self._read(path)
                except OSError:
                    continue
                read += 1
                score, passage = await asyncio.to_thread(rate, f"{path.stem}\n{text}", query)
                if score:
                    hits.append((score, path, passage))
        await asyncio.gather(*(worker() for _ in range(3)))
        hits.sort(key=lambda h: h[0], reverse=True)
        self.found = (time.time(), [str(p) for _, p, _ in hits[:5]])
        rest = f" I read {read} of {len(files)} files, newest first; ask again and I go on." if read < len(files) else f" I read all {read} files I may see."
        if not hits:
            return f"No file mentions \"{query}\".{rest} Scanned pages without text can't be searched."
        return "\n".join(f"{i}. {p.name} ({p.parent})\n   \"{t[:200]}\"" for i, (_, p, t) in enumerate(hits[:5], 1)) + f"\n{rest.strip()} Say open number 1, or send me number 1."

    async def direct(self, text: str, channel: str, gate=None) -> tuple[str, bool]:
        if (m := PICK.fullmatch(text)) and time.time() - self.found[0] < 900 and self.found[1]:
            n = int(m["n"]) if m["n"] else NTH[m["w"].lower()]
            if not 1 <= n <= len(self.found[1]):
                return f"There are {len(self.found[1])}.", False
            path = self.guard.check(self.found[1][n - 1])
            if m["do"].lower().startswith("send"):
                out = await self.core.engine.request("send_file", {"path": str(path)}, Context("core", "owner", channel, said=text))
                return ("It's on your phone." if out.status == "done" else "That didn't work: " + re.sub(r"^\w+(?:Error|Denied): ", "", out.text)), False
            if path.suffix.lower() not in PAPERS | {".txt", ".md", ".csv", ".log", ".rtf"}:
                return "I only open documents and texts by myself; that one could run something.", False
            await asyncio.to_thread(os.startfile, str(path))
            await asyncio.sleep(3)
            up = any(path.stem.lower() in t.lower() for _, t in await asyncio.to_thread(_windows))
            return (f"{path.name} is open." if up else f"I told Windows to open {path.name}, but I don't see its window yet."), False
        if m := ALLOW.fullmatch(text):
            out = await self.core.engine.request("allow_folder", {"path": m["f"].lower()}, Context("core", "owner", channel, said=text))
            return (out.text if out.status == "done" else f"This opens your {m['f'].capitalize()} folder to me, so it needs your yes and your PIN: the request is in the Approval Centre." if out.status == "waiting" else "That didn't work: " + re.sub(r"^\w+(?:Error|Denied): ", "", out.text)), False
        if len(text) < 200 and not re.search(r"(?i)\b(?:google|internet|web|online|drive|github|gmail|mails?)\b", text):
            for pattern in FIND:
                if m := pattern.fullmatch(text):
                    if gate:
                        await gate("search_files")
                    told = await self.search(m["q"].strip(" \"'“”.?!"))
                    if channel == "voice":
                        found = [Path(p).name for p in self.found[1]]
                        told = f"I found {len(found)}: {', '.join(found[:3])}. Say open number one." if found else told
                    return told, True
        return "", False


async def direct(core, text: str, channel: str, gate=None) -> tuple[str, str, bool] | None:
    """(answer, what the history keeps of it, came from outside)."""
    if told := await core.contacts.direct(text, channel):
        return told, told, False
    if TYPE_ON.fullmatch(text):
        told = "That works by voice at the laptop: say hey Shadow, start typing." if channel != "voice" else await core.dictation.start()
        return told, told, False
    if TYPE_THIS.fullmatch(text):
        rows = core.db.all("SELECT content FROM messages WHERE role='user' AND principal='owner' AND ts>? ORDER BY id DESC LIMIT 1", time.time() - 600)
        if rows and len(rows[0]["content"]) > 3:
            from . import courier
            told = await courier.direct(core, f"ask chatgpt {rows[0]['content']}", channel)
            return told, told, True
    if channel == "voice" and (m := CLEAR_TYPE.fullmatch(text)) and m["more"]:  # "delete this, I'll tell you something else, you type it over there"
        handle, _, title = await asyncio.to_thread(core.hands.front)
        if handle and AIS.search(title):
            told = await core.dictation.start()
            if core.dictation.on:
                await core.dictation.clear()
                told = "Cleared. Tell me, and I type it. Say send it when it's right."
            return told, told, False
    if TYPE_OFF.fullmatch(text) and core.dictation.on:
        told = core.dictation.stop()
        return told, told, False
    if told := await core.clips.direct(text, channel):
        return told, told if len(told) < 90 else "(I showed the list of what was copied.)", False
    told, outside = await core.finder.direct(text, channel, gate)
    return (told, told, outside) if told else None


def build(core) -> list[Tool]:
    core.contacts, core.dictation, core.clips, core.finder = Contacts(core), Dictation(core), Clips(core), Finder(core)
    S = {"type": "string"}

    def contact(a, ctx):
        c = core.contacts
        if a["do"] == "save":
            return c.save(a["name"], a.get("phone", ""), a.get("email", ""))
        found = c.find(a["name"])
        return c.line(found) if found else f"No contact called {a['name']} is saved."

    async def inside(a, ctx):
        return await core.finder.search(a["query"], 35)
    return [Tool("contact", "Find or save a person's phone number or email in the owner's contacts", contact, {"do": {**S, "enum": ["find", "save"]}, "name": S, "phone": S, "email": S}, ("do", "name"), Risk.LOW, taint_safe=False, private=True),
            Tool("search_inside_files", "Find files on the laptop by what is written in them, also PDF, Word, Excel and PowerPoint", inside, {"query": S}, ("query",), private=True, untrusted=True, timeout=70)]
