"""Her eyes: while the owner wants it, the camera stays on, she notices when they come back, and looks at what they hold up.

Watching happens on the laptop alone: one picture a second is searched for a face and movement and is then gone. Nothing is stored.
A picture goes to an AI only when the owner asks about something they show.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import random
import re
import subprocess
import threading
import time

from .actions import Context, Risk, Tool
from .gateway import NoProvider

log = logging.getLogger("shadow.eyes")
MOVED = 2.5  # average change of brightness between two pictures that means somebody is there; measured in an empty view: at most 1.5

_CALL = r"\W*(?:(?:hey |ok |okay )?shadow\W+)?(?:(?:please|now|and|can you|could you|will you)\W+)*"
_END = r"(?:\W+(?:please|pls|now|for me|me|the room|my room|everything|always|again|do|karo|kar do))*\W*"
ON = re.compile(rf"(?i){_CALL}(?:(?:start|keep|always) watch(?:ing)?|open your eyes|(?:turn|switch) on (?:the |your |my )?(?:web ?cam|camera)|(?:turn|switch) (?:the |your |my )?(?:web ?cam|camera) on|(?:web ?cam|camera) (?:on|chalu)){_END}")
OFF = re.compile(rf"(?i){_CALL}(?:(?:stop|don'?t|do not) watch(?:ing)?|close your eyes|(?:turn|switch) off (?:the |your |my )?(?:web ?cam|camera)|(?:turn|switch) (?:the |your |my )?(?:web ?cam|camera) off|(?:web ?cam|camera) (?:off|band)){_END}")
HELD = re.compile(r"(?i)\b(in my hands?|(?:i'?m|i am|am i) (?:holding|showing)|showing you|(?:mere|mera) ha+th)\b")
THIS = re.compile(r"(?i)\b(this|these|that i|ye|yeh|is ?(?:me|mein|ka|ki|ko)|iska|iski|isme|ismein)\b|इस|ये|यह")
ABOUT = re.compile(r"(?i)\b(use[ds]? (?:for|of)|uses|calorie\w*|protein|carbs|sugar|ingredients?|expir\w+|side effects?|medicines?|tablets?|pills?|ointment|cream|syrup|lotion|healthy|brand|label|made of|kis (?:kaam|liye)|kya kaam|dawa\w*|object|thing|item|product|fruit|snack|packet|bottle)\b|कैलोरी|दवा|काम")
ON_SCREEN = re.compile(r"(?i)\b(screen|laptop|page|tab|website|window|code|app|file|error|picture|photo|video|song)\b")
WHAT = re.compile(rf"(?i){_CALL}(?:tell me )?(?:what(?:'?s| is) this(?: thing| called)?|(?:look at|identify|recogni[sz]e|check) this(?: thing)?|do you (?:know|recogni[sz]e) this(?: thing)?|(?:ye|yeh) kya (?:hai|h)|can you see this){_END}")
SEE = re.compile(rf"(?i){_CALL}(?:what (?:do|can) you see|can you see me|do you see me|(?:are|r) (?:you|u) (?:watching|seeing) me|(?:you never saw me,? )?(?:do|would) you (?:want|like) to see me|(?:look|take a look) at me|(?:kya )?(?:tum )?mujhe dekh (?:sakti|pa rahi) ho|how do i look)(?: (?:right )?(?:now|rn|here|today))?{_END}")
ROOM = """The owner asks their friend SHADOW, who sees through the camera: "{said}". Answer them in one or two short, warm spoken sentences in English with what you really see of them and the room. Comment on clothes, light or things, not on the body. If nobody is there, say so."""

LOOK = """The owner asks about a thing they show to the camera, spoken: "{said}"
Look at what they hold up or what is nearest to the camera, not at the person or the room. Read its label if it has one.
- First say what it is, then answer the question. Two or three short spoken sentences in English, no lists and no symbols.
- Food: give the calories for the amount you see as one number or a narrow range, and say that it is an estimate. If the pack shows the numbers, use those.
- Medicine, ointment, cream: name it only from what you can read on it, never from its colour or shape. Say what it is usually used for and the one caution that matters most. If the name cannot be read, say so and ask them to hold the label closer or turn it.
- Not sure what it is: say what it looks like and that you are not sure.
If nothing is being shown, reply with only the word NOTHING."""


LAPTOPS_OWN = re.compile(r"(?i)USB2\.0 HD UVC|integrated|built.?in|easy ?camera|\bIR\b|internal")  # the owner wants only the webcam used, never this one


def cameras() -> list[tuple[int, str]]:
    """(number, name) as OpenCV counts them. Virtual ones, such as that of OBS, show no room."""
    from .youtube import _ffmpeg
    try:
        out = subprocess.run([_ffmpeg(), "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "x"], capture_output=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW).stderr.decode("utf8", "replace")
    except (OSError, subprocess.SubprocessError):
        return [(0, "camera")]
    names = re.findall(r'"([^"]+)" \(video\)', out)
    return [(i, n) for i, n in enumerate(names) if not re.search(r"(?i)virtual|obs|droidcam|snap", n)]


_NOT = re.compile(r"(?i)\b(?:why|don'?t|do not|never|without|stop|shouldn'?t|can'?t|cannot|not allowed|did (?:you|u)|are (?:you|u) (?:taking|using|recording)|were (?:you|u)|have (?:you|u)|(?:turn|switch|is|was) (?:it |the |your |my )*(?:camera|webcam)? ?off)\b")
_WISH = re.compile(r"(?i)\b(?:camera|web ?cam|selfie|look at (?:me|this|these|what|my)|(?:do|can|what) (?:do |can )?(?:you|u) see|see (?:me|this|what i)|watch (?:me|my room|the room|this)|how do i look|what am i (?:wearing|holding|doing)|who(?:'s| is) (?:this|here|there|with me|next to|behind|at the)|in front of|(?:take|click)(?: me)? (?:a |my |one )*(?:photo|picture|pic)|(?:photo|picture|pic) of (?:me|myself|(?:my|the) (?:room|face|desk|bed|door))|(?:remember|learn|save|recogni[sz]e) (?:my|this|his|her|their|\w+'?s) face|kaun hai|(?:mujhe|mera chehra) dekh\w*|kamr[ae])\b")
CAMERA = {"look_at_thing", "look_through_camera", "who_is_there", "watch_room"}
ABOUT_USE = re.compile(r"(?i)(?=.*\b(?:camera|web ?cam|my (?:photo|picture|pic)s?|(?:photo|picture|pic)s? of me|(?:watch|see|record|film)ing me)\b)(?=.*\b(?:why|did (?:you|u)|are (?:you|u)|were (?:you|u)|have (?:you|u)|when|how come|is (?:the|your|my)|was (?:the|your|my))\b)(?!.*\b(?:turn|switch|connect\w*|plugged|which|better|buy)\b).{8,160}")


def wished(core, said: str) -> bool:
    """Do the owner's own words ask for the camera? No AI may decide that."""
    return bool(said) and not _NOT.search(said) and bool(_WISH.search(said) or SEE.fullmatch(said) or ON.fullmatch(said) or core.eyes.means_thing(said))


