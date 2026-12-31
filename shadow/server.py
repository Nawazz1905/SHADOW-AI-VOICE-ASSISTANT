"""Local HUD server. Loopback only, one-time login codes, same-origin checks."""
from __future__ import annotations

import asyncio
import datetime as dt
import hmac
import json
import logging
import os
import secrets
import sqlite3
import subprocess
import threading
import time
from pathlib import Path

from aiohttp import WSMsgType, web

from .actions import Denied
from .agents import AGENTS
from .browser import program
from .config import data_dir
from .google_tools import NAMES, SCOPES
from .owner import PHRASES
from .voice import Talk
from .winaudio import microphone

log = logging.getLogger("shadow.server")
UI = Path(__file__).parent / "ui"
CSP = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"


class NeedPin(PermissionError):
    """The HUD answers this by asking for the PIN and sending the command again."""


def window_there(title: str) -> bool:
    import ctypes
    return bool(ctypes.windll.user32.FindWindowW(None, title))


def own_windows() -> list[int]:
    from .hands import BROWSERS
    from .tools_pc import _program, _windows
    return [h for h, t in _windows() if t == "SHADOW" and _program(h).removesuffix(".exe") in BROWSERS]


def bring_new(old: list[int], seconds: float = 12) -> bool:
    """A window that was just opened often stays behind the others. The dead ones are closed once the new one is there."""
    import ctypes

    from .tools_pc import _to_front
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if new := [h for h in own_windows() if h not in old]:
            for handle in old:
                ctypes.windll.user32.PostMessageW(ctypes.c_void_p(handle), 0x0010, 0, 0)
            time.sleep(.3)
            return _to_front(new[0])
        time.sleep(.25)
    return False


def front(title: str) -> bool:
    """Bring the window with exactly this title to the front."""
    import ctypes
    user = ctypes.windll.user32
    user.FindWindowW.restype = ctypes.c_void_p
    if not (window := user.FindWindowW(None, title)):
        return False
    if user.IsIconic(ctypes.c_void_p(window)):
        user.ShowWindow(ctypes.c_void_p(window), 9)
    from .tools_pc import _to_front
    return _to_front(window)  # looked at afterwards: Windows often refuses the first time


def hide(close: bool) -> bool:
    """Close or minimize SHADOW's own window. SHADOW itself keeps running and listening."""
    import ctypes
    user = ctypes.windll.user32
    user.FindWindowW.restype = ctypes.c_void_p
    if not (window := user.FindWindowW(None, "SHADOW")):
        return True
    user.PostMessageW(ctypes.c_void_p(window), 0x0112, 0xF060 if close else 0xF020, 0)
    for _ in range(20):
        time.sleep(0.1)
        if not user.IsWindow(ctypes.c_void_p(window)) or user.IsIconic(ctypes.c_void_p(window)):
            return True
    return False


REFUSALS = (Denied, OSError, ValueError, LookupError, RuntimeError, TypeError, AttributeError, ArithmeticError, sqlite3.Error)
NO_PIN_YET = ("state", "pin", "lockdown", "say_stop")
FOR_GUESTS = ("state", "chat", "guest_off", "unlock", "lockdown", "say_stop", "wake")
PIN_LASTS = 300  # seconds before the PIN is asked for again


