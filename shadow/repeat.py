"""Two ways to spare the owner some clicking.

Never give up: "keep clicking save registration until it goes through". One button, a limited number of times, and never a button that
pays, sends or deletes.
Watch and learn: "watch me do this, call it attendance". While it is on, clicks are noted by the name of the button and texts by what
stands in the field afterwards. Keys are not recorded, password fields and money pages are left out, and it ends by itself.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import threading
import time

from .actions import Context, Tool
from .hands import BROWSERS, Thing, closed, final, free_enter, named_in, words
from .security import redact

log = logging.getLogger("shadow.repeat")
S = {"type": "string"}
_LEAD = r"\W*(?:(?:hey|ok|okay|shadow|please|pls|can you|could you|will you|now|just|and|then|so)\b\W*)*"
_TAIL = r"(?:\W+(?:please|pls|now|rn|for me|yaar|bro|shadow|okay|ok))*\W*"
_PRESS = r"(?:click|press|tap|hit)"
KEEP = [re.compile(rf"(?i){_LEAD}{p}{_TAIL}") for p in (
    rf"(?:keep(?: on)?|don'?t stop|continue) (?:{_PRESS}ing|clicking|tapping|hitting|trying)(?: on)?(?P<a>(?:(?! until\b| till\b| unless\b).)*)(?: (?:until|till|unless) .+)?",
    rf"(?:keep(?: on)?|don'?t stop|continue) (?:{_PRESS}ing|clicking|tapping|hitting|trying)(?: on)?(?P<a> )?(?:until|till|unless) .+",
    rf"{_PRESS}(?: on)?(?P<a> .+?) (?:again and again|over and over(?: again)?|repeatedly|non-?stop|continuously)(?: (?:until|till|unless) .+)?",
    rf"{_PRESS}(?: on)?(?P<a> .+?) (?:until|till) (?:it|that|this|the) .{{2,60}}")]
NOTHING = re.compile(r"(?i)^(?:(?:on|the|that|this|it|same|button|one|thing|there|here|over|again|a|link)\W*)*$")
TRIES, GAP, LONGEST = 12, 4.0, 100.0  # clicks, seconds between them, seconds in all
# Twice would mean paying, sending or deleting twice.
ONCE = re.compile(r"(?i)\b(?:pay|buy|purchase|order|checkout|donate|book|bid|transfer|withdraw|send|post|publish|tweet|reply|comment|share|forward|invite|call|delete|remove|erase|clear|discard|empty|trash|uninstall|install|format|reset|bhej\w*|hata\w*|mita\w*)\b")
GOOD = re.compile(r"(?i)\b(?:success\w*|submitted|registered|saved|confirmed|completed|thank you|done|received|recorded)\b")
BAD = re.compile(r"(?i)\b(?:required|invalid|incorrect|please (?:fill|enter|select|choose)|not (?:allowed|eligible)|limit exceeded|expired|log ?in again|session)\b")
NOT_GOOD = re.compile(r"(?i)\b(?:not|un(?:successful|saved)|fail\w*|error|could ?n'?t|before)\b")

LEARN = re.compile(rf"(?i){_LEAD}(?:(?:watch me(?: (?:do|doing) (?:it|this|that|something)(?: and learn(?: it| this| that)?)?| and learn(?: it| this| that)?)|watch and learn|learn (?:this|a|a new|new) (?:task|thing|trick)(?: from me)?|learn (?:what|how) i do(?: it| this)?|record (?:my|the) (?:steps|clicks))(?:\W+(?:and )?(?:call it|name it|save it as|it'?s called) (?P<n>[^.!?]{{2,40}}?))?){_TAIL}")
DONE = re.compile(rf"(?i){_LEAD}(?:(?:stop|finish|end) (?:watching|learning|recording)(?: me)?|(?:that'?s|that is) (?:it|all)|(?:i'?m |i am |it'?s |all )?(?:done|finished)|got it\??|save (?:it|this|that))(?:\W+(?:and )?(?:(?:call|name|save) (?:it|this)(?: as)?|as) (?P<n>[^.!?]{{2,40}}?))?{_TAIL}")
DROP = re.compile(rf"(?i){_LEAD}(?:cancel|forget it|never ?mind|don'?t save(?: it)?|leave it){_TAIL}")
LIST = re.compile(rf"(?i){_LEAD}(?:what (?:have|did|tasks have|tasks did) you learn(?:ed|t)?(?: from me| so far)*|(?:show|list)(?: me)? (?:the |your |my )?learn(?:ed|t) (?:tasks?|things?|tricks?)){_TAIL}")
FORGET = re.compile(rf"(?i){_LEAD}(?:forget|delete|remove|unlearn) (?:the )?(?:learn(?:ed|t) )?(?:task|trick) (?P<n>[^.!?]{{2,40}}?){_TAIL}")
RUN = re.compile(rf"(?i){_LEAD}(?:(?:do|run|repeat|start|perform) (?:the |my )?(?:task |trick )?)?(?P<n>[^.!?]{{2,40}}?)(?: task| trick| again| for me)*{_TAIL}")
WATCH_FOR, MOST = 300, 60  # seconds, steps


def key(name: str) -> str:
    return " ".join(re.findall(r"\w+", name.lower()))


class Repeat:
    def __init__(self, core) -> None:
        self.core, self.db = core, core.db
        self.last: tuple[float, str] = (0.0, "")   # the button clicked last
        self.watching: dict | None = None           # name, steps, skipped, until, job
        self.unnamed: tuple[float, list] | None = None

    # -- never give up ---------------------------------------------------------------
    def wanted(self, text: str) -> str | None:
        """The button to keep pressing; empty when they mean the one from before; None when this is about something else."""
        text = re.sub(r"(?i)^\W*(?:(?:cool|okay|ok|great|nice|yes|no|thanks?(?: you)?)[.,! ]+)+(?=\w)", "", text)
        if len(text) > 200 or re.search(r"(?i)\b(?:don'?t|do not|(?<!don't )(?<!dont )(?<!not )stop) (?:keep|click|press|tap)", text):
            return None
        for pattern in KEEP:
            if m := pattern.fullmatch(text):
                name = re.sub(r"(?i)^\W*(?:on\b|the\b)\W*|\W*\b(?:button|link|over here|here|okay)\W*$", "", (m["a"] or "").strip()).strip(" .,!?")
                return "" if NOTHING.match(name) else name
        return None

    def before(self) -> str:
        if time.time() - self.last[0] < 900:
            return self.last[1]
        rows = self.db.all("SELECT content FROM messages WHERE role='user' AND principal='owner' AND ts>? ORDER BY id DESC LIMIT 6", time.time() - 600)
        for r in rows:
            if m := re.fullmatch(rf"(?i){_LEAD}{_PRESS}(?: on)?(?: the)? (?P<a>[^.?!]{{2,60}}?)(?: button| over here| here| there)*{_TAIL}", r["content"]):
                if not NOTHING.match(m["a"]):
                    return m["a"]
        return ""

    async def click_on(self, name: str) -> str:
        """Press one button until the page says it worked, the button is gone, or enough is enough."""
        hands, core = self.core.hands, self.core
        if ONCE.search(name):
            return f"I press \"{name}\" only once, because twice could do it twice. Say click {name} for one press."
        async with core.hands_busy:
            begun, count, first, where, news, missing, left_at = time.monotonic(), 0, None, None, "", 0, None
            while count < TRIES and time.monotonic() - begun < LONGEST:
                if core.engine.locked or core.principal != "owner":
                    return "I stopped, because I'm locked or in guest mode."
                if left_at and max(abs(x - y) for x, y in zip(await asyncio.to_thread(hands.mouse), left_at)) > 25:
                    return f"You moved the mouse, so I stopped after {self.times(count)}."
                handle, program, title = await asyncio.to_thread(hands.front)
                if not handle:
                    return "The laptop is locked, so I can't click."
                if why := closed(program, title):
                    return f"I stopped after {self.times(count)}: {why}." if count else f"I can't do that one: {why}."
                things = await asyncio.to_thread(hands.things, handle)
                seen = {t.name for t in things}
                if first is None:
                    first = seen
                fresh = [n for n in seen - first if len(n) > 3]
                if count and (good := next((n for n in fresh if GOOD.search(n) and not NOT_GOOD.search(n)), "")):
                    return f"It went through after {self.times(count)}. The page says: {good[:120]}"
                if count and (bad := next((n for n in fresh if BAD.search(n)), "")):
                    return f"I stopped after {self.times(count)}, because the page says: {bad[:140]}"
                button = named_in(name, [t for t in things if t.kind not in ("text", "field", "document")]) or next((t for t in things if t.kind not in ("text", "field", "document") and key(t.name) == key(name)), None)
                if not button:
                    missing += 1
                    if missing >= 3:
                        break
                    await asyncio.sleep(GAP / 2)
                    continue
                if ONCE.search(button.name):
                    return f"I press \"{button.name[:40]}\" only once, because twice could do it twice."
                missing, where = 0, title
                await asyncio.to_thread(hands.click, handle, button.middle)
                count, self.last = count + 1, (time.time(), button.name)
                await asyncio.sleep(GAP)
                left_at = await asyncio.to_thread(hands.mouse)
                news = next(iter(fresh), "")
        if not count:
            return f"I can't see \"{name}\" in the window in front, so I clicked nothing. Bring that page to the front and say it again."
        if missing >= 3:
            return f"The button is gone after {self.times(count)}, so it probably went through, but the page doesn't say so. Please check." + (f" New on the page: {news[:100]}" if news else "")
        return f"I clicked it {count} times and \"{name}\" is still there, so it isn't going through yet. Say keep clicking and I go again." + (f" New on the page: {news[:100]}" if news else "")

    @staticmethod
    def times(count: int) -> str:
        return "1 click" if count == 1 else f"{count} clicks"

    async def keep(self, name: str, channel: str) -> str:
        job = getattr(self.core, "hands_job", None)
        if job and not job.done():  # the first click is still on its way
            await asyncio.wait({job}, timeout=60)
        if not (name := name or self.before()):
            return "Which button? Say, keep clicking, and its name."
        told = await self.click_on(name)
        if ("went through" in told or "is gone" in told) and self.core.telegram and self.core.auth.devices():
            shot = await self.core.engine.request("send_screenshot", {}, Context("core", "owner", channel))
            told += " The screenshot is on your phone." if shot.status == "done" else ""
        return told

    # -- watch and learn ---------------------------------------------------------------
    def learned(self) -> dict:
        return self.db.kv_get("learned", {}) or {}

    def begin(self, name: str, channel: str) -> str:
        if self.watching:
            return "I'm already watching. Do it, then say done."
        if channel == "telegram":
            return "I learn by watching your clicks, so say it at the laptop."
        state = {"name": (name or "").strip(), "steps": [], "skipped": set(), "until": time.monotonic() + WATCH_FOR}
        self.watching, self.unnamed = state, None
        loop, state["job"] = asyncio.get_running_loop(), asyncio.get_running_loop().create_future()

        def watch() -> None:
            try:
                self._watch(state)
            finally:
                with contextlib.suppress(RuntimeError):  # she was switched off meanwhile
                    loop.call_soon_threadsafe(lambda: state["job"].done() or state["job"].set_result(None))
        threading.Thread(target=watch, daemon=True, name="watch").start()  # never keeps her from closing
        self.core.emit("notice", {"text": "Watching your clicks to learn a task. Say done to stop.", "urgent": True, "ts": time.time()})
        return "I'm watching your clicks now. Do it once, then say done. I skip passwords, and stop by myself after 5 minutes."

    def _watch(self, state: dict) -> None:
        """In its own thread. Buttons by name, a text only as it stands in its field at the end."""
        hands, down, enter, field, polled, warm = self.core.hands, False, False, None, 0.0, set()

        def close_field(pressed: bool = False) -> None:
            nonlocal field
            if field and (field["text"].strip() and field["text"] != field["was"] or pressed):
                text = field["text"]
                if field["at"]["kind"] == "document" and text.startswith(field["was"]):
                    text = text[len(field["was"]):]  # a document is added to
                text = text[:1000]
                if re.search(r"\b(?:\d[ -]?){12,19}\b", text) or redact(text) != text:
                    state["skipped"].add("a number or key that looked private")
                else:
                    self._note(state, {"do": "type", "text": text, "enter": pressed, **field["at"]})
            field = None
        while self.watching is state and time.monotonic() < state["until"] and len(state["steps"]) < MOST:
            time.sleep(0.015)
            try:
                left, returned = hands.held(0x01), hands.held(0x0D)
                if left and not down:
                    thing, program, title = hands.under_mouse()
                    close_field()
                    if why := closed(program, title):
                        if title != "SHADOW":
                            state["skipped"].add(f"clicks in {title[:30] or program}" if "money" not in why else "a page about money")
                    elif thing and thing.secret:
                        state["skipped"].add("a password field")
                    elif thing and (thing.name or thing.kind in ("field", "document")):
                        self._note(state, {"do": "click", "name": thing.name, "kind": thing.kind, "program": program, "title": title[:120]})
                    else:
                        state["skipped"].add("a click on something without a name")
                elif returned and not enter:
                    close_field(True)
                elif time.monotonic() - polled > 0.25:
                    polled = time.monotonic()
                    handle, program, title = hands.front()
                    if handle not in warm and program in BROWSERS and not closed(program, title):
                        warm.add(handle)
                        hands.things(handle)  # a browser names the buttons of a page only after the first question
                    now = None if closed(program, title) else hands.focus()
                    if now and now.kind in ("field", "combobox", "document") and not now.secret:
                        at = {"name": now.name, "kind": now.kind, "program": program, "title": title[:120]}
                        if not field or (field["at"]["name"], field["at"]["program"]) != (now.name, program):
                            close_field()
                            field = {"at": at, "was": now.value, "text": now.value}
                        else:
                            field["text"] = now.value
                down, enter = left, returned
            except Exception as exc:  # a window closed under the question
                log.debug("watching: %s", type(exc).__name__)
                down = enter = False
        close_field()

    @staticmethod
    def _note(state: dict, step: dict) -> None:
        state["steps"].append(step)

    async def end(self, name: str = "") -> str:
        state, self.watching = self.watching, None
        await asyncio.wait({state["job"]}, timeout=5)
        steps, name = state["steps"], (name or state["name"]).strip()
        if not steps:
            return "I saw no clicks I could learn" + (f"; I left out {', '.join(sorted(state['skipped']))}" if state["skipped"] else "") + ". Say watch me do this to try again."
        if not name:
            self.unnamed = (time.time(), steps)
            return f"Got it, {len(steps)} step{'s' * (len(steps) != 1)}. What should I call it?"
        return self.save(name, steps, state["skipped"])

    def save(self, name: str, steps: list, skipped=()) -> str:
        self.unnamed = None
        self.db.kv_set("learned", {**self.learned(), key(name): {"name": name, "steps": steps, "ts": time.time()}})
        told = "; ".join(self.say(s) for s in steps[:4]) + (f" and {len(steps) - 4} more" if len(steps) > 4 else "")
        return f"Learned \"{name}\": {told}. Say do {name} and I repeat it." + (f" I left out {', '.join(sorted(skipped))}." if skipped else "")

    @staticmethod
    def say(step: dict) -> str:
        return f"{'click' if step['do'] == 'click' else 'type into'} {step['name'][:40] or 'the ' + step['kind']}"

    async def run(self, task: dict, ctx: Context) -> str:
        """The learned steps, each only when its window and its button are really there."""
        core, hands, steps = self.core, self.core.hands, task["steps"]
        async with core.hands_busy:
            left_at = None
            for n, step in enumerate(steps, 1):
                stop = lambda why: f"I stopped at step {n} of {len(steps)}, {self.say(step)}: {why}."
                if core.engine.locked or core.principal != "owner":
                    return stop("I'm locked or in guest mode")
                if left_at and max(abs(x - y) for x, y in zip(await asyncio.to_thread(hands.mouse), left_at)) > 25:
                    return stop("you moved the mouse, so it's yours")
                handle, program, title = await asyncio.to_thread(hands.front)
                if not handle:
                    return stop("the laptop is locked")
                if program != step["program"]:
                    if not await asyncio.to_thread(hands.bring_program, step["program"], step["title"]):
                        name = {"msedge": "edge"}.get(step["program"], step["program"])
                        out = await core.engine.request("open_app", {"name": name}, Context("core", "owner", ctx.channel, said=f"open {name}"))
                        if out.status != "done":
                            return stop(f"I couldn't open {name}")
                        await asyncio.sleep(3)
                    handle, program, title = await asyncio.to_thread(hands.front)
                    if program != step["program"]:
                        return stop(f"{step['program']} didn't come to the front")
                if why := closed(program, title):
                    return stop(why)
                thing = None
                for _ in range(8):  # pages load
                    same = [t for t in await asyncio.to_thread(hands.things, handle) if t.kind == step["kind"] and key(t.name) == key(step["name"]) and not t.secret]
                    if same:
                        thing = same[0] if len(same) == 1 or step["do"] == "type" else None
                        if not thing:
                            return stop(f"there are {len(same)} with that name now")
                        break
                    await asyncio.sleep(1)
                if not thing:
                    return stop("I can't find it on the screen")
                enter = step["do"] == "type" and step.get("enter")
                if step["do"] == "click" and final(thing) and ONCE.search(thing.name) or enter and not (free_enter(program, thing, step["text"], step["text"]) or program in BROWSERS and not re.search(r"(?i)message|comment|reply|chat|post|amount", thing.name)):
                    if step["do"] == "type":
                        await self._write(handle, thing, step["text"])
                    args = {"window": title[:200], "program": program, "button": thing.name, "kind": thing.kind, "how": "enter" if enter else "click", "text": step.get("text", "")}
                    out = await core.engine.request("press_final", args, Context("core", ctx.principal, ctx.channel, said=ctx.said, tainted=True, private=True))
                    rest = len(steps) - n
                    return f"Done up to step {n}: \"{thing.name[:50]}\" can't be taken back, so it waits for your yes." + (f" The {rest} steps after it are left to you." if rest else "") if out.status == "waiting" else stop(out.text[:150])
                if step["do"] == "type":
                    await self._write(handle, thing, step["text"])
                    if enter:
                        await asyncio.to_thread(hands.press, 0x0D)
                else:
                    await asyncio.to_thread(hands.click, handle, thing.middle)
                await asyncio.sleep(1.2)
                left_at = await asyncio.to_thread(hands.mouse)
        return f"Done, all {len(steps)} steps of {task['name']}." if len(steps) != 1 else f"Done: {task['name']}."

    async def _write(self, handle: int, thing: Thing, text: str) -> None:
        hands = self.core.hands
        await asyncio.to_thread(hands.click, handle, thing.middle)
        await asyncio.sleep(0.3)
        now = await asyncio.to_thread(hands.focus)
        if not now or now.secret or now.kind not in ("field", "combobox", "document"):
            raise RuntimeError("the field did not take the cursor")
        await asyncio.to_thread(hands.press, 0x11, *((0x23,) if thing.kind == "document" else (0x41,)))
        await asyncio.to_thread(hands.write, text)

    # -- plain words -------------------------------------------------------------------
    async def direct(self, text: str, channel: str, gate=None) -> str:
        if self.watching and (self.watching["job"].done() or DONE.fullmatch(text) or DROP.fullmatch(text)):
            if DROP.fullmatch(text):
                self.watching = None
                return "Okay, I stopped watching and kept nothing."
            m = DONE.fullmatch(text)
            told = await self.end(m["n"] or "" if m else "")
            if m:
                return told
        if self.unnamed and time.time() - self.unnamed[0] < 120:
            steps = self.unnamed[1]
            if DROP.fullmatch(text):
                self.unnamed = None
                return "Okay, not saved."
            name = re.sub(r"(?i)^\W*(?:(?:call|name) it|save it as|it'?s|its|as)\s+", "", text).strip(" .!?\"'")
            from .core import ORDER
            if not ORDER.search(text) and 1 <= len(name.split()) <= 5 and len(name) > 1 and "?" not in text:
                return self.save(name, steps)
        if m := LEARN.fullmatch(text):
            if gate:
                await gate("watch")
            return self.begin(m["n"] or "", channel)
        if (name := self.wanted(text)) is not None:
            if gate:
                await gate("use_laptop")
            return await self.keep(name, channel)
        known = self.learned()
        if LIST.fullmatch(text):
            return "I learned: " + ", ".join(t["name"] for t in known.values()) + ". Say do, and the name." if known else "Nothing yet. Say watch me do this, do it once, then say done."
        if (m := FORGET.fullmatch(text)) and known.pop(key(m["n"]), None):
            self.db.kv_set("learned", known)
            return f"Forgotten: {m['n']}."
        if known and len(text) < 80 and (m := RUN.fullmatch(text)) and (task := known.get(key(m["n"]))):
            if gate:
                await gate("use_laptop")
            try:
                told = await self.run(task, Context("core", "owner", channel, said=text))
            except (RuntimeError, OSError) as exc:
                told = f"I stopped in the middle: {str(exc)[:150]}."
            if channel == "telegram":
                await self.core.courier.proof(Context("core", "owner", channel))
            return told
        return ""


def build(core) -> list[Tool]:
    core.repeat = Repeat(core)
    return []