def used(core) -> str:
    """What the log says about the camera. The log is written by the program, not by an AI."""
    rows = core.db.all("SELECT ts FROM audit WHERE event='camera.looked' AND ts>? ORDER BY seq", time.time() - 86400)
    now = " It's on right now, because you told me to keep watching." if core.eyes.watching else " It's off now."
    if not rows:
        return "No. My log shows no camera picture in the last 24 hours." + now
    from zoneinfo import ZoneInfo
    zone = ZoneInfo(core.settings.get("timezone"))
    times = [dt.datetime.fromtimestamp(r["ts"], zone) for r in rows[-3:]][::-1]
    clock = [f"{t:%I:%M %p}".lstrip("0") + ("" if t.date() == dt.datetime.now(zone).date() else " yesterday") for t in times]
    return (f"Yes. My log shows {'one camera picture' if len(rows) == 1 else f'{len(rows)} camera pictures'} in the last 24 hours, {'at' if len(rows) == 1 else 'the latest at'} {' and '.join(clock)}. "
            "I don't save them on the laptop; each one goes to my vision AI once, to be described. If you didn't ask for it, that was my mistake." + now)


class Eyes:
    def __init__(self, core) -> None:
        self.core, self.state, self.error, self.name = core, "off", "", ""
        self._frame, self._fresh, self._closer = None, threading.Condition(), 0.0
        self.seen_at, self.here, self.asked_at = 0.0, False, 0.0  # seen_at: somebody was there
        self._before, self._found = None, 0

    @property
    def wanted(self) -> bool:
        s = self.core.settings
        return bool(s.get("webcam_enabled") and s.get("eyes_enabled")) and not self.core.engine.locked and self.core.principal == "owner"

    @property
    def watching(self) -> bool:
        return self.state == "watching"

    async def run(self) -> None:
        while True:
            if not self.wanted:
                self.state = "off"
                await asyncio.sleep(1)
                continue
            try:
                await asyncio.to_thread(self._watch, asyncio.get_running_loop())
                self.error = ""
            except Exception as exc:
                self.error = str(exc)[:160]
                log.warning("the camera stopped: %s", self.error)
            self.state = "off"
            if self.error:  # unplugged, covered or used by another program: look again when a camera comes or goes, or after five minutes
                before, until = await asyncio.to_thread(cameras), time.monotonic() + 300
                while self.wanted and time.monotonic() < until:
                    await asyncio.sleep(10)
                    if await asyncio.to_thread(cameras) != before:
                        break
            await asyncio.sleep(1)

    def _open(self):
        import cv2
        dark, webcams = False, [(i, n) for i, n in cameras() if not LAPTOPS_OWN.search(n)]
        if not webcams:
            raise RuntimeError("your webcam is not plugged in. I don't use the laptop's own camera")
        for number, name in webcams:
            camera = cv2.VideoCapture(number, cv2.CAP_DSHOW)
            camera.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            camera.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
            camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
            frame = None
            for _ in range(10):
                ok, frame = camera.read()
            if ok and frame.mean() > 6:
                self.name = name
                return camera
            dark = dark or ok
            camera.release()
        raise RuntimeError("the camera shows only black; is it covered?" if dark else "no camera answers; another program may be using it")

    def _watch(self, loop) -> None:
        camera, last = self._open(), 0.0
        self.state, self._before, self._found = "watching", None, 0
        try:
            while self.wanted:
                if not camera.grab():
                    raise RuntimeError("the camera was disconnected")
                now = time.monotonic()
                if now - last < (0.15 if now < self._closer else 1.0):
                    time.sleep(0.03)
                    continue
                last = now
                ok, frame = camera.retrieve()
                if not ok:
                    continue
                with self._fresh:
                    self._frame = frame
                    self._fresh.notify_all()
                if now >= self._closer:
                    self.core.looked_at = time.time()  # keeps the camera sign on the floating core lit
                    if name := self.notice(frame, time.time()):
                        loop.call_soon_threadsafe(lambda n=name: self.core.spawn(self.greet(n)))
        finally:
            camera.release()
            with self._fresh:
                self._frame = None
            self.here = False

    # -- who is there --------------------------------------------------------
    def notice(self, frame, now: float) -> str | None:
        """Takes one picture in. Returns whom to greet ("" for somebody without a remembered face), or None."""
        import cv2
        from PIL import Image
        small = cv2.GaussianBlur(cv2.cvtColor(cv2.resize(frame, (160, 90)), cv2.COLOR_BGR2GRAY), (5, 5), 0)
        moved = self._before is not None and float(cv2.absdiff(small, self._before).mean()) > MOVED
        self._before = small
        names = [self.core.faces.who(v) for v, _ in self.core.faces.prints(Image.fromarray(cv2.cvtColor(cv2.resize(frame, (960, 540)), cv2.COLOR_BGR2RGB)))]
        known = bool(self.core.faces.names())
        name = next((n for n in names if n), None if known else "" if names else None)
        away = now - self.seen_at > 60 * float(self.core.settings.get("eyes_away_minutes", 5))
        if name is None:
            self._found = 0
            if moved and not away:  # still there, only not looking this way
                self.seen_at = now
            return None
        self._found += 1
        if self._found < 2:  # one picture alone may be a mistake
            return None
        first, self.here, self.seen_at = not self.seen_at, True, now
        return name if away and not first else None

    async def greet(self, name: str) -> None:
        voice = getattr(self.core, "voice", None)
        text = random.choice((f"Hey {name}, welcome back.", f"You're back, {name}.", f"Hi {name}. I'm here if you need me.")) if name else random.choice(("Hey, welcome back.", "You're back.", "Hi. I'm here if you need me."))
        self.core.emit("notice", {"text": text, "urgent": False, "ts": time.time()})
        if voice and voice.wanted and voice.state == "waiting for wake word" and not (voice.talk and voice.talk.active):
            await voice.speak(text)

    # -- pictures ------------------------------------------------------------
    def pictures(self, several: int = 1) -> list:
        """The next few pictures of the running camera."""
        import cv2
        from PIL import Image
        self._closer, out = time.monotonic() + 0.3 * several + 1, []
        with self._fresh:
            while len(out) < several:
                if not self._fresh.wait(3) or self._frame is None:
                    raise RuntimeError("the camera gave no picture")
                out.append(self._frame)
        return [Image.fromarray(cv2.cvtColor(f, cv2.COLOR_BGR2RGB)) for f in out]

    def sharpest(self):
        """The best of a moment, because a hand is never quite still."""
        import cv2
        import numpy as np
        from .vision import _snapshot
        shots = self.pictures(6) if self.watching else _snapshot(self.core, 3)
        clear = lambda im: cv2.Laplacian(cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2GRAY)[im.height // 6:, im.width // 5:-im.width // 5], cv2.CV_64F).var()
        return max(shots, key=clear)

    async def look(self, said: str, agent: str = "core", order: str = LOOK) -> str:
        from . import vision
        self.core.gateway.require("vision")
        self.core.looked_at = time.time()
        self.core.emit("camera", True)
        image = await asyncio.to_thread(self.sharpest)
        if self.watching:  # otherwise the snapshot itself is logged
            self.core.audit.log(agent, "camera.looked")
        reply = (await vision.ask(self.core, image, order.format(said=said[:300].replace('"', "'")), agent, tokens=500, side=1600)).strip()
        self.asked_at = time.time() if order is LOOK else self.asked_at
        return "" if re.fullmatch(r"\W*nothing\W*", reply, re.I) else reply

    def means_thing(self, text: str) -> str:
        """"thing": about something they show. "perhaps": may as well be about the screen. "": neither."""
        if len(text) > 200 or not self.core.settings.get("webcam_enabled") or ON_SCREEN.search(text):
            return ""
        recent = time.time() - self.asked_at < 120 and re.search(r"(?i)\b(it|its|that)\b", text)
        if re.search(r"(?i)\b(?:not|isn'?t|out of|nothing|no longer)\b.{0,12}\b(?:my|our) hands?\b|\bhands? (?:are|is) (?:tied|full)\b", text):
            return ""  # "that's not in my hands" is a way of speaking
        if HELD.search(text) or ABOUT.search(text) and THIS.search(text):
            return "thing"
        if recent and re.search(r"(?i)calorie|protein|expir|label|ingredient", text):
            return "thing"
        return "perhaps" if self.watching and WHAT.fullmatch(text) else ""


async def direct(core, text: str, channel: str, gate=None) -> tuple[str, bool] | None:
    """(answer, does it contain something seen) for orders to her eyes and questions about a shown thing."""
    eyes = core.eyes
    if ABOUT_USE.fullmatch(text.strip()) and not SEE.fullmatch(text):
        return used(core), False
    if len(text) < 120 and (ON.fullmatch(text) or OFF.fullmatch(text)):
        return switch(core, bool(ON.fullmatch(text))), False
    if channel != "telegram" and SEE.fullmatch(text):
        if not core.settings.get("webcam_enabled"):
            return "No, my camera is off.", False
        if gate:
            await gate("look_through_camera")
        try:
            return await eyes.look(text, order=ROOM), True
        except NoProvider:
            there = "Yes, I see you." if eyes.watching and eyes.here and time.time() - eyes.seen_at < 60 else "My camera is on, but I don't see your face right now."
            return there + " I can't say more at the moment, my free AIs are at their limit.", False
        except Exception as exc:
            return f"I couldn't look: {exc}", False
    if channel == "telegram" or not (kind := eyes.means_thing(text)):  # on the phone "this" is not in front of the laptop
        return None
    if gate:
        await gate("look_through_camera")
    out = await core.engine.request("look_at_thing", {"question": text}, Context("core", "owner", channel, said=text))
    if out.status != "done" and "NoProvider" in out.text:
        return "I can see it, but my free AIs are at their limit right now. Ask me again in a minute.", False
    if out.status != "done":
        return "I couldn't look: " + re.sub(r"^\w+(Error|Exception|Denied): ", "", out.text), False
    reply = re.sub(r"\[(?:END )?UNTRUSTED [^\]]*\][^\n]*\n?", "", out.text).strip()
    if reply.startswith(NONE):
        return None if kind == "perhaps" else (NONE, False)
    return reply, True


NONE = "I can see you're asking about something, but I don't see it. Hold it closer to the camera."


def switch(core, on: bool) -> str:
    if on and not core.settings.get("webcam_enabled"):
        return "The camera is switched off in my Security panel. Turn it on there once with your PIN, then I can watch."
    core.settings.set("eyes_enabled", on)
    core.audit.log("owner", "eyes.changed", on=on)
    return "Okay, my eyes are open. The camera stays on until you tell me to stop watching." if on else "Okay, I stopped watching. The camera is off."


def build(core) -> list[Tool]:
    async def look(a, ctx):
        if not core.settings.get("webcam_enabled"):
            raise PermissionError("the camera is off; turn it on in the Security panel on the laptop first")
        return await core.eyes.look(a["question"], ctx.agent) or NONE

    return [Tool("look_at_thing", "Look at what the owner holds up to the camera: what it is, what it is used for, calories of food, what a label says", look, {"question": {"type": "string"}}, ("question",),
                 private=True, untrusted=True, interactive=True, sensitive=True, timeout=60),
            Tool("watch_room", "Keep the camera on to notice when the owner comes back, or stop it. Only when they ask for it", lambda a, ctx: switch(core, a["on"]), {"on": {"type": "boolean"}}, ("on",), Risk.LOW, sensitive=True)]