class Server:
    def __init__(self, core, telegram, voice) -> None:
        self.core, self.telegram, self.voice = core, telegram, voice
        self.port = core.settings.get("port")
        self.session, self.ipc = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        self._codes: dict[str, float] = {}
        self._pin_until = 0.0
        self._sockets: dict[web.WebSocketResponse, asyncio.Queue] = {}
        self.stopping = asyncio.Event()
        core.restart = self.restart
        core.watchers.append(self._push)
        core.show_window, core.hide_window = self.show, hide
        self.app = web.Application(middlewares=[self._guard], client_max_size=2_000_000)
        self.app.on_shutdown.append(self._close_sockets)
        self.app.add_routes([web.get("/", self._page), web.get("/open", self._open), web.get("/hud.js", self._asset), web.get("/hud.css", self._asset), web.get("/board.js", self._asset), web.get("/scene.js", self._asset), web.get("/scene.css", self._asset), web.get("/stage.js", self._asset), web.get("/stage.css", self._asset), web.get("/board.css", self._asset),
                             web.get("/ws", self._socket), web.post("/api", self._api), web.post("/ipc", self._ipc), web.get("/oauth/google", self._oauth)])

    # -- protection --------------------------------------------------------
    @web.middleware
    async def _guard(self, request: web.Request, handler):
        hosts = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}
        if request.host not in hosts:  # stops DNS rebinding
            raise web.HTTPForbidden()
        origin = request.headers.get("Origin")
        if origin and origin not in {f"http://{h}" for h in hosts}:
            raise web.HTTPForbidden()
        response = await handler(request)
        if not response.prepared:
            response.headers.update({"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
        return response

    def _signed_in(self, request: web.Request) -> bool:
        return self._same(request.cookies.get("shadow", ""), self.session)

    @staticmethod
    def _same(given: str, real: str) -> bool:
        return hmac.compare_digest(given.encode("utf-8", "surrogateescape"), real.encode())

    @staticmethod
    async def _body(request: web.Request) -> dict:
        try:
            body = await request.json()
        except (ValueError, UnicodeError, LookupError, RecursionError):
            body = None
        if not isinstance(body, dict) or not isinstance(body.get("cmd"), str):
            raise web.HTTPBadRequest(text="not a SHADOW request")
        return body

    @staticmethod
    def _why(exc: Exception) -> str:
        if isinstance(exc, KeyError):
            return f"missing: {exc.args[0] if exc.args else 'a value'}"
        return "that request was not understood" if isinstance(exc, (TypeError, AttributeError, ArithmeticError, sqlite3.Error)) else str(exc) or type(exc).__name__

    def login_url(self) -> str:
        code = secrets.token_urlsafe(24)
        self._codes[code] = time.time() + 45
        return f"http://127.0.0.1:{self.port}/open?code={code}"

    def show(self) -> None:
        """Bring the window to the front, or open it."""
        if self._sockets and window_there("SHADOW"):
            return front("SHADOW")
        old = own_windows()  # from before a restart: still there, but no longer connected
        self.open_hud()
        if not os.environ.get("SHADOW_NO_WINDOW"):
            threading.Thread(target=bring_new, args=(old,), daemon=True, name="window").start()

    def open_hud(self) -> None:
        if os.environ.get("SHADOW_NO_WINDOW"):  # automated tests
            return
        name, exe = program(self.core.settings)
        profile = data_dir() / ("hud-profile" if name == "edge" else f"hud-profile-{name}")
        subprocess.Popen([exe, f"--app={self.login_url()}", f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check", "--disable-extensions",
                          "--disable-component-extensions-with-background-pages", "--disable-sync", "--disable-background-mode", "--disable-background-networking",
                          "--disable-component-update", "--disable-default-apps", "--renderer-process-limit=1",
                          "--disable-features=msEdgeSidebarV2,msHubApps,msStartupBoost,msEdgeShoppingUI,msUndersideButton,msCopilot,Translate,msImplicitSignin,SpareRendererForSitePerProcess", "--window-size=1360,860"], creationflags=subprocess.CREATE_NO_WINDOW)

    async def _open(self, request):
        if self._codes.pop(request.query.get("code", ""), 0) < time.time():
            raise web.HTTPForbidden(text="This link was already used. Open SHADOW from the floating core or the Start menu.")
        response = web.HTTPFound("/")
        response.set_cookie("shadow", self.session, httponly=True, samesite="Strict")
        raise response

    async def _page(self, request):
        if not self._signed_in(request):
            raise web.HTTPForbidden(text="Open SHADOW from the floating core or the Start menu.")
        return web.FileResponse(UI / "index.html")

    async def _asset(self, request):
        return web.FileResponse(UI / request.path.lstrip("/"))

    def restart(self) -> bool:
        from . import selfcare
        if not selfcare.installed():
            return False
        selfcare.again()
        asyncio.get_running_loop().call_later(5, self.stopping.set)  # time to say so first
        return True

    async def _ipc(self, request):
        if not self._same(request.headers.get("X-Shadow", ""), self.ipc):
            raise web.HTTPForbidden()
        body = await self._body(request)
        if body["cmd"] == "open":
            self.open_hud()
        elif body["cmd"] == "stop":
            self.stopping.set()
        elif body["cmd"] == "circle":
            return web.json_response({"text": await self.core.circle.begin()})
        elif body["cmd"] in ("chat", "wake", "say_stop", "state"):
            try:
                return web.json_response(await self.command(body["cmd"], body))
            except REFUSALS as exc:
                return web.json_response(self._why(exc) if body["cmd"] == "chat" else {"error": self._why(exc)})
        return web.json_response({"ok": True})

    async def _oauth(self, request):
        try:
            account = await self.core.google.finish(request.query.get("state", ""), request.query.get("code", ""))
            who = self.core.google.address(account)
            return web.Response(text=f"{NAMES[account]} is connected{f' as {who}' if who else ''}. You can close this tab.")
        except Exception as exc:
            return web.Response(status=400, text=f"Not connected: {exc}")

    # -- live updates ------------------------------------------------------
    def _push(self, kind: str, data) -> None:
        if self.core.principal != "owner" and kind not in ("core", "level", "mode", "online"):
            return
        for box in self._sockets.values():
            if box.full():
                box.get_nowait()
            box.put_nowait({"kind": kind, "data": data})

    async def _close_sockets(self, app) -> None:
        """An open HUD window would otherwise hold up the shutdown for a minute."""
        for ws in list(self._sockets):
            await ws.close(code=1001)

    async def _socket(self, request):
        if not self._signed_in(request) or not request.headers.get("Origin"):
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        box = self._sockets[ws] = asyncio.Queue(maxsize=300)

        async def pump():
            while True:
                await ws.send_json(await box.get(), dumps=lambda v: json.dumps(v, default=str))
        sender = asyncio.create_task(pump())
        try:
            async for message in ws:
                if message.type == WSMsgType.ERROR:
                    break
        finally:
            sender.cancel()
            self._sockets.pop(ws, None)
        return ws

    async def _api(self, request):
        if not self._signed_in(request) or not request.headers.get("Origin"):
            raise web.HTTPForbidden()
        body = await self._body(request)
        try:
            return web.json_response({"ok": True, "data": await self.command(body["cmd"], body)}, dumps=lambda v: json.dumps(v, default=str))
        except REFUSALS as exc:
            return web.json_response({"ok": False, "error": self._why(exc), "need_pin": isinstance(exc, NeedPin)})

    # -- commands ----------------------------------------------------------
    async def command(self, cmd: str, a: dict):
        core = self.core
        was_owner = core.principal == "owner"
        if not was_owner and cmd not in FOR_GUESTS:
            raise PermissionError("Guest Mode is on")
        if not core.auth.has_pin and cmd not in NO_PIN_YET:
            raise PermissionError("Set a PIN in the HUD first. Until then SHADOW stays closed.")
        handler = getattr(self, f"do_{cmd}", None)
        if not handler or not cmd.isidentifier():
            raise ValueError("unknown command")
        result = handler(a)
        result = await result if asyncio.iscoroutine(result) else result
        if was_owner and core.principal != "owner" and cmd not in ("guest_on", "chat", "lockdown"):
            raise PermissionError("Guest Mode is on")  # switched on while this was being worked out
        return result

    def do_state(self, a):
        core, voice = self.core, self.core.settings.get("voice")
        mode = "lockdown" if core.engine.locked else "guest" if core.principal != "owner" else "danger" if voice["danger_mode"] else "base"
        base = {"mode": mode, "online": core.online, "has_pin": core.auth.has_pin, "voice": {**voice, "state": self.voice.state, "error": self.voice.error, "timing": self.voice.timing, "enrolled": bool(self.voice.owner and self.voice.owner.enrolled), "owner_heard": self.voice.last_owner}, "looked": time.time() - core.looked_at < 30}
        if core.principal != "owner":
            return base
        from .tools_pc import system_snapshot
        paused = core.settings.get("paused_agents", [])
        return base | {
            "eyes": {"on": bool(core.settings.get("eyes_enabled")), "state": core.eyes.state, "error": core.eyes.error, "name": core.eyes.name},
            "plan": core.planner.version, "life": core.life.version,
            "panel": core.panel[1] if time.time() - core.panel[0] < 30 else "",  # asked for while the window was closed
            "system": system_snapshot(), "approvals": core.engine.pending(), "tasks": core.tasks.list(60),
            "agents": [{"id": x.id, "name": x.name, "role": x.role, "tools": sorted(x.tools), "paused": x.id in paused, "activity": core.activity.get(x.id, "")} for x in AGENTS.values()],
            "providers": core.gateway.status(), "telegram": {"state": self.telegram.state, "name": self.telegram.name, "details": core.settings.get("telegram_details"), "devices": core.auth.devices()},
            "google": {k: core.google.status(k) for k in SCOPES}, "google_as": {k: core.google.address(k) for k in SCOPES}, "folders": core.settings.get("authorised_folders"),
            "history": core.memory.history("owner", 40), "capacity": core.capacity()[0], "webcam": core.settings.get("webcam_enabled"), "faces": core.faces.names(), "retention_days": core.settings.get("retention_days"), "routines": core.settings.get("routines")}

    async def do_chat(self, a):
        if not a.get("speak"):
            return await self.core.handle(str(a["text"]), "desktop")
        self.voice.interrupt()
        talk = self.voice.talk = Talk(self.voice)
        try:
            reply = await self.core.handle(str(a["text"]), "desktop", on_text=talk.feed)
            if reply.strip() not in talk.fed:
                talk.feed("\n" + reply)
        finally:
            talk.finish()
        return reply

    def do_say_stop(self, a):
        self.voice.interrupt()

    async def do_approve(self, a):
        tool = self.core.engine.tools.get((self.core.engine.get(a["id"]) or {}).get("tool"))
        if verified := bool(tool and tool.always_pin):
            self._pin(a)
        return (await self.core.approve(a["id"], "desktop", a["hash"], verified)).__dict__

    def do_reject(self, a):
        self.core.engine.reject(a["id"], "owner", "desktop")

    def do_life(self, a):
        return self.core.life.page()

    async def do_life_say(self, a):
        """The buttons of the page say the same sentences the owner could say."""
        from .life import direct
        return await direct(self.core, str(a["text"])) or "I didn't understand that. Try: spent 200 on lunch, drank 2 glasses of water, Ravi's birthday is 12 March."

    def do_date_delete(self, a):
        self.core.db.run("DELETE FROM dates WHERE id=?", str(a["id"]))
        self.core.life._changed()

    def do_deck_delete(self, a):
        self.core.db.run("DELETE FROM cards WHERE deck=?", str(a["deck"]))
        self.core.life._changed()

    def do_clock(self, a):
        return self.core.clock.page()

    def do_clock_do(self, a):
        return self.core.clock.do(a)

    def do_stage(self, a):
        return self.core.stage.page()

    def do_board(self, a):
        return self.core.board.page()

    async def do_month(self, a):
        return await self.core.board.month(str(a.get("month") or ""))

    async def do_board_do(self, a):
        return await self.core.board.do(a)

    def do_plan(self, a):
        p = self.core.planner
        day = p.date(str(a.get("day") or "today"))
        monday = day - dt.timedelta(days=day.weekday())
        week = [monday + dt.timedelta(days=i) for i in range(7)]
        return {"today": p.now().date().isoformat(), "now": f"{p.now():%H:%M}", "day": day.isoformat(), "items": p.items(day),
                "week": [{"day": d.isoformat(), "all": len(rows := p.items(d)), "done": sum(r["done"] for r in rows)} for d in week]}

    def do_plan_add(self, a):
        return self.core.planner.add(str(a["title"]), str(a.get("day") or ""), str(a.get("start") or ""), int(a.get("minutes") or 0), a.get("every") or "", int(a.get("remind", 10)))

    def do_plan_change(self, a):
        p, day = self.core.planner, self.core.planner.date(str(a["day"]))
        if a["do"] == "carry":
            return p.carry(day)
        if a["do"] in ("done", "open"):
            return p.tick(str(a["id"]), day, a["do"] == "done")
        if a["do"] == "move":
            return p.move(str(a["id"]), day, str(a.get("to_day") or ""), str(a.get("start") or ""), a.get("minutes"))
        return p.remove(str(a["id"]), day, a["do"] == "delete_all")

    def do_task_cancel(self, a):
        return self.core.cancel_task(a["id"])

    def do_task_resume(self, a):
        self.core.db.run("UPDATE tasks SET status='queued', blocker=NULL WHERE id=? AND status='paused' AND agent!='owner'", a["id"])
        self.core._wake.set()

    def do_task_steps(self, a):
        return self.core.tasks.steps(a["id"])

    def do_task_done(self, a):
        return self.core.db.run("UPDATE tasks SET status='done', progress=100, updated=? WHERE id=? AND agent='owner'", time.time(), a["id"])

    def do_agent_pause(self, a):
        if a["agent"] not in AGENTS or a["agent"] == "core":
            raise ValueError("this agent cannot be paused")
        self.core.pause_agent(a["agent"], bool(a["paused"]))

    def do_activity(self, a):
        return {"steps": self.core.tasks.steps(limit=80), "audit": self.core.audit.recent(120), "intact": self.core.audit.verify() is None,
                "shared": self.core.db.all("SELECT * FROM shared_data ORDER BY id DESC LIMIT 60"),
                "links": self.core.db.all("SELECT a.name AS src,b.name AS dst,e.rel FROM edges e JOIN nodes a ON a.id=e.src JOIN nodes b ON b.id=e.dst WHERE a.kind='agent' AND b.kind='agent'")}

    def do_memories(self, a):
        return self.core.memory.search(a["query"], limit=30) if a.get("query") else self.core.memory.list()

    def do_memory_save(self, a):
        return self.core.memory.remember(a["title"], a["content"], a.get("layer", "personal"), source="owner, in the HUD")

    def do_memory_delete(self, a):
        return self.core.memory.forget(a["id"])

    def do_graph(self, a):
        return self.core.memory.graph()

    def do_projects(self, a):
        return self.core.db.all("SELECT * FROM projects ORDER BY name")

    async def do_scan_projects(self, a):
        from .actions import Context
        return (await self.core.engine.request("discover_projects", {}, Context("core"))).text[:500]

    def do_folder(self, a):
        if not a.get("remove"):
            self._pin(a)
        path = Path(a["path"]).expanduser().resolve(strict=True)
        folders = set(self.core.settings.get("authorised_folders"))
        if a.get("remove"):
            folders.discard(str(path))
        else:
            from .tools_pc import folder_problem
            if problem := folder_problem(path):
                raise PermissionError(f"Not allowed: {problem}. Choose a normal personal folder.")
            folders.add(str(path))
        self.core.settings.set("authorised_folders", sorted(folders))
        self.core.audit.log("owner", "folders.changed", folders=sorted(folders))

    async def do_provider_key(self, a):
        self.core.gateway.set_key(a["id"], a["key"], bool(a.get("free")))
        return await self.core.gateway.test(a["id"])

    async def do_provider_test(self, a):
        return await self.core.gateway.test(a["id"])

    def do_provider_remove(self, a):
        self.core.gateway.remove_key(a["id"])

    def do_provider_set(self, a):
        if a.get("allow_private"):
            self._pin(a)
        changes = {k: a[k] for k in ("allow_private", "enabled", "priority", "daily_cap") if k in a}
        self.core.gateway.configure(a["id"], **changes)

    def do_providers_off(self, a):
        self.core.gateway.disconnect_all("owner")

    async def do_wipe_credentials(self, a):
        self._pin(a)
        self.core.gateway.disconnect_all("owner")
        try:
            tokens = self.core.google.forget(*SCOPES)
        except RuntimeError:  # an unreadable vault must still be wiped
            tokens = []
        self.core.vault.wipe()
        self.telegram.state = "not connected"
        done = all([await self.core.google._revoke(t) for t in tokens])
        self.core.audit.log("owner", "vault.wiped", at_google=done)
        return "All stored keys and sign-ins were deleted." if done else self.core.google.BY_HAND

    def do_telegram_details(self, a):
        if a["on"]:
            self._pin(a)
        self.core.settings.set("telegram_details", bool(a["on"]))
        self.core.audit.log("owner", "telegram.details", on=bool(a["on"]))

    async def do_history_erase(self, a):
        self._pin(a)
        count = await asyncio.to_thread(self.core.memory.erase_history)
        self.core.audit.log("owner", "history.erased", messages=count)
        return count

    async def do_retention(self, a):
        self._pin(a)
        if a["days"] not in (0, 30, 90, 365) or isinstance(a["days"], bool):
            raise ValueError("choose 0, 30, 90 or 365 days")
        self.core.settings.set("retention_days", a["days"])
        self.core.audit.log("owner", "retention.changed", days=a["days"])
        if a["days"]:
            await asyncio.to_thread(self.core.memory.erase_history, time.time() - a["days"] * 86400)

    async def do_backups_purge(self, a):
        self._pin(a)
        count = await asyncio.to_thread(self.core.backups.purge)
        self.core.audit.log("owner", "backups.purged", removed=count)
        return count

    def _pin(self, a):
        """For anything that widens access. One correct PIN covers the next five minutes."""
        if not a.get("pin"):
            if time.monotonic() < self._pin_until:
                return
            raise NeedPin("Enter your PIN to do this")
        if not self.core.auth.check_pin(str(a["pin"]), "desktop"):
            raise PermissionError("wrong PIN, or too many tries; wait 15 minutes")
        self._pin_until = time.monotonic() + PIN_LASTS

    def do_telegram_token(self, a):
        self._pin(a)
        self.core.vault.set("telegram.bot", a["token"])
        self.telegram.state = "connecting"

    def do_telegram_pair(self, a):
        self._pin(a)
        return self.core.auth.new_pairing_code()

    def do_device_revoke(self, a):
        self.core.auth.revoke(a.get("id"), "owner")

    def do_google_client(self, a):
        self._pin(a)
        self.core.google.set_client(a["json"])

    def do_google_connect(self, a):
        self._pin(a)
        subprocess.Popen([program(self.core.settings)[1], self.core.google.begin(a["account"])], creationflags=subprocess.CREATE_NO_WINDOW)

    async def do_google_disconnect(self, a):
        return await self.core.google.disconnect(a["account"])

    def do_voice(self, a):
        if a.get("owner_only") is False:
            self._pin(a)
        a = {k: v for k, v in a.items() if k != "pin"}
        for key in ("wake_enabled", "muted", "danger_mode", "owner_only", "chime"):
            if key in a:
                self.core.settings.set(f"voice.{key}", bool(a[key]))
        self.core.audit.log("owner", "voice.changed", **{k: v for k, v in a.items() if k != "cmd"})

    def do_wake(self, a):
        on = not (self.core.settings.get("voice.wake_enabled") and not self.core.settings.get("voice.muted") and not self.core.silent())
        if on and self.core.principal != "owner":
            raise PermissionError("Guest Mode is on; the microphone can only be turned off")
        if on:
            self.core.db.kv_set("silent_until", 0)  # the button counts more than a mute from the phone
        self.do_voice({"wake_enabled": on, "muted": not on})
        return on

    async def do_mic_unmute(self, a):
        """The owner pressed the button; this changes the setting in Windows."""
        found = await asyncio.to_thread(microphone, True)
        self.core.audit.log("owner", "microphone.unmuted")
        if not found or found["muted"]:
            raise ValueError("Windows did not unmute it. Try the microphone key on the keyboard, or Settings, System, Sound.")
        self.voice.error = ""

    # Enrolment: consent and PIN first, then one phrase at a time. Recordings exist only in this list, in memory.
    def do_enrol_start(self, a):
        self._pin(a)
        if not a.get("consent"):
            raise ValueError("this needs your consent, because a voiceprint is biometric data")
        if not self.voice.owner.available:
            raise ValueError("the voice recognition model is missing; run get_models.py")
        self._phrases = []
        return PHRASES

    async def do_enrol_record(self, a):
        if getattr(self, "_phrases", None) is None:
            raise ValueError("start the enrolment first")
        self._phrases.append(await asyncio.to_thread(self.voice.record))
        return len(self._phrases)

    async def do_enrol_finish(self, a):
        phrases, self._phrases = getattr(self, "_phrases", None) or [], None
        result = await asyncio.to_thread(self.voice.owner.enrol, phrases)
        self.core.audit.log("owner", "voice.enrolled", phrases=len(phrases))
        return result

    def do_enrol_cancel(self, a):
        self._phrases = None

    def do_enrol_delete(self, a):
        self._phrases = None
        self.voice.owner.forget()
        self.core.audit.log("owner", "voice.print_deleted")

    def do_routine(self, a):
        if a["agent"] not in self.core.settings.get("routines"):
            raise ValueError("unknown routine")
        time.strptime(a["time"], "%H:%M")
        self.core.settings.set(f"routines.{a['agent']}", {"enabled": bool(a["enabled"]), "time": a["time"], "goal": str(a["goal"])[:2000]})
        self.core.audit.log("owner", "routine.changed", agent=a["agent"], enabled=bool(a["enabled"]))

    async def do_face_add(self, a):
        self._pin(a)
        if not a.get("consent"):
            raise ValueError("this needs that person's consent, because a faceprint is biometric data")
        if not self.core.settings.get("webcam_enabled"):
            raise ValueError("turn the camera on first; I take five pictures and keep none")
        from .vision import _snapshot
        self.core.looked_at = time.time()
        images = await asyncio.to_thread(_snapshot, self.core, 5)
        await asyncio.to_thread(self.core.faces.remember, str(a["name"]), images)
        self.core.audit.log("owner", "face.remembered")

    def do_face_delete(self, a):
        self.core.faces.forget(str(a.get("name", "")))
        self.core.audit.log("owner", "face.forgotten")

    def do_webcam(self, a):
        if a["on"]:
            self._pin(a)
        self.core.settings.set("webcam_enabled", bool(a["on"]))
        self.core.audit.log("owner", "webcam.changed", on=bool(a["on"]))

    def do_eyes(self, a):
        from .eyes import switch
        return switch(self.core, bool(a["on"]))

    def do_pin(self, a):
        self.core.auth.set_pin(str(a["new"]), str(a.get("current", "")))

    def do_lockdown(self, a):
        self._pin_until = 0
        self.core.lockdown(f"{self.core.principal}@desktop")

    def do_unlock(self, a):
        self.core.unlock(str(a.get("pin", "")))

    def do_guest_on(self, a):
        self._pin_until = 0
        return self.core.guest_on()

    def do_guest_off(self, a):
        self.core.guest_off(str(a.get("pin", "")))

    def do_backups(self, a):
        return [{"name": p.name, "problem": self.core.backups.validate(p)} for p in self.core.backups.list()]

    async def do_backup(self, a):
        return (await asyncio.to_thread(self.core.backups.create)).name

    def do_restore(self, a):
        self._pin(a)
        match = next((p for p in self.core.backups.list() if p.name == a["name"]), None)
        if not match:
            raise LookupError("no such backup")
        self.core.backups.stage_restore(match)
        return "Restart SHADOW to finish restoring."

    async def do_export(self, a):
        self._pin(a)
        folder = data_dir() / "exports"
        folder.mkdir(exist_ok=True)
        return str(await asyncio.to_thread(self.core.backups.export, folder / f"shadow-{time.strftime('%Y%m%d-%H%M%S')}.json"))

    def do_grants(self, a):
        return self.core.db.all("SELECT * FROM grants WHERE revoked IS NULL")

    def do_grant(self, a):
        self._pin(a)
        row = self.core.engine.get(a["id"])
        if not row:
            raise LookupError("no such action")
        # A standing permission covers exactly these arguments, with wildcards made literal.
        args = json.loads(row["args"])
        exact = {k: "".join(f"[{c}]" if c in "*?[" else c for c in str(v)) for k, v in args.items()}
        return self.core.engine.grant(row["agent"], row["tool"], exact, "owner", days=30, note=row["description"], args=args)

    def do_grant_revoke(self, a):
        self.core.engine.revoke(a["id"], "owner")

    async def serve(self) -> web.AppRunner:
        runner = web.AppRunner(self.app, access_log=None, shutdown_timeout=5)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", self.port).start()
        (data_dir() / "ipc.json").write_text(json.dumps({"port": self.port, "key": self.ipc}), "utf-8")
        return runner
