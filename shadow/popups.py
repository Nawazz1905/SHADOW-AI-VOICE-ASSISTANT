"""Pop-ups while the owner is away: their phone gets a picture with the buttons, and only the button they tap is pressed.

Out of reach on purpose, whatever is tapped: Claude's and SHADOW's own windows, passwords, money, and Windows security questions.
"""
from __future__ import annotations

import asyncio
import ctypes
import io
import logging
import re
import time
from ctypes import wintypes

from .hands import MONEY, closed
from .security import redact

log = logging.getLogger(__name__)
AWAY, LASTS = 120, 1800
NEVER = re.compile(r"(?i)\b(claude|anthropic|smart ?screen|defender|firewall|unknown publisher|administrator|make changes to your device|virus|malware|threat|password|passcode|passphrase|\bpin\b|otp|verification code|security key|certificate|bitlocker|recovery key|licen[cs]e agreement)\b")
ASK = re.compile(r"(?i)\W*(?:(?:hey |ok )?shadow\W+)?(?:(?:is there |are there |any(?:thing)? |what(?:'?s| is) |show (?:me )?(?:the |any )?|check (?:for )?(?:the |any )?)+(?:any |the |a )?(?:pop.?ups?|popped up|popping up|dialogs?)(?: (?:on|in) (?:my |the )?(?:screen|laptop))?(?: now| there)?)\W*")
SWITCH = re.compile(r"(?i)\W*(?:(?:hey |ok )?shadow\W+)?(?:(?P<off>stop|don'?t|turn off|no more)|(?P<on>start|turn on))\s+(?:send(?:ing)?|forward(?:ing)?)?\s*(?:me )?(?:the |my )?pop.?ups?(?: (?:to|on) (?:my )?(?:phone|telegram))?\W*")


class Screen:
    """Windows itself. Tests use a stand-in."""

    def idle(self) -> float:
        info = (ctypes.c_uint * 2)(8, 0)
        ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
        return ((ctypes.windll.kernel32.GetTickCount() - info[1]) & 0xFFFFFFFF) / 1000

    def dialogs(self) -> list[int]:
        """Real dialog windows. A box drawn inside a web page or an app's own window is not one of them."""
        user, out = ctypes.windll.user32, []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def each(handle, _):
            name = ctypes.create_unicode_buffer(64)
            user.GetClassNameW(handle, name, 64)
            if user.IsWindowVisible(handle) and not user.IsIconic(handle) and name.value == "#32770":
                out.append(handle)
            return len(out) < 12
        user.EnumWindows(each, 0)
        return out

    def about(self, handle: int) -> str:
        title = ctypes.create_unicode_buffer(300)
        ctypes.windll.user32.GetWindowTextW(handle, title, 300)
        return title.value

    def picture(self, handle: int) -> bytes:
        from PIL import ImageGrab
        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        box = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(handle, ctypes.byref(box))
        data = io.BytesIO()
        ImageGrab.grab((box.left, box.top, box.right, box.bottom), all_screens=True).convert("RGB").save(data, "PNG")
        return data.getvalue()

    def raise_it(self, handle: int) -> bool:
        from .tools_pc import _to_front
        return bool(_to_front(handle))


