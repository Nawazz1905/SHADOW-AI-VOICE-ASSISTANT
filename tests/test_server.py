import asyncio
import json

import aiohttp
import pytest

from shadow.core import Core
from shadow.server import Server
from shadow.telegram import Telegram
from shadow.voice import Voice


def serve(env, scenario):
    async def go():
        env.settings.set("port", 18765)
        core = Core(env.settings, env.db)
        core.loop, core.voice = asyncio.get_running_loop(), Voice(core)
        server = Server(core, Telegram(core), core.voice)
        runner = await server.serve()
        try:
            async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as web:
                await scenario(core, server, web, "http://127.0.0.1:18765")
        finally:
            await runner.cleanup()
            await core.gateway.close()
    asyncio.run(go())


def test_access_rules(env):
    async def s(core, server, web, url):
        good = {"Origin": url}
        assert (await web.get(url + "/")).status == 403
        assert (await web.post(url + "/api", json={"cmd": "state"}, headers=good)).status == 403
        link = server.login_url()
        page = await web.get(link)
        assert page.status == 200 and "SHADOW" in await page.text() and "script-src 'self'" in page.headers["Content-Security-Policy"]
        assert (await web.get(link)).status == 403  # one use only
        state = await (await web.post(url + "/api", json={"cmd": "state"}, headers=good)).json()
        assert state["ok"] and len(state["data"]["agents"]) == 14
        assert (await web.post(url + "/api", json={"cmd": "state"}, headers={"Origin": "http://evil.example"})).status == 403
        assert (await web.post(url + "/api", json={"cmd": "state"})).status == 403
        assert (await web.get(url + "/", headers={"Host": "evil.example"})).status == 403
        assert (await web.post(url + "/ipc", json={"cmd": "stop"}, headers={"X-Shadow": "wrong"})).status == 403
        assert (await web.get(url + "/ws")).status == 403
    serve(env, s)


def test_guest_and_secrets(env):
    async def s(core, server, web, url):
        await web.get(server.login_url())

        async def api(cmd, **kw):
            return await (await web.post(url + "/api", json={"cmd": cmd, **kw}, headers={"Origin": url})).json()
        core.vault.set("provider.groq", "gsk_" + "z" * 40)
        assert "gsk_" not in json.dumps(await api("state"))
        assert not (await api("pin", new="111111"))["ok"]
        assert (await api("pin", new="482913"))["ok"]
        await api("memory_save", title="Home", content="private")
        assert (await api("guest_on"))["ok"]
        state = (await api("state"))["data"]
        assert state["mode"] == "guest" and "tasks" not in state and "history" not in state
        for cmd in ("memories", "activity", "graph", "approve", "export", "provider_key", "voice", "pin"):
            assert (await api(cmd))["error"] == "Guest Mode is on"
        assert not (await api("guest_off", pin="1"))["ok"] and (await api("guest_off", pin="482913"))["ok"]
        assert (await api("memories"))["data"][0]["content"] == "private"
        for bad in ("C:\\", str(__import__("pathlib").Path.home()), "C:\\Windows"):
            assert not (await api("folder", path=bad))["ok"]
        assert not (await api("__init__"))["ok"]
    serve(env, s)


def test_live_updates(env):
    async def s(core, server, web, url):
        await web.get(server.login_url())
        async with web.ws_connect(url + "/ws", headers={"Origin": url}) as ws:
            core.emit("core", "thinking")
            assert await ws.receive_json(timeout=3) == {"kind": "core", "data": "thinking"}
    serve(env, s)
