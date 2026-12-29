"""Visible Chrome window (or Edge, if the owner asks) for websites, in its own profile, separate from the owner's browser.

Reading and following plain links is free. Pressing anything else always needs approval, and the
approval holds only while the page and its form are exactly as shown. Each agent has its own tab.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from pathlib import Path

from .actions import Risk, Tool
from .config import data_dir
from .security import resolve_public
from .tools_web import named

PROGRAMS = {"chrome": ("chrome", "Google/Chrome/Application/chrome.exe"), "edge": ("msedge", "Microsoft/Edge/Application/msedge.exe")}


def program(settings=None) -> tuple[str, str]:
    """(name, path) of the browser the owner chose. Edge, which Windows always has, only if that one is not installed."""
    chosen = settings.get("browser", "chrome") if settings else "chrome"
    for name in dict.fromkeys((chosen if chosen in PROGRAMS else "chrome", "edge")):
        for root in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            path = Path(os.environ.get(root, "C:/")) / PROGRAMS[name][1]
            if path.exists():
                return name, str(path)
    raise FileNotFoundError("neither Chrome nor Edge was found")


S, I = {"type": "string"}, {"type": "integer"}
FIND = """() => {
  const seen = [];
  for (const e of document.querySelectorAll('a[href],button,input:not([type=hidden]),select,textarea,[role=button],[contenteditable=true]')) {
    const box = e.getBoundingClientRect();
    if (!box.width || !box.height || getComputedStyle(e).visibility === 'hidden') continue;
    e.setAttribute('data-shadow', seen.length);
    const link = e.tagName === 'A' && /^https?:/.test(e.href) && !e.hasAttribute('onclick') && !e.hasAttribute('role') && !e.hasAttribute('download');
    seen.push({n: seen.length, kind: link ? 'link' : (e.type || e.tagName).toLowerCase(), text: (e.innerText || e.placeholder || e.ariaLabel || e.name || '').trim().slice(0, 80), href: link ? e.href : ''});
    if (seen.length >= 150) break;
  }
  return seen;
}"""


# Password fields are left out: their contents must not be stored, not even as a hash.
FORM = """() => [...document.querySelectorAll('input,textarea,select')].filter(e => e.type !== 'password').map(e =>
  [e.type, e.name || e.placeholder || e.type, ['checkbox', 'radio'].includes(e.type) ? String(e.checked) : e.value, e.form ? e.form.action : ''])"""


class Browser:
    def __init__(self, headless: bool = False, check=resolve_public, settings=None) -> None:
        self.settings = settings
        self.headless, self.check = headless, check
        self._play = self._context = None
        self.tabs: dict[str, object] = {}
        self.found: dict[str, list[dict]] = {}
        self.used = 0.0
        self.lock = asyncio.Lock()

    async def page(self, agent: str):
        if self._context is None:
            from playwright.async_api import async_playwright
            self._play = await async_playwright().start()
            name, _ = program(self.settings)
            folder = "browser-profile" if name == "edge" else f"browser-profile-{name}"  # two browsers must never share one profile
            self._context = await self._play.chromium.launch_persistent_context(str(data_dir() / folder), channel=PROGRAMS[name][0], headless=self.headless, accept_downloads=False)
            await self._context.route("**/*", self._filter)
            self._context.on("close", lambda *_: setattr(self, "_context", None))
            self.tabs, self.found = {}, {}
        self.used = time.monotonic()
        tab = self.tabs.get(agent)
        if tab is None or tab.is_closed():
            unused = [p for p in self._context.pages if p not in self.tabs.values()]
            self._claim(agent, unused[0] if unused else await self._context.new_page())
        return self.tabs[agent]

    def _claim(self, agent: str, tab) -> None:
        self.tabs[agent] = tab
        self.found[agent] = []
        tab.on("popup", lambda new: self._claim(agent, new))

    async def _filter(self, route) -> None:
        """Keep pages away from this laptop and the home network."""
        url = route.request.url
        if url.startswith(("data:", "blob:", "about:")):
            await route.continue_()
            return
        try:
            await asyncio.to_thread(self.check, url)
            await route.continue_()
        except ValueError:
            await route.abort()

    def item(self, agent: str, number: int) -> dict:
        found = self.found.get(agent, [])
        return found[number] if 0 <= number < len(found) else {}

    async def describe(self, agent: str) -> str:
        page = await self.page(agent)
        await page.wait_for_load_state("domcontentloaded")
        items = self.found[agent] = await page.evaluate(FIND)
        text = (await page.evaluate("() => document.body ? document.body.innerText : ''"))[:9000]
        return f"{await page.title()}\n{page.url}\n\n{text}\n\nElements:\n" + "\n".join(f"[{i['n']}] {i['kind']}: {i['text']}" for i in items)

    async def target(self, agent: str, number: int):
        page = await self.page(agent)
        if not self.item(agent, number):
            raise LookupError("no such element; read the page again")
        return page, page.locator(f'[data-shadow="{number}"]').first

    async def close(self) -> None:
        if self._context:
            await self._context.close()
        if self._play:
            await self._play.stop()
        self._context = self._play = None
        self.tabs, self.found = {}, {}


def build(core, browser: Browser | None = None) -> list[Tool]:
    b = core.browser = browser or Browser(settings=getattr(core, "settings", None))

    async def open_page(a, ctx):
        if getattr(core, "principal", "owner") != "owner":
            raise PermissionError("the browser stays closed in Guest Mode")
        if re.match(r"(?i)https?://(?:www\.)?(?:google\.[a-z.]+|bing\.com)/(?:search|sorry)", a["url"]):
            raise ValueError("search pages only show a robot check here. Use web_search instead, then open one of its results")
        await asyncio.to_thread(b.check, a["url"])
        async with b.lock:
            await (await b.page(ctx.agent)).goto(a["url"], timeout=30000, wait_until="domcontentloaded")
            return await b.describe(ctx.agent)

    async def choose(a, ctx):
        name = a["name"].lower().replace("google", "").replace("microsoft", "").strip()
        if name not in PROGRAMS:
            raise ValueError("SHADOW can use Chrome or Edge")
        async with b.lock:
            core.settings.set("browser", name)
            await b.close()  # the next page opens in the new one
        return f"{name.title()} is used from now on. SHADOW's own window changes the next time it is opened."

    async def read(a, ctx):
        async with b.lock:
            return await b.describe(ctx.agent)

    def risk(a, ctx):
        return Risk.READ if b.item(ctx.agent, a["element"]).get("kind") == "link" else Risk.ASK

    def matches(a, ctx) -> dict:
        item = b.item(ctx.agent, a["element"])
        if item.get("text") != a["label"]:
            raise LookupError(f"element {a['element']} is now '{item.get('text')}', not '{a['label']}'")
        return item

    async def preview(a, ctx):
        item, page = matches(a, ctx), await b.page(ctx.agent)
        shown = []
        for kind, name, value, _ in await page.evaluate(FORM):
            if value and value != "false" and kind not in ("submit", "button"):
                shown.append(f"{name}{' (hidden)' if kind == 'hidden' else ''}: {value[:300]}{' ... (cut)' if len(value) > 300 else ''}")
        return f"Press '{item['text']}' ({item['kind']}) on\n{page.url}\n\nFilled in on this page:\n" + ("\n".join(shown) or "nothing")

    def digest(*seen) -> str:
        return hashlib.sha256(json.dumps(seen).encode()).hexdigest()

    async def form_state(a, ctx) -> str:
        page = await b.page(ctx.agent)
        return digest(page.url, b.item(ctx.agent, a["element"]), await page.evaluate(FORM))

    async def field_state(a, ctx) -> str:
        return digest((await b.page(ctx.agent)).url, b.item(ctx.agent, a["element"]))

    async def fill_preview(a, ctx):
        item = b.item(ctx.agent, a["element"])
        return f"Type into '{item.get('text', '?')}' ({item.get('kind', '?')}) on\n{(await b.page(ctx.agent)).url}\n\n{a['text']}"

    async def click(a, ctx):
        async with b.lock:
            page, spot = await b.target(ctx.agent, a["element"])
            item = matches(a, ctx)
            if not ctx.approved:
                # Go to the address instead of clicking, so the page's own scripts cannot turn a "link" into an action.
                await asyncio.to_thread(b.check, item["href"])
                await page.goto(item["href"], timeout=30000, wait_until="domcontentloaded")
                return await b.describe(ctx.agent)
            if page.url != a["page"] or await form_state(a, ctx) != ctx.bound:
                raise RuntimeError("the page changed after you were asked, so nothing was pressed")
            await spot.click(timeout=8000)
            await page.wait_for_timeout(800)
            return await b.describe(ctx.agent)

    async def fill(a, ctx):
        async with b.lock:
            page, spot = await b.target(ctx.agent, a["element"])
            if ctx.approved and await field_state(a, ctx) != ctx.bound:
                raise RuntimeError("the page changed after you were asked, so nothing was typed")
            if await spot.get_attribute("type") == "password":
                raise PermissionError("the owner must type passwords")
            tag = await spot.evaluate("e => e.tagName")
            await (spot.select_option(label=a["text"]) if tag == "SELECT" else spot.fill(a["text"], timeout=8000))
            return "Filled in. Nothing was submitted."

    async def close(a, ctx):
        async with b.lock:
            tab = b.tabs.pop(ctx.agent, None)
            if tab and b.tabs:  # other agents are still using theirs
                await tab.close()
            else:
                await b.close()
        return "Browser closed."

    return [
        Tool("choose_browser", "Change which browser SHADOW uses, chrome or edge; only when the owner asks for that", choose, {"name": S}, ("name",), Risk.LOW, interactive=True),
        Tool("browser_open", "Open a web page in SHADOW's own browser window and list its elements", open_page, {"url": S}, ("url",), network=True, untrusted=True, private=True, safe_target=lambda a, ctx: named(a["url"], ctx), timeout=60),
        Tool("browser_read", "Read the current page and its numbered elements again", read, untrusted=True, private=True, timeout=40),
        Tool("browser_click", "Press an element on the current page", click, {"element": I, "label": {**S, "description": "exact text of the element"}, "page": {**S, "description": "current page address"}},
             ("element", "label", "page"), risk, network=True, untrusted=True, private=True, sensitive=True, preview=preview, snapshot=form_state, needs_ctx=True, timeout=60, consequence="Buttons can submit, send or change things on that site."),
        Tool("browser_fill", "Fill in a field without submitting", fill, {"element": I, "text": S}, ("element", "text"), Risk.LOW, network=True, preview=fill_preview, snapshot=field_state, needs_ctx=True, timeout=30),
        Tool("browser_close", "Close SHADOW's browser window", close, risk=Risk.LOW, taint_safe=True),
    ]