class Popups:
    def __init__(self, core) -> None:
        self.core, self.screen = core, Screen()
        self.seen: dict[int, tuple] = {}   # what was already told, by window
        self.asked: dict[str, dict] = {}   # what may still be pressed
        self._first: dict[int, float] = {}

    def look(self, handle: int) -> dict | None:
        """What the pop-up says and offers; None when it is out of reach or nothing to decide."""
        hands = self.core.hands
        program, title = hands.name(handle), self.screen.about(handle)
        if not program or closed(program, title):
            return None
        things = hands.things(handle)
        if any(t.secret for t in things):
            return None
        said = " ".join(dict.fromkeys(t.name for t in things if t.kind in ("text", "document", "link") and t.name))[:900]
        whole = " ".join([program, title, said, *(t.name for t in things)])
        if NEVER.search(whole) or MONEY.search(whole):
            return None
        names = [t.name for t in things if t.kind == "button" and t.name and not re.fullmatch(r"(?i)close|minimi[sz]e|maximi[sz]e|help|more|show more|details?", t.name)]
        if not names or len(names) > 6 or len(set(names)) != len(names) or any(t.kind in ("field", "combobox") for t in things):  # a form or a file window is no question
            return None
        return {"handle": handle, "program": program, "title": title[:120], "said": said, "buttons": names, "same": (program, title, said, tuple(names))}

    async def tell(self, pop: dict) -> None:
        import secrets
        key = secrets.token_hex(6)
        self.asked = {k: v for k, v in self.asked.items() if time.time() - v["at"] < LASTS and v["handle"] != pop["handle"]}
        self.asked[key] = pop | {"at": time.time()}
        shown = f"{': ' + pop['title'] if pop['title'] else ''}\n\n{pop['said'][:600]}" if self.core.settings.get("telegram_details") else ". Private details stay on the laptop."
        text = redact(f"A pop-up from {pop['program']} is waiting{shown}\n\nI press only what you tap.")
        rows = [[{"text": name[:40], "callback_data": f"pop:{key}:{n}"}] for n, name in enumerate(pop["buttons"])] + [[{"text": "Leave it", "callback_data": f"pop:{key}:x"}]]
        image = None
        if self.core.settings.get("telegram_details"):
            try:
                image = await asyncio.to_thread(self.screen.picture, pop["handle"])
            except Exception as exc:
                log.info("no picture of the pop-up: %s", exc)
        await self.core.telegram.offer(text, rows, image)
        self.core.audit.log("system", "popup.sent", program=pop["program"])

    async def scan(self, away: float = AWAY) -> int:
        """New pop-ups go to the phone. away: how long nobody touched the laptop; 0 when the owner asks."""
        core = self.core
        if core.engine.locked or getattr(core, "principal", "owner") != "owner" or not core.telegram or getattr(core.telegram, "state", "") != "connected" or not core.auth.devices():
            return 0
        handles = await asyncio.to_thread(self.screen.dialogs)
        self.seen = {h: v for h, v in self.seen.items() if h in handles}
        self._first = {h: self._first.get(h, time.monotonic()) for h in handles}
        if away and await asyncio.to_thread(self.screen.idle) < away:
            return 0
        told = 0
        for handle in handles:
            if away and time.monotonic() - self._first[handle] < 2.5:
                continue  # it may only flash up
            pop = await asyncio.to_thread(self.look, handle)
            if not pop or away and self.seen.get(handle) == pop["same"]:
                continue
            self.seen[handle] = pop["same"]
            await self.tell(pop)
            told += 1
        return told

    async def press(self, key: str, choice: str) -> str:
        pop = self.asked.pop(key, None)
        if not pop or time.time() - pop["at"] > LASTS:
            return "That pop-up question has expired. Ask me: any pop-ups?"
        if choice == "x":
            return "Okay, I'm leaving it."
        if self.core.engine.locked or not choice.isdigit() or int(choice) >= len(pop["buttons"]):
            return "I can't press that now."
        name, handle = pop["buttons"][int(choice)], pop["handle"]
        now = await asyncio.to_thread(self.look, handle) if handle in await asyncio.to_thread(self.screen.dialogs) else None
        if not now:
            return "That pop-up is already gone, so I pressed nothing."
        if now["same"] != pop["same"]:
            return "The pop-up changed since I sent it, so I pressed nothing. Ask me: any pop-ups?"
        await asyncio.to_thread(self.screen.raise_it, handle)
        await asyncio.sleep(0.4)
        hands = self.core.hands
        button = next((t for t in await asyncio.to_thread(hands.things, handle) if t.kind == "button" and t.name == name), None)
        if not button:
            return "I couldn't find that button any more, so I pressed nothing."
        try:
            await asyncio.to_thread(hands.click, handle, button.middle)
        except Exception as exc:
            return f"I couldn't press it: {exc}."
        self.core.audit.log("owner", "popup.pressed", program=pop["program"], button=name[:40])
        await asyncio.sleep(1)
        gone = handle not in await asyncio.to_thread(self.screen.dialogs)
        return f"Pressed \"{name}\"." + (" The pop-up is gone." if gone else " It is still open, so it may need something else. Send: screenshot")

    async def run(self) -> None:
        while True:
            await asyncio.sleep(6)
            if not self.core.settings.get("popups_to_phone"):
                continue
            try:
                await self.scan()
            except ConnectionError as exc:
                log.info("a pop-up could not be sent: %s", exc)
            except Exception:
                log.exception("looking for pop-ups failed")
                await asyncio.sleep(60)


async def direct(core, text: str) -> str:
    if len(text) > 100:
        return ""
    if m := SWITCH.fullmatch(text):
        core.settings.set("popups_to_phone", bool(m["on"]))
        return "Okay, while you're away I send pop-ups to your phone." if m["on"] else "Okay, no more pop-ups on your phone."
    if ASK.fullmatch(text):
        if not core.telegram or getattr(core.telegram, "state", "") != "connected":
            return "Telegram isn't connected, so I can't send pop-ups."
        n = await core.popups.scan(0)
        return f"Sent {'it' if n == 1 else f'{n} of them'} to your phone with the buttons." if n else "No pop-up I may handle is open. Claude, passwords, payments and Windows security stay with you."
    return ""
