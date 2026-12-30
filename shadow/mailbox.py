"""Mails without a Google connection: Gmail is opened in the owner's own browser, and she reads the list that is on the screen. Nothing is opened, sent or marked."""
from __future__ import annotations

import asyncio
import re

from .actions import Context
from .gateway import NoProvider
from .hands import BROWSERS, closed
from .security import wrap_untrusted

_M = r"\b(?:g ?|e-?)?mails?\b|\binbox\b"
READ = re.compile(rf"(?is)(?=.*(?:{_M}))(?=.*\b(?:read|check|what(?:'s|s| is| are)?|which|tell me|any|summari[sz]e|look at|see|padh\w*|dekh\w*)\b).{{6,220}}")
NOT = re.compile(r"(?i)\b(?:send|write|draft|reply|compose|connect|sign ?in|log ?in|set ?up|my mail (?:id|address)|e?mail (?:id|address)|don'?t|do not|why|how (?:do|can|to)|remind|delete|forward|this mail|that mail|classroom|when(?:ever)?|every (?:day|morning))\b")
GMAIL = "https://mail.google.com/mail/u/0/#inbox"


# Without one of these, "any new mails?" gets an answer but opens nothing.
OPENS = re.compile(r"(?i)\b(?:open|chrome|browser|gmail|screen|tab|read|padh\w*)\b")


async def direct(core, text: str, channel: str, gate=None) -> str:
    if not READ.fullmatch(text) or NOT.search(text) or core.google.status("gmail") == "connected":
        return ""
    if not OPENS.search(text):
        return "Gmail is not connected yet. Say open Chrome and read my mails, and I read them from the page."
    if gate:
        await gate("read_page")
    ctx = Context("core", "owner", channel, said=text)
    out = await core.engine.request("open_website", {"url": GMAIL}, ctx)
    if out.status != "done":
        return f"I couldn't open Gmail: {out.text[:150]}"
    title = page = ""
    for _ in range(10):
        await asyncio.sleep(1.2)
        handle, program, title = await asyncio.to_thread(core.hands.front)
        if not handle:
            return "The laptop is locked, so I can't see your mails."
        if program not in BROWSERS or closed(program, title):
            continue
        if re.search(r"(?i)sign in|choose an account|accounts\.google", title):
            return "Gmail is open, but it wants you to sign in. Do that once in Chrome, then ask me again."
        if re.search(r"(?i)gmail|inbox|mail", title):
            try:
                page = await asyncio.to_thread(core.hands.page, handle, 9000)
            except OSError:
                page = ""
            if len(page) > 300:
                break
    if len(page) <= 300:
        return "I opened Gmail, but I can't read the list yet. If it asks you to sign in, do that once and ask me again."
    ask = [{"role": "system", "content": "You read the mail list on a screen for its owner. Say in plain spoken sentences who wrote and what about, the newest first, at most five, and which one needs them soon. If they asked for the newest one only, tell only that. Only what stands there; never invent a mail. Leave out menus, adverts and one-time codes. No greeting, no lists, no links. If the text shows no mails, say that."},
           {"role": "user", "content": f"They asked: {text}\n\n" + wrap_untrusted("Gmail page", page)}]
    try:
        told = (await core.gateway.chat(ask, agent="core", purpose="voice", private=True, max_tokens=400))["content"].strip()
    except NoProvider as exc:
        return f"Gmail is open, but I can't read it out right now: {exc.reason}."
    return told[:1200] or "Gmail is open, but I couldn't make out any mails."
