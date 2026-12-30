"""What the owner orders in plain words and expects to happen at once: a song, a reminder at another time, something for when they are back.

Also the rule for approvals: an order in the owner's own words is the approval. SHADOW asks when it wants to do something by itself.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import aiohttp

from . import watchtime, winaudio
from .actions import Context, Risk, Tool

_LEAD = r"\W*(?:(?:hey |ok(?:ay)? )?shadow\W+)?(?:(?:please|pls|can you|could you|now|just|and|so|okay|ok|yaar|bro)\W+)*"

# -- when an order is the approval ---------------------------------------------
# Big sites: an address there carries at most a search to the site itself, never something private to a stranger.
KNOWN = {"youtube.com", "youtu.be", "google.com", "google.co.in", "bing.com", "duckduckgo.com", "wikipedia.org", "spotify.com", "jiosaavn.com", "gaana.com", "netflix.com", "primevideo.com", "hotstar.com",
         "amazon.in", "amazon.com", "flipkart.com", "myntra.com", "swiggy.com", "zomato.com", "github.com", "stackoverflow.com", "linkedin.com", "instagram.com", "imdb.com", "geeksforgeeks.org", "leetcode.com"}
DO = {"sleep": r"sleep|sula|so ja", "hibernate": r"hibernat", "signout": r"(?:sign|log) ?(?:me )?(?:out|off)", "shutdown": r"shut|power off|(?:turn|switch) (?:it |my |the |laptop |pc |computer )*off|band", "restart": r"restart|reboot"}


def known(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return len(url) < 300 and any(host == k or host.endswith("." + k) for k in KNOWN)


def _has(said: str, words: str) -> bool:
    """The very words, in the same order, in what the owner wrote."""
    flat = lambda t: " ".join(re.findall(r"\w+", t.lower()))
    return bool(flat(words)) and f" {flat(words)} " in f" {flat(said)} "


def _power(a, ctx) -> bool:
    if re.search(r"(?i)\b(?:don'?t|do not|never|mat|if|when|how|why|should|did|was)\b", ctx.said) or ctx.channel == "voice" and not ctx.sure:
        return False
    return bool(re.search(rf"(?i)\b(?:{DO.get(a['do'], '$^')})", ctx.said))


def _move(a, ctx) -> bool:
    return bool(re.search(r"(?i)\b(?:move|rename|shift|put)\b", ctx.said)) and _has(ctx.said, Path(a["path"]).stem) and not Path(a["to"]).exists()


def _bin(a, ctx) -> bool:
    path = Path(a["path"])
    return bool(re.search(r"(?i)\b(?:delete|remove|trash|bin)\b", ctx.said)) and len(path.stem) > 2 and _has(ctx.said, path.stem) and path.is_file()


def _stop(a, ctx) -> bool:
    return bool(re.search(r"(?i)\b(?:stop|kill|close|end|quit)\b", ctx.said)) and _has(ctx.said, re.sub(r"(?i)\.exe$", "", a["name"]))


def _event(a, ctx) -> bool:
    return bool(re.search(r"(?i)\b(?:add|create|schedule|put|set|make|book|calendar|event|meeting)\b", ctx.said))


def _send(a, ctx) -> bool:
    """Only when person, words and file are exactly those of the order. Anything a model worded, or a name that only sounds alike, is still shown first."""
    from .courier import parse
    if not (job := parse(ctx.said)) or job["app"] != a["app"] or job["text"] != a.get("text", "") or bool(job["file"]) != bool(a.get("file")):
        return False
    first = re.findall(r"\w+", a.get("to") or "")
    return a["app"] == "chatgpt" or ctx.channel != "voice" and (bool(first) and _has(job["to"], first[0]))


OWN = {"power": _power, "move_file": _move, "delete_file": _bin, "stop_process": _stop, "calendar_create": _event, "app_send": _send}


def own(tool: str, args: dict, ctx: Context) -> bool:
    """Did the owner just order exactly this? Then asking again would only be a nuisance."""
    rule = OWN.get(tool)
    if not rule or ctx.agent != "core" or ctx.principal != "owner" or ctx.fed or ctx.task_id or not ctx.said or ctx.channel not in ("telegram", "desktop", "voice"):
        return False
    try:
        return rule(args, ctx)
    except (KeyError, TypeError, ValueError, OSError):
        return False


# -- songs -----------------------------------------------------------------------
_VOL = r"(?:\W*(?:on|at|in|with|and|ka|pe)?\s*(?:(?P<full>full|max(?:imum)?|highest)(?: volume| sound)?|(?:volume |vol )?(?:at |to )?(?P<n>\d{1,3}) ?(?:%|percent)?(?: volume)?))"
PLAY = re.compile(rf"(?i)(?:^|\b)(?:(?:open|launch) (?:youtube|yt|chrome)\W+(?:(?:and|n|then)\W+)?)?(?:continue |start |keep )?play(?:ing)?\s+(?P<w>.+?)(?:\s+(?:on|in|from) (?:youtube|yt|chrome|my laptop|the laptop))?(?:\s+{_VOL})?(?:\s+(?:on|in) (?:youtube|yt|my laptop))?(?:\s+(?:please|pls|now|for me|yaar|bro|again))*\W*$")
CHALA = re.compile(rf"(?i){_LEAD}(?P<w>.+?) (?:wala |vala )?(?:gaana|gana|song) (?:chala|laga|baja|play kar)\w*(?: (?:do|de|dena|na))*(?:\s+{_VOL.replace('?P<full>', '?P<full2>').replace('?P<n>', '?P<n2>')})?\W*")
NOT_SONG = re.compile(r"(?i)\?|\b(?:remind|when|after|once|until|till|at \d{1,2} ?(?:am|pm|:)|don'?t|not|how|why|who|did|was|were|with me|games?|chess|cricket|playlists?|lectures?|movies?|trailers?|episodes?|spotify|something|some|anything|songs|mood|random|videos?|quiz|role|jab)\b")
SAME = re.compile(r"(?i)(?:it|that|this|the|my|same|again|fav(?:ou?rite)?|last|one|song|track|gaana|music| )+")


# "Play my workout playlist", "play some songs in the background": many songs, not one of that name.
MIX = re.compile(r"(?i)\bplay (?:me )?(?:(?P<mine>my|the|that|our) )?(?:(?P<k>(?:[\w-]+ ){0,4}?)playlist|(?:some |any |a few |random )?(?P<k2>(?:[\w-]+ ){0,3}?)(?:songs|music|gaane))\b(?P<rest>.*)$")
NOT_MIX = re.compile(r"(?i)\?|https?:|\b(?:remind|when|after|once|until|till|don'?t|not|stop|make|create|how|why|did|was|were|spotify|link|send|share|if|jab)\b")
LANGS = ("hindi", "telugu", "tamil", "punjabi", "english", "malayalam", "kannada", "marathi", "bengali", "urdu", "korean", "spanish")


class Songs:
    def __init__(self, core) -> None:
        self.core = core

    def parse(self, text: str) -> tuple[str, int | None] | None:
        """(song, volume). An empty song means the one from before."""
        text = re.sub(r"(?i)\b(song|track|music) (?:from|of|in) (?:the )?(?:(?:movie|film) )?([\w ]{2,30}?)(?: (?:movie|film))?(?=\W*$|\s+(?:on|at|in|with)\b)", r"\1 \2", text)  # "Hangover song from DC movie"
        if len(text) > 220 or NOT_SONG.search(text) or GAME.search(text) and not re.search(r"(?i)\b(?:song|music|video|track|gaana)\b", text):
            return None
        if m := CHALA.fullmatch(text):
            full, n = m["full2"], m["n2"]
        elif m := PLAY.search(text):
            full, n = m["full"], m["n"]
        else:
            return None
        what = re.sub(r"(?i)^(?:the |a |my )?(?:song|track) (?:called |named )?|^(?:the|a) ", "", m["w"].strip(" .,!\"'“”"))
        if SAME.fullmatch(what):
            if not self.last():
                return None
            what = ""
        elif not re.search(r"\w{2}", what) or re.fullmatch(r"(?i)(?:next|previous|pause|store|button|back)", what):
            return None
        return what, 100 if full else min(100, int(n)) if n else None

    def mix(self, text: str) -> tuple[str, int | None] | None:
        """(kind, volume) when many songs are meant; a kind that begins with "my" is a playlist they already have."""
        if len(text) > 220 or NOT_MIX.search(text) or not (m := MIX.search(text)):
            return None
        kind = " ".join(w for w in (m["k"] or m["k2"] or "").lower().split() if w not in ("a", "some", "good", "nice", "of", "youtube", "songs", "song", "music", "other"))
        rest = re.sub(r"(?i)\W*\b(?:in|on|at|with|and|to|the|my|for me|for|please|pls|now|again|background|youtube|yt|chrome|laptop|full|max|maximum|volume|loud|\d{1,3}|percent|yaar|bro|shadow)\b|\W", "", m["rest"])
        if len(rest) > 24 or re.search(r"(?i)\b(?:by|from|of)\b", m["rest"]):
            return None
        loud = re.search(r"(?i)\b(?P<full>full|max(?:imum)?)\b|(?P<n>\d{1,3}) ?(?:%|percent)|volume (?:at |to )?(?P<n2>\d{1,3})", m["rest"])
        return (("my " if m["mine"] and "playlist" in m[0].lower() else "") + kind).strip(), None if not loud else 100 if loud["full"] else min(100, int(loud["n"] or loud["n2"]))

    def saved(self, kind: str) -> str:
        """The link of a playlist she made before; the newest that fits the words."""
        want = {w for w in re.findall(r"\w{3,}", kind.lower())}
        for r in self.core.db.all("SELECT content FROM messages WHERE role='assistant' AND content LIKE '%watch_videos?video_ids=%' ORDER BY id DESC LIMIT 20"):
            link = re.search(r"https://www\.youtube\.com/watch_videos\?video_ids=([\w,-]+)", r["content"])
            if link and want <= set(re.findall(r"\w{3,}", r["content"].lower().replace("gym", "gym workout"))):
                return link[1]
        return ""

    async def play_mix(self, kind: str, volume: int | None, ctx: Context) -> str:
        mine, kind = kind.startswith("my"), re.sub(r"^my\b ?", "", kind)
        ids = self.saved(kind) if mine else ""
        if not ids:
            taste = " ".join(m["content"] for m in self.core.memory.list() if re.search(r"(?i)song|music|playlist", f"{m['title']} {m['content']}")).lower()
            langs = [w for w in LANGS if w in kind.split()] or [w for w in LANGS if re.search(rf"\b{w}\b", taste)][:3] or [""]
            words = " ".join(w for w in kind.split() if w not in LANGS)
            link, _ = await watchtime.make([" ".join(f"{lang} {words or 'hit'} songs".split()) for lang in langs], 20)
            ids = link.split("video_ids=")[1]
        ids = ",".join(ids.split(",")[:20])
        name = (f"your {kind} playlist" if kind else "your playlist") if mine else f"a {kind} mix" if kind else "a mix for you"
        return await self._start(f"https://www.youtube.com/watch_videos?video_ids={ids}", f"{name}, {ids.count(',') + 1} songs,", volume, ctx)

    def last(self) -> dict:
        song = self.core.db.kv_get("song", {}) or {}
        return song if song and time.time() - song["ts"] < 86400 else {}

    async def heard(self, seconds: float) -> bool:
        """Does sound really come out of the laptop? A short beep does not count."""
        hits, end = 0, time.monotonic() + seconds
        while time.monotonic() < end:
            await asyncio.sleep(0.4)
            hits = hits + 1 if await asyncio.to_thread(winaudio.peak) > 0.0005 else 0
            if hits >= 4:
                return True
        return False

    async def play(self, words: str, volume: int | None, ctx: Context) -> str:
        if words:
            async with aiohttp.ClientSession(headers=watchtime.HEAD, timeout=aiohttp.ClientTimeout(total=20)) as web:
                found = await watchtime.songs(words if re.search(r"(?i)song|music|gaana", words) else words + " song", web)
            if not found:
                raise LookupError(f"YouTube gave me no song for \"{words}\"")
            want = {w for w in re.findall(r"\w{3,}", words.lower()) if w not in ("song", "the")}
            vid, title = max(found[:6], key=lambda f: sum(w in f[1].lower() for w in want))  # the first of the best
        elif song := self.last():
            vid, title = song["id"], song["title"]
        else:
            raise LookupError("which song?")
        told = await self._start(f"https://www.youtube.com/watch?v={vid}", title, volume, ctx)
        self.core.db.kv_set("song", {"id": vid, "title": title, "ts": time.time()})
        return told

    async def _start(self, url: str, title: str, volume: int | None, ctx: Context) -> str:
        if await asyncio.to_thread(winaudio.peak) > 0.0005 and ctx.channel != "voice":
            await self.core.engine.request("media", {"do": "stop"}, Context("core", ctx.principal, ctx.channel, said=ctx.said))
        sound = await asyncio.to_thread(winaudio.speakers, volume / 100 if volume is not None else None, False)
        out = await self.core.engine.request("open_website", {"url": url}, Context("core", ctx.principal, ctx.channel, said=ctx.said, urls={url}))
        if out.status != "done":
            raise RuntimeError(out.text)
        loud = f" at {round(sound['volume'] * 100)}%" if sound else ""
        if await self.heard(14):
            return f"Playing {title}{loud}. 🎵"
        hands = self.core.hands
        handle, program, name = await asyncio.to_thread(hands.front)
        if handle and "youtube" in name.lower():  # the browser waits for a key before it lets a page make sound
            await asyncio.to_thread(hands.press, 0x4B)
            if await self.heard(5):
                return f"Playing {title}{loud}. 🎵"
        return f"I opened {title} on YouTube, but I don't hear any sound from the laptop yet" + (", and the laptop is locked." if not handle else ". It may be waiting behind an ad or a play button.")


# -- reminders -------------------------------------------------------------------
_SELF = r"(?:your ?sel(?:f|ves)|shadow|your (?:own )?(?:app|window|screen|page)|the shadow (?:app|window|screen)|shadow(?:'?s)? (?:app|window|screen))"
_TAIL = r"(?:\W+(?:close|please|pls|now|right now|rn|for me|yaar|bro|again|then|shadow))*\W*"
def _site(name: str) -> bool:
    from .core import SITES
    return name.lower().strip() in SITES


GAME = re.compile(r"(?i)\bplay (?:a |some |another )?(?:(?:truth (?:or|and) dare|dare|would you rather|never have i ever|20 questions|twenty questions|riddles?|quiz|trivia|antakshari|(?:rapid|word|guessing|memory|mind)[ -](?:fire|games?|chain)|hangman|tic[ -]tac[ -]toe|chess|games?)\b|(?:with|against) (?:me|you)\b)")  # with her, not a song of that name
CLOSE_SELF = re.compile(rf"(?i){_LEAD}(?:(?:close|hide|exit|quit|dismiss) (?:to )?{_SELF}|go away|khud ko (?:band|close|hide) kar\w*(?: do| de)?|{_SELF} (?:band|close) kar\w*(?: do| de)?){_TAIL}")
MIN_SELF = re.compile(rf"(?i){_LEAD}minimi[sz]e {_SELF}{_TAIL}")
MIN = re.compile(rf"(?i){_LEAD}(?:(?:click|press|tap|hit)(?: on)? (?:the |that )?minimi[sz]e(?: (?:tab|button|window|sign|icon|option))?|minimi[sz]e(?: (?:it|this|that|the (?:current |open )?(?:window|tab|screen|app|page)|(?:this|that|current) (?:window|tab|screen|app|page)|window|screen))?){_TAIL}")
CLOSE_TAB = re.compile(rf"(?i){_LEAD}close (?:(?P<one>(?:the |this |that |current |youtube |last |one |a |my )*tab)|(?P<all>(?:all |the |my |these |those |of |both |open |chrome |browser )*tabs))(?: (?:which|that) (?:are|is) open(?:ed)?| open| in (?:chrome|the browser))*{_TAIL}")
CLOSE_ALL = re.compile(rf"(?i){_LEAD}close (?:all(?: of)?(?: the| my| these)?(?: open(?:ed)?)?(?: (?:things?|windows?|apps?|programs?))?|every ?(?:thing|window|app|program))(?: (?:that(?:'?s| is| are)?|which (?:is|are)|opened?|tabs?|windows?|apps?|(?:on|in) (?:the |my )?(?:laptop|pc|screen)))*{_TAIL}")
CLOSE_WINDOW = re.compile(rf"(?i){_LEAD}close (?:this|that|the|the current|current|this open) (?:window|app|program|page|screen){_TAIL}")
CLAUDE = re.compile(rf"(?i){_LEAD}(?:close|quit|exit|shut) (?:the )?(?:claude?|clawed|claud|clod|clot|clawd|cloud)(?: (?:app|window|code|desktop))?{_TAIL}")
MUSIC = re.compile(r"(?i)\b(?:play\w*|songs?|music|gaan[ae]|chala\w*|baja\w*|sun[ao]\w*|tracks?|album|spotify|youtube|lo-?fi|vibes?|volume|again|(?:not|isn'?t|didn'?t) (?:open|play|work)\w*)\b|गान|बजा|चला")
PLANS = re.compile(r"(?i)\b(?:plan\w*|schedul\w*|add|put|remind\w*|calend\w+|routines?|every|split|class(?:es)?|lectures?|exams?|meetings?|events?|appointment|tomorrow|kal|aaj|today|tonight|week\w*|(?:mon|tues|wednes|thurs|fri|satur|sun)day|at \d+|\d+ ?(?:am|pm)|\d+:\d+|study|save|note|yes|yeah|okay|sure|haan)\b")
NOTHING_NOW = re.compile(r"(?i)\b(?:don'?t|do not) (?:do|start|touch|open) (?:anything|any thing)\b|\bdo nothing\b|\bkuch (?:mat|nahi) kar")


# A hello or a thank-you once opened YouTube again, because that was what the chat had been about before.
SMALL = re.compile(r"(?i)\W*(?:(?:hey|hi+|hello|yo|heya|good (?:morning|afternoon|evening|night)|morning|thanks?(?: you)?|thank u|thx|(?:so|very) much|a lot|shadow|man|bro|yaar|buddy|dude|lol|haha\w*|hehe\w*|love (?:you|ya)|nevermind|never mind|you'?re (?:funny|cute|sweet|the best)|bye)\b\W*)+")
DEEDS = {"open_app", "open_website", "open_folder", "close_window", "resize_window", "focus_window", "media", "play_song", "play_video", "volume", "brightness", "use_laptop", "browser_open", "mood_music", "power", "theme", "laptop_setting", "show_panel", "message_app", "app_send", "send_screenshot", "send_photo", "text_me", "edit_picture"}
# "Cool, thanks." sent the same screenshot a second time.
GRATEFUL = re.compile(r"(?i)(?=.*\bth(?:anks?|x)\b)\W*(?:(?:ok(?:ay)?|cool|nice|great|good|perfect|awesome|got it|it'?s|that'?s|fine|yeah|yes|yep|thanks?|thank you|thx|so much|a lot|very much|shadow|bro|yaar|buddy|dude|man|you did it)\b\W*)+")
CANT_SEE = re.compile(rf"(?i){_LEAD}(?:(?:but|no|nope|still|yaar)\W+)*(?:(?:i )?(?:still )?(?:can'?t|cannot|can not|don'?t|do not)(?: still)? see (?:you|yourself|your (?:window|screen|app))|you(?:'?re| are)(?: still)? not (?:open|visible|there|on (?:the |my )?screen)|(?:your|the) (?:window|app) (?:is(?:n'?t| not)|did ?n'?t) (?:open|visible|there))(?: yet| still| anywhere)?{_TAIL}")


def just_opened(core, seconds: float = 180) -> bool:
    """Was her own window the last thing they opened?"""
    row = core.db.one("SELECT id FROM messages WHERE role='assistant' AND content LIKE 'Here I am%' AND ts>? ORDER BY id DESC LIMIT 1", time.time() - seconds)
    return bool(row) and not core.db.one("SELECT 1 FROM actions WHERE agent='core' AND tool IN ('open_app','open_website','open_folder','play_song','play_video','focus_window') AND status='done' AND created>?", time.time() - seconds)
FULL = re.compile(rf"(?i){_LEAD}(?:(?:(?:open|show|make|put) )?(?P<me>{_SELF}) (?:in |on |to |go )?(?:the )?full ?-?screen(?: mode)?|(?:maximi[sz]e|full ?-?screen) (?P<me2>{_SELF})|(?:go |make it |open |open it |put it |maximi[sz]e(?: it| this| the window)?|(?:in|to|on) )*(?:in |on |to )?(?:the )?(?:full ?-?screen(?: mode)?|maximi[sz]e(?: (?:it|this|the window))?)){_TAIL}")


def unasked(core, tool: str, args: dict, risk, ctx: Context) -> str:
    """Why an action nobody asked for must not happen; empty when it may. An AI likes to carry on with something from earlier in the chat."""
    said = ctx.said
    if not said:  # not from a chat: a button, a routine or the program itself
        return ""
    if tool in DEEDS and (SMALL.fullmatch(said) or GRATEFUL.fullmatch(said)):
        return "that is only for when the owner asks for it in their own words. They only greeted or thanked you: answer that, and do not mention this"
    if tool in ("open_website", "browser_open") and re.search(r"(?i)^(?:https?://)?(?:[\w-]+\.)*example\.(?:com|org|net)\b", str(args.get("url", ""))) and "example." not in said.lower():
        return "that address is made up. Use a real one, or say that there is none"
    if tool == "play_song":
        if re.search(r"(?i)\b(?:don'?t|do not|stop) play", said):
            return "the owner said not to play anything"
        named = {w for w in re.findall(r"\w{4,}", str(args.get("song", "")).lower())} & set(re.findall(r"\w{4,}", said.lower()))
        last = core.db.one("SELECT content FROM messages WHERE role='assistant' ORDER BY ts DESC, id DESC LIMIT 1")
        offered = len(said) < 40 and last and last["content"].rstrip().endswith("?") and MUSIC.search(last["content"])
        if not (MUSIC.search(said) or named or offered):
            return "the owner did not ask for a song in this message. Do what this message asks, and do not mention songs"
    if tool == "plan_add" and not PLANS.search(said):
        titles = " ".join(str(i.get("title", "")) for i in args.get("items") or [] if isinstance(i, dict)).lower()
        if not {w for w in re.findall(r"\w{4,}", titles) if w not in ("workout",)} & set(re.findall(r"\w{4,}", said.lower())):
            return "the owner did not ask to plan anything in this message. Never invent plans"
    if risk is not Risk.READ and tool not in ("remember", "tell_me_when", "text_me", "stop_waiting") and NOTHING_NOW.search(said):
        return "the owner said not to do anything now"
    return ""


NOT_OPEN = re.compile(r"(?i)\W*(?:(?:no|nope|hey|but|shadow|nahi)\W+)*(?:(?:it'?s|its) (?:still )?not open(?:ed)?|(?P<a>(?:the )?\w[\w ]{1,20}?) (?:is|has|did|was)(?:n'?t| still not| not)(?: been)? open(?:ed)?)(?: yet| still)?\W*")
CLOSE_APP = re.compile(rf"(?i){_LEAD}(?:close|quit|exit) (?:the |my )?(?P<a>\w[\w+]{{2,}}(?: \w[\w+]*)??)(?: (?:app|program))?{_TAIL}")
NO_APP = re.compile(r"(?i)\b(?:it|this|that|them|all|every\w*|songs?|videos?|music|chats?|files?|pages?|tabs?|windows?|door|eyes|deal|projects?|chrome|edge|brave|browser|panels?|menu|settings?|dash ?board|planner|calend\w+|tracker|notes?|now|one|laptop|screen|camera|both|and)\b")
YES = re.compile(r"(?i)\W*(?:\w+\W+){0,3}?(?:i )?approved?(?: it| that| this)?\W*")


SILENT = re.compile(r"(?i)\W*(?:(?:no|nope|hey|but|shadow)\W+)*(?:the |that |my |this )?(?:song|music|it|video)(?:'?s| is| has| did)?(?: still)?(?: not|n'?t)(?: been| being| yet)*(?: play\w*| start\w*)(?: yet| now)?\W*")


MIN_APP = re.compile(rf"(?i){_LEAD}minimi[sz]e (?:the |my )?(?P<a>[\w][\w .+-]{{1,30}}?)(?: (?:app|window|tab|page|browser))?{_TAIL}")


TAB_KEYS = re.compile(rf"(?i){_LEAD}(?:(?:open|go to) (?:google )?chrome\W+(?:and |then )*)?(?:(?:click|press|hit|tap|do)(?: on)? (?:the )?(?:control|ctrl|cntrl)[ +,-]*(?:(?P<shift>shift)[ +,-]*)?(?P<key>tab|t)|(?:(?:go|switch|move)(?: back)? to (?:the )?)?(?P<way>next|previous|last|other) tab|(?P<re>reopen|re-open|bring back) (?:the |that |my )?(?:last |closed )*tab){_TAIL}")


async def windows(core, text: str, channel: str) -> str | None:
    """Closing and minimizing, done by the program and told only after a look whether it worked."""
    ask = lambda tool, args: core.engine.request(tool, args, Context("core", "owner", channel, said=text))
    told = lambda out: out.text if out.status == "done" else "That didn't work: " + re.sub(r"(?s) Open: .*", "", re.sub(r"^\w+(?:Error|Exception|Denied): ", "", out.text))  # never a list of every window
    if (away := bool(CLOSE_SELF.fullmatch(text))) or MIN_SELF.fullmatch(text):
        if not core.hide_window or not await asyncio.to_thread(core.hide_window, away):
            return "My window didn't close. The X at the top right will do it."
        return "My window is closed. I'm still listening, just say open yourself." if away else "Minimized."
    if m := TAB_KEYS.fullmatch(text):
        from .hands import BROWSERS, closed
        from .tools_pc import browser_to_front
        if not await asyncio.to_thread(browser_to_front, core):
            return "Chrome isn't open right now. Say open Chrome first."
        await asyncio.sleep(0.3)
        handle, program, title = await asyncio.to_thread(core.hands.front)
        if not handle or program not in BROWSERS or title == "SHADOW" or closed(program, title):
            return "I couldn't get Chrome in front, so I pressed nothing."
        shift, new = bool(m["shift"]) or (m["way"] or "").lower() in ("previous", "last") or bool(m["re"]), bool(m["re"]) or (m["key"] or "").lower() == "t"
        await asyncio.to_thread(core.hands.press, 0x11, *([0x10] if shift else []), 0x54 if new else 0x09)
        return ("Brought the last closed tab back." if shift else "New tab.") if new else "Went to the tab before." if shift else "Next tab."
    if CANT_SEE.fullmatch(text) and core.show_window and just_opened(core):
        up = await asyncio.to_thread(core.show_window)
        await window_up()
        return "Now I should be in front of you." if up is not False else "Windows keeps me behind the other window. Click my icon in the taskbar once, then I'm there."
    if m := FULL.fullmatch(text):
        me = bool(m["me"] or m["me2"]) or just_opened(core)
        if me and core.show_window:
            await asyncio.to_thread(core.show_window)
            await window_up()
        handle, program, title = await asyncio.to_thread(core.hands.front)
        if not me and handle and title in ("", "Program Manager") and core.show_window:  # only the desktop is in front: they mean her
            me = True
            await asyncio.to_thread(core.show_window)
            await window_up()
        if not me and not handle:
            return "The laptop is locked, so I can't do that."
        if not me and "youtube" in title.lower():
            await asyncio.to_thread(core.hands.press, 0x46)  # F: the video itself
            return "Full screen."
        out = await ask("resize_window", {"title": "SHADOW" if me else title, "to": "maximize"})
        return ("I'm as big as it gets now." if me or title == "SHADOW" else "It's full size now.") if out.status == "done" else told(out)
    if re.fullmatch(r"(?i)\W*(?:(?:no|nope|hey|but|shadow)\W+)*(?:it'?s|its|it is|that'?s|(?:\w+ )?\w+ is) (?:still (?:open|there|here)|not (?:closed|minimi[sz]ed|gone)(?: yet)?|still not (?:closed|minimi[sz]ed|gone))\W*", text):
        before = [r["content"] for r in core.db.all("SELECT content FROM messages WHERE role='user' AND principal='owner' AND ts>? ORDER BY id DESC LIMIT 4", time.time() - 300)]
        again = next((t for t in before if re.match(r"(?i)\W*(?:please |can you )?(?:close|minimi[sz]e|hide|quit|exit)\b", t)), "")
        if again and (told_again := await windows(core, again.strip(), channel)):
            return f"Trying again. {told_again}"
    if m := NOT_OPEN.fullmatch(text):
        name = (m["a"] or "").lower()
        last = core.db.one("SELECT tool,args FROM actions WHERE agent='core' AND tool IN ('open_app','open_website') AND created>? ORDER BY created DESC LIMIT 1", time.time() - 300)
        if not last and (not name or name in ("it", "that", "this", "the app")):  # she only talked about it; what they asked for counts
            said = [r["content"] for r in core.db.all("SELECT content FROM messages WHERE role='user' AND ts>? ORDER BY id DESC LIMIT 4", time.time() - 300)]
            name = next((m[1].strip().lower() for t in said if (m := re.search(r"(?i)\bopen,? (?:the |my )?([\w][\w ]{2,20}?)\W*$", t)) and not NO_APP.search(m[1]) and not re.search(r"(?i)\byet\b", m[1])), "")
            if not name:
                return None
        if not name or name in ("it", "that", "this", "the app", "the song", "the video", "youtube", "song", "video"):
            if not last:
                return None
            name = "" if last["tool"] == "open_website" else json.loads(last["args"])["name"]
        if not name:
            from .tools_pc import browser_to_front
            return "Sorry, it was behind another window. It's in front now." if await asyncio.to_thread(browser_to_front, core) else "You're right, I don't see its window. Tell me once more what to open."
        out = await ask("open_app", {"name": name})
        return ("Sorry. " + out.text) if out.status == "done" else None if "LookupError" in out.text else told(out)
    if CLAUDE.fullmatch(text):
        out = await ask("resize_window", {"title": "Claude", "to": "minimize"})
        return "I don't close Claude, it may still be working for you. I put its window away instead." if out.status == "done" else "I don't close Claude, it may still be working for you. Its window isn't open right now anyway."
    if m := CLOSE_TAB.fullmatch(text):
        return told(await ask("close_window", {"name": core.settings.get("browser", "chrome"), "only_tab": bool(m["one"])}))
    if CLOSE_ALL.fullmatch(text):
        return await close_all(core, ask)
    if (m := CLOSE_APP.fullmatch(text)) and not NO_APP.search(m["a"]):
        from .tools_pc import _program, _windows
        name = m["a"].lower()
        # The program itself, not a web page that only has the word in its title.
        found = [t for h, t in await asyncio.to_thread(_windows) if t != "SHADOW" and (name in re.split(r" [-–—] ", t.lower())[-1] or _program(h).removesuffix(".exe") == name.replace(" ", ""))]
        if not found and _site(name):  # the visible tab of a browser is that site: only this tab goes
            shown = [t for h, t in await asyncio.to_thread(_windows) if _program(h) in ("chrome.exe", "msedge.exe", "brave.exe") and len(p := re.split(r" [-–—] ", t.lower())) > 1 and p[-2].strip() == name]
            if shown:
                return told(await ask("close_window", {"name": shown[0], "only_tab": True}))
        return told(await ask("close_window", {"name": found[0]})) if found else f"I can only see the tab in front, and that isn't {m['a']}. Switch to it and say it again, or say close Chrome." if _site(m["a"]) else f"I don't see {m['a']} open, so there's nothing to close."
    if (small := bool(MIN.fullmatch(text))) or CLOSE_WINDOW.fullmatch(text):
        handle, program, title = await asyncio.to_thread(core.hands.front)
        if not handle:
            return "The laptop is locked, so I can't do that."
        if title == "SHADOW":
            return ("Minimized." if small else "My window is closed. I'm still listening.") if core.hide_window and await asyncio.to_thread(core.hide_window, not small) else "My window didn't react."
        if small:
            return told(await ask("resize_window", {"title": title, "to": "minimize"}))
        from .hands import closed
        if program == "claude" or closed(program, title):
            return "That window is one I don't close. You can use its X."
        return told(await ask("close_window", {"name": title}))
    if (m := MIN_APP.fullmatch(text)) and not re.search(r"(?i)\b(?:and|then|after|when|in|at)\b", m["a"]):
        name = "" if re.fullmatch(r"(?i)(?:all|everything|all (?:the )?(?:windows|tabs|apps))", m["a"]) else m["a"].strip()
        out = await ask("resize_window", {"title": name or "all", "to": "minimize"})
        return "Minimized." if out.status == "done" else f"I don't see {name} open, so there's nothing to minimize." if "LookupError" in out.text else told(out)
    if len(text) < 40 and YES.fullmatch(text) and not re.search(r"(?i)\bnot\b|n't", text):
        n = len(core.engine.pending())
        return f"I can't take a spoken or typed yes for that. {'One request is' if n == 1 else f'{n} requests are'} waiting: tap Approve on your phone or in the Approval Centre." if n else "Nothing is waiting for your approval."
    return None


async def close_all(core, ask) -> str:
    """Every open window, politely: each program can still ask about unsaved work. Claude, terminals and her own window stay."""
    from .hands import closed
    from .tools_pc import _program, _windows
    names, kept = [], []
    for handle, title in await asyncio.to_thread(_windows):
        program = _program(handle).removesuffix(".exe")
        if not program or title in ("SHADOW", "Program Manager", "tk") or program in ("textinputhost", "shellexperiencehost", "searchhost", "startmenuexperiencehost", "applicationframehost", "systemsettings", "python", "pythonw") and title != "Settings":
            continue
        (kept if program == "claude" or closed(program, title) else names).append((program, title))
    for program, title in names:
        await ask("close_window", {"name": title})
    left = {t for _, t in await asyncio.to_thread(_windows)}
    still = [t for _, t in names if t in left]
    gone, stay = len(names) - len(still), sorted({"Claude" if p == "claude" else t[:40] for p, t in kept})
    if not names:
        return "Nothing else is open." if not stay else f"Only {' and '.join(stay)} {'is' if len(stay) == 1 else 'are'} open, and I leave that alone."
    return (f"Closed {gone} window{'s' * (gone != 1)}." if gone else "Nothing closed.") + (f" Still open, maybe asking about unsaved work: {', '.join(t[:40] for t in still[:3])}." if still else "") + (f" I left {' and '.join(stay)} open." if stay else "")


_CLOCK = r"(?P<h>\d{1,2})(?::(?P<m>\d\d))?\s*(?P<ap>am|pm|baje|o'?clock)?"
RETIME = re.compile(rf"(?i)\W*(?:(?P<said>(?:no|nahi|nope|wait|sorry|arre)?\W*(?:i (?:said|meant|told you)|make (?:it|that)|change (?:it|that) to|set (?:it|that) (?:for|to|at)|maine (?:bola|kaha)(?: tha)?|not (?:at )?\d{{1,2}}(?: ?(?:am|pm))?\W+(?:but )?))\s*(?:at |for |to )?)?(?:at )?{_CLOCK}\W*")
_BACK = r"(?:i(?:'m| am| get| come| reach)?|main|mai|m|mein)\s+(?:am |get |come |reach |'m )?(?:back|home|(?:to |at )?(?:the |my )?(?:room|laptop|home|hostel)|ghar|room|wapas)(?:\s+(?:home|to (?:the |my )?\w+|aa\w*|pahuch\w*|pohoch\w*|jau\w*))*"
WHEN_BACK = [re.compile(p) for p in (
    rf"(?i){_LEAD}remind me (?:to |about |that )?(?P<what>.+?) (?:when|once|as soon as|jab) {_BACK}\W*", rf"(?i){_LEAD}(?:when|once|as soon as|jab) {_BACK},? (?:then |to |toh )?(?:remind me|yaad dila\w*)(?: (?:to|about|that|ki|ke))? (?P<what>.+?)\W*",
    rf"(?i){_LEAD}(?:when|once|as soon as|jab) {_BACK},? (?:then |to |toh )?(?P<what>.+?) yaad dila\w*\W*")]
ASKED = re.compile(rf"(?i){_LEAD}(?:did i (?:ask|tell) you to remind me.*|(?:what|which)(?: are| were)? (?:my |the )?reminders?.*|(?:(?:show|list|tell|read)(?: me)? )?(?:all )?(?:my )?reminders|(?:do i have )?any reminders.*|do i have (?:any |a )?reminders?.*|what (?:do|did) (?:i|you) (?:have|need) to remind(?: me)?.*|(?:mere|kya) reminders?.*)\W*")
_FILL = {"take", "the", "and", "my", "a", "to", "of", "for", "todays", "today", "s", "lena", "le"}


def alike(a: str, b: str) -> bool:
    """"Take creatine and medicine" and "Take creatine and today's medicine" are one thing."""
    a, b = ({w for w in re.findall(r"\w+", t.lower().replace("'s", "")) if w not in _FILL} for t in (a, b))
    return bool(a and b) and len(a & b) / len(a | b) >= 0.6


# "Play the first one", with YouTube results in front, once played a song called First One.
NTH = re.compile(rf"(?i){_LEAD}(?P<do>play|open|click(?: on)?|start|put on) (?:the )?(?P<n>first|second|third|fourth|1st|2nd|3rd|4th|top) (?:one|video|result|link|trailer)(?: (?:there|here|on youtube|in youtube|in the list))*{_TAIL}")
TRAILER = re.compile(rf"(?i)(?:^|.*[.!?,]\s+){_LEAD}(?:play|open|get|show|watch|put on|start)(?: me)? (?:the |a )?(?:(?:official )?trailer (?:of|for|from) (?P<b>[^.!?]{{2,60}}?)|(?P<a>[^.!?]{{2,50}}?) (?:movie |film )?trailer)(?: (?:on|in) (?:youtube|yt|chrome|the laptop))*{_TAIL}")
_PLACE = {"first": 0, "1st": 0, "top": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "fourth": 3, "4th": 3}


def _film(core, name: str) -> str:
    """"That movie" is the last one she put in quotes."""
    name = re.sub(r"(?i)^(?:the |that |this )?(?:movie|film|show|series)?\s*(?:called |named )?|\s*(?:movie|film)$", "", name.strip()).strip()
    if name and not re.fullmatch(r"(?i)(?:it|that|this|same|one|the|a|an|its)", name):
        return name
    for r in core.db.all("SELECT content FROM messages WHERE role='assistant' AND channel!='notification' AND ts>? ORDER BY id DESC LIMIT 8", time.time() - 900):
        if found := re.findall(r"[\"“]([^\"“”]{2,50})[\"”]", r["content"]):
            return found[-1].strip(" .,!")
    return ""


async def video(core, text: str, channel: str, gate=None) -> str:
    """One video by its place in the results, or a trailer by its film."""
    ctx = Context("core", "owner", channel, said=text)
    if m := NTH.fullmatch(text):
        last = core.db.one("SELECT args FROM actions WHERE agent='core' AND tool='open_website' AND status='done' AND created>? ORDER BY created DESC LIMIT 1", time.time() - 900)
        words = parse_qs(urlparse(json.loads(last["args"]).get("url", "")).query).get("search_query", [""])[0] if last else ""
        if not words:
            return "Which one? Tell me its name and I'll play it." if m["do"].lower() == "play" else ""
        place = _PLACE[m["n"].lower()]
    elif (m := TRAILER.fullmatch(text)) and len(text) < 200 and not re.search(r"(?i)\b(?:or|don'?t|not|when|remind)\b|\?\s*$", m["a"] or m["b"]):
        if not (film := _film(core, m["a"] or m["b"])):
            return ""  # she named it without quotes: the AI knows which one, and has play_video
        words, place = f"{film} official trailer", 0
    else:
        return ""
    if gate:
        await gate("play_song")
    try:
        found = await watchtime.find(words)
        if len(found) <= place:
            return "YouTube gave me nothing for that."
        return await core.songs._start(f"https://www.youtube.com/watch?v={found[place][0]}", found[place][1], None, ctx)
    except (OSError, RuntimeError, ValueError, TimeoutError, aiohttp.ClientError) as exc:
        return f"That didn't work: {str(exc)[:120] or 'YouTube is not answering'}."


class Reminders:
    def __init__(self, core) -> None:
        self.core, self.db = core, core.db

    def now(self) -> dt.datetime:
        return dt.datetime.now(ZoneInfo(self.core.settings.get("timezone")))

    def retime(self, text: str) -> str:
        """"10pm", or "I said at 10", right after a reminder: that one moves, nothing is added."""
        if len(text) > 60 or not (m := RETIME.fullmatch(text)) or not (m["said"] or m["ap"]):
            return ""
        hour, minute = int(m["h"]), int(m["m"] or 0)
        if hour > 23 or minute > 59:
            return ""
        now, stamp = self.now(), time.time()
        rows = [r for r in self.db.all("SELECT * FROM tasks WHERE agent='owner' AND deadline IS NOT NULL AND status!='cancelled' AND (created>? OR deadline BETWEEN ? AND ?) ORDER BY created DESC LIMIT 8", stamp - 900, stamp - 1200, stamp)]
        rang = next((r for r in rows if stamp - 1200 < r["deadline"] <= stamp), None)
        row = rang or next(iter(rows), None)
        if not row:
            return ""
        half = (m["ap"] or "").lower()
        hours = [hour % 12 + (12 if half == "pm" else 0)] if half in ("am", "pm") else [hour] if hour > 12 or hour == 0 else [hour % 12, hour % 12 + 12]
        due = min(d if (d := now.replace(hour=h, minute=minute, second=0, microsecond=0)) > now else d + dt.timedelta(days=1) for h in hours)
        clock = f"{due:%I:%M %p}".lstrip("0") + ("" if due.date() == now.date() else " tomorrow")
        waiting = self.db.kv_get("reminders", [])
        if any(r["task"] != row["id"] and abs(r["at"] - due.timestamp()) < 60 and (t := self.core.tasks.get(r["task"])) and alike(t["title"], row["title"]) for r in waiting):
            self.core.tasks.update(row["id"], status="cancelled")
            self.db.kv_set("reminders", [r for r in waiting if r["task"] != row["id"]])
            return f"Right, {clock}. That one is already set: {row['title']}. The other one is gone."
        self.core.tasks.update(row["id"], deadline=due.timestamp(), status="paused")
        self.db.kv_set("reminders", [r for r in waiting if r["task"] != row["id"]] + [{"task": row["id"], "at": due.timestamp()}])
        return f"Moved to {clock}: {row['title']}."

    def back(self, what: str) -> str:
        what = " ".join(what.split())[:200]
        if not what:
            raise ValueError("what should I remind them of?")
        waiting = self.db.kv_get("when_back", [])
        if not any(alike(w["what"], what) for w in waiting):
            self.db.kv_set("when_back", [*waiting, {"what": what, "ts": time.time()}][-10:])
        return f"Okay. As soon as you talk to me at the laptop again, I'll remind you: {what}."

    def arrived(self) -> str:
        """Told once, at the first word at the laptop."""
        waiting = self.db.kv_get("when_back", [])
        ready = [w for w in waiting if time.time() - w["ts"] > 60]
        if not ready:
            return ""
        self.db.kv_set("when_back", [w for w in waiting if w not in ready])
        return "You asked me to remind you when you're back: " + "; ".join(w["what"] for w in ready) + "."

    def text(self) -> str:
        zone, now = ZoneInfo(self.core.settings.get("timezone")), self.now()
        rows = [(r["at"], t["title"]) for r in sorted(self.db.kv_get("reminders", []), key=lambda r: r["at"]) if (t := self.core.tasks.get(r["task"])) and t["status"] not in ("done", "cancelled")]
        lines = [f"- {(at := dt.datetime.fromtimestamp(ts, zone)):%I:%M %p}{'' if at.date() == now.date() else at.strftime(', %a %d %b')}: {name}".replace("- 0", "- ") for ts, name in rows]
        lines += [f"- when you're back at the laptop: {w['what']}" for w in self.db.kv_get("when_back", [])]
        lines += [f"- every day, {h['moment']}: {h['what']}" for h in self.db.kv_get("habits", [])]
        return "Your reminders:\n" + "\n".join(lines) if lines else "You have no reminders right now."


# -- unlocking -------------------------------------------------------------------
_PC = r"(?:(?:my|the|mera|meri) )?(?:laptop|pc|computer|screen|system|it)"
UNLOCK = re.compile(rf"(?i){_LEAD}(?:unlock(?: {_PC})?(?: (?:kar\w*|kr\w*|na|do|de|phir|please|pls|now|for me|yaar))*|{_PC} (?:ko )?unlock(?: (?:kar\w*|kr\w*|na|do|de|phir|please|pls|now|yaar))*|haan like screen ko .{{0,20}}unlock .{{0,30}})\W*")


def unlock(core) -> str:
    try:
        open_ = bool(core.hands.front()[0])
    except Exception:
        open_ = False
    if open_:
        return "It isn't locked right now, so just tell me what to do on it."
    return ("I can't unlock it. Windows takes your PIN or password only from you, and I don't keep it, so nobody who gets hold of your Telegram can open your laptop.\n"
            "You can do it from your phone with Chrome Remote Desktop: open it and type your PIN there. Before you leave next time, say \"stay awake\" or \"college mode\", then it stays unlocked for me.\n"
            "Songs, volume, reminders, files and questions work even while it's locked.")


# "Use my mobile phone, so send it": the playlist from a moment ago.
SEND_LIST = re.compile(r"(?i)(?!\W*(?:did|do|does|have|has|why|how|what|was|is|where)\b)(?!.*\b(?:playlist|songs?|it|that) ?\?)(?!.*\b(?:don'?t|not send|to (?!me\b|my\b)\w+ on)\b)(?=.*\b(?:send|text|share|resend)(?: me)? (?:it|that|(?:the|that|my) (?:playlist|songs|link))\b)(?=.*\b(?:phone|mobile|telegram|tg|playlist|songs|link)\b).*", re.S)


# "Send me a chill playlist" while they are away from the laptop, and "it should be more like feel good songs" after it.
WANT_LIST = re.compile(r"(?i)(?!.*\b(?:don'?t|when|if|remind|by|from|lectures?|videos?|youtube\.com|https?)\b)(?=.*\b(?:send|text|bhej\w*)(?: me)? (?:a |an |some |one |another |the )?(?:[\w-]+ ){0,5}?playlist\b).*", re.S)
MORE_LIKE = re.compile(r"(?i)(?!\W*(?:did|do|does|have|has|why|how|what|was|is|where)\b)(?!.*\b(?:playlist|songs?|it|that) ?\?)(?=.*\b(?:should be|something like|more like|like|instead|make it|rather)\b)(?=.*\b(?:songs?|music|playlist|vibe|mood)\b).*", re.S)
MOODS = {"feel good": r"feel.?good|happy|cheerful|good mood", "fun": r"funn?y?|crazy|masti", "chill": r"chill\w*|calm|relax\w*|soft|lo-?fi|slow", "sad": r"sad|broken|breakup", "party": r"party|dance", "workout": r"gym|workout|hype|pump\w*", "romantic": r"romantic|love", "road trip": r"road ?trip|driv\w+|travel", "devotional": r"devotional|bhajan"}


async def make_list(core, text: str, channel: str, gate=None) -> str:
    made = core.db.kv_get("playlist_last", {}) or {}
    again = time.time() - made.get("ts", 0) < 300 and MORE_LIKE.fullmatch(text)
    moods = [m for m, words in MOODS.items() if re.search(rf"\b(?:{words})\b", text, re.I)]
    if len(text) > 260 or not WANT_LIST.fullmatch(text) and not (again and moods) or re.search(r"(?i)\bto (?!me\b|my\b|listen|play|the\b|a\b)\w+", text):
        return ""
    taste = " ".join(m["content"] for m in core.memory.list() if re.search(r"(?i)song|music|playlist", f"{m['title']} {m['content']}")).lower()
    langs = [w for w in LANGS if re.search(rf"\b{w}\b", text, re.I)] or [w for w in LANGS if re.search(rf"\b{w}\b", taste)][:3] or [""]
    if gate:
        await gate("watch_time")
    out = await core.engine.request("make_playlist", {"searches": [" ".join(f"{lang} {mood} songs".split()) for lang in langs for mood in (moods[:2] or ["hit"])][:6]}, Context("core", "owner", channel, said=text))
    if out.status != "done":
        return "YouTube isn't giving me songs right now. Ask me again in a minute."
    made = core.db.kv_get("playlist_last", {})
    what = f"{' and '.join(moods[:2])} playlist" if moods else "playlist"
    if channel == "telegram":
        return f"Your {what}, {made['n']} songs:\n{made['link']}"
    if "already on their Telegram" in out.text:
        return f"Your {what} is on your phone, in Telegram. {made['n']} songs, tap the link and it plays there."
    return f"I made the {what}, but it didn't reach your phone. Say send me the playlist and I try again."


async def send_list(core, text: str, channel: str) -> str:
    made = core.db.kv_get("playlist_last", {}) or {}
    if len(text) > 200 or not SEND_LIST.fullmatch(text) or time.time() - made.get("ts", 0) > 900:
        return ""
    told = f"Your playlist, {made['n']} songs:\n{made['link']}"
    if channel == "telegram":
        return told
    out = await core.engine.request("text_me", {"text": told}, Context("core", "owner", channel, said=text))
    return "The playlist is on your phone, in Telegram. Tap the link and it plays there." if out.status == "done" else f"I couldn't send it: {out.text}"


async def window_up(seconds: float = 6) -> bool:
    """Her own window needs a moment, and longer the first time; until then its title is only an address."""
    from .tools_pc import _windows
    for _ in range(int(seconds / .2)):
        await asyncio.sleep(.2)
        if any(t == "SHADOW" for _, t in await asyncio.to_thread(_windows)):
            await asyncio.sleep(.3)
            return True
    return False


async def direct(core, text: str, channel: str, gate=None) -> str | None:
    if done := await windows(core, text, channel):
        return done
    if sent := await send_list(core, text, channel):
        return sent
    if made := await make_list(core, text, channel, gate):
        return made
    if UNLOCK.fullmatch(text):
        return await asyncio.to_thread(unlock, core)
    if told := core.reminders.retime(text):
        return told
    if ASKED.fullmatch(text) and len(text) < 100:
        return core.reminders.text()
    for pattern in WHEN_BACK:
        if (m := pattern.fullmatch(text)) and len(text) < 300:
            return core.reminders.back(m["what"])
    if shown := await video(core, text, channel, gate):
        return shown
    if (mix := core.songs.mix(text)) is not None:
        if gate:
            await gate("play_song")
        out = await core.engine.request("play_song", {"playlist": mix[0] or "any", **({"volume": mix[1]} if mix[1] is not None else {})}, Context("core", "owner", channel, said=text))
        return out.text if out.status == "done" else "I couldn't play it: " + re.sub(r"^\w+(?:Error|Exception|Denied): ", "", out.text)
    song = core.songs.parse(text)
    if song is None and len(text) < 80 and SILENT.fullmatch(text):  # asked for a moment ago, and never played
        said = core.db.all("SELECT content FROM messages WHERE role='user' AND ts>? ORDER BY id DESC LIMIT 5", time.time() - 600)
        from .core import plain
        song = next((s for r in said if (s := core.songs.parse(plain(r["content"]))) and s[0]), None)
    if song is not None:
        if gate:
            await gate("play_song")
        out = await core.engine.request("play_song", {"song": song[0], **({"volume": song[1]} if song[1] is not None else {})}, Context("core", "owner", channel, said=text))
        return out.text if out.status == "done" else "I couldn't play it: " + re.sub(r"^\w+(?:Error|Exception|Denied): ", "", out.text)
    return None


def build(core) -> list[Tool]:
    core.songs, core.reminders = Songs(core), Reminders(core)
    S = {"type": "string"}

    async def play_song(a, ctx):
        loud = a.get("volume") if re.search(r"(?i)\d|full|max|loud|volume|half|low|quiet|soft|awaa?z", ctx.said) else None  # never a volume nobody asked for
        if kind := str(a.get("playlist") or "").strip().lower()[:60]:
            return await core.songs.play_mix("" if kind == "any" else kind, loud, ctx)
        return await core.songs.play((a.get("song") or "").strip()[:120], loud, ctx)

    async def play_video(a, ctx):
        found = await watchtime.find(a["words"].strip()[:120])
        if not found:
            raise LookupError("YouTube has nothing for that")
        want = {w for w in re.findall(r"\w{3,}", a["words"].lower())}
        vid, title = max(found[:5], key=lambda f: sum(w in f[1].lower() for w in want))
        return await core.songs._start(f"https://www.youtube.com/watch?v={vid}", title, None, ctx)

    return [
        Tool("play_video", "Find one video on YouTube and play it on the laptop: a film trailer, a clip, a tutorial. words: what to search, such as \"Mimi official trailer\". Not for songs", play_video, {"words": S}, ("words",), Risk.LOW, taint_safe=True, timeout=75),
        Tool("play_song", "Play one song, or many, on the laptop through YouTube and check that it can be heard. song: title and artist if known, or empty for the one from before. For several songs give playlist instead: a kind such as \"sad hindi\", \"any\", or \"my workout\" for a playlist they already have", play_song,
             {"song": S, "playlist": S, "volume": {"type": "integer", "description": "percent, only if they said it"}}, (), Risk.LOW, taint_safe=True, timeout=75),
        Tool("remind_when_back", "Remind the owner of something when they are back at the laptop. Not for a time, that is remind_me", lambda a, ctx: core.reminders.back(a["what"]), {"what": S}, ("what",), Risk.LOW, taint_safe=True),
    ]
