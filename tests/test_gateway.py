import asyncio
import time

import pytest
from aiohttp import web

from shadow.gateway import PROVIDERS, Gateway, NoProvider, Provider
from shadow.vault import Vault


class Fake:
    """A stand-in provider. mode decides how /chat/completions answers."""

    def __init__(self, models=("free-model",)):
        self.mode, self.models, self.calls, self.bodies = "ok", models, 0, []

    async def start(self):
        app = web.Application()
        app.add_routes([web.get("/models", self.list), web.post("/chat/completions", self.chat), web.post("/audio/transcriptions", self.speech)])
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.url = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
        return self

    async def list(self, r):
        return web.json_response({"data": [m if isinstance(m, dict) else {"id": m} for m in self.models]})

    async def speech(self, r):
        await r.post()
        return web.json_response({"text": " hello ", "language": "en"})

    async def chat(self, r):
        self.calls += 1
        self.bodies.append(await r.json())
        if self.mode == "slow":
            await asyncio.sleep(3)
        if self.mode in ("429", "402", "500", "401"):
            return web.Response(status=int(self.mode), text="limit", headers={"Retry-After": "77"} if self.mode == "429" else {})
        if self.mode == "garbage":
            return web.Response(text="<html>")
        return web.json_response({"choices": [{"message": {"content": "hi"}}], "usage": {"total_tokens": 5}})


def run(env, scenario, models=("free-model",), **extra):
    async def go():
        a, b = await Fake(models).start(), await Fake().start()
        make = lambda i, f, **k: Provider(i, i, f.url, "", (r"free-.*",), speech=(r"free-.*",), **k)
        g = Gateway(env.db, env.settings, Vault(), env.audit, [make("a", a, **extra), make("b", b)])
        g.set_key("a", "key-a", True)
        g.set_key("b", "key-b", True)
        try:
            await scenario(g, a, b)
        finally:
            await g.close()
            await a.runner.cleanup()
            await b.runner.cleanup()
    asyncio.run(go())


ASK = [{"role": "user", "content": "hello"}]


@pytest.mark.parametrize("mode", ["429", "500", "401", "garbage", "402"])
def test_failover_keeps_context(env, mode):
    async def s(g, a, b):
        a.mode = mode
        reply = await g.chat(ASK)
        assert reply["content"] == "hi" and reply["_provider"] == "b/free-model" and b.bodies[0]["messages"] == ASK
    run(env, s)


def test_rate_limited_provider_rests_for_the_requested_time(env):
    async def s(g, a, b):
        a.mode = "429"
        await g.chat(ASK)
        await g.chat(ASK)
        assert a.calls == 1 and 70 < g.health["a"].open_until - time.time() <= 77
    run(env, s)


def test_billing_reply_switches_provider_off_for_good(env):
    async def s(g, a, b):
        a.mode = "402"
        await g.chat(ASK)
        assert g.conf("a")["enabled"] is False and g.conf("a")["free_confirmed"] is False
        a.mode = "ok"
        assert (await g.chat(ASK))["_provider"].startswith("b/") and a.calls == 1
    run(env, s)


def test_stalled_provider_is_abandoned(env, monkeypatch):
    monkeypatch.setitem(__import__("shadow.gateway", fromlist=["BUDGETS"]).BUDGETS, "voice", 0.3)

    async def s(g, a, b):
        a.mode, start = "slow", time.monotonic()
        assert (await g.chat(ASK, purpose="voice"))["_provider"].startswith("b/") and time.monotonic() - start < 2
    run(env, s)


def test_everything_down_raises_with_retry_time(env):
    async def s(g, a, b):
        a.mode = b.mode = "429"
        with pytest.raises(NoProvider) as e:
            await g.chat(ASK)
        assert e.value.retry_at > time.time() + 60
    run(env, s)


def test_daily_cap(env):
    async def s(g, a, b):
        g.configure("a", daily_cap=1)
        g.configure("b", daily_cap=1)
        await g.chat(ASK)
        await g.chat(ASK)
        with pytest.raises(NoProvider, match="allowance"):
            await g.chat(ASK)
        assert a.calls + b.calls == 2
    run(env, s)


def test_private_data_only_goes_where_allowed(env):
    async def s(g, a, b):
        with pytest.raises(NoProvider) as e:
            await g.chat(ASK, private=True)
        assert e.value.kind == "privacy" and a.calls + b.calls == 0
        g.configure("b", allow_private=True)
        await g.chat(ASK, private=True)
        assert a.calls == 0 and b.calls == 1
    run(env, s)


def test_secrets_removed_and_original_untouched(env):
    async def s(g, a, b):
        messages = [{"role": "user", "content": "key gsk_" + "a" * 40}]
        await g.chat(messages)
        assert "gsk_" not in a.bodies[0]["messages"][0]["content"] and "gsk_" in messages[0]["content"]
        assert env.db.one("SELECT redactions FROM shared_data")["redactions"] == 1
    run(env, s)


def test_priced_and_unknown_models_are_never_called(env):
    models = [{"id": "free-costly", "pricing": {"prompt": "0.001"}}, {"id": "free-unknown"}, {"id": "other", "pricing": {"prompt": "0"}}]

    async def s(g, a, b):
        assert (await g.chat(ASK))["_provider"].startswith("b/") and a.calls == 0
    run(env, s, models, zero_price_only=True)


def test_key_needs_free_confirmation(env):
    g = Gateway(env.db, env.settings, Vault(), env.audit)
    with pytest.raises(ValueError):
        g.set_key("groq", "k", False)
    assert Vault().names() == [] and {p.id for p in PROVIDERS} == {"groq", "gemini", "nvidia", "openrouter"}


def test_speech(env):
    async def s(g, a, b):
        with pytest.raises(NoProvider) as refused:  # a recording of the room is private
            await g.transcribe(b"RIFF", 1.5)
        assert refused.value.kind == "privacy"
        for pid in g.providers:
            g.configure(pid, allow_private=True)
        assert await g.transcribe(b"RIFF", 1.5) == {"text": "hello", "language": "en", "noise": False}
        assert "voice recording, 1.5 s" in g.db.one("SELECT sensitivity FROM shared_data")["sensitivity"]
    run(env, s)


def test_a_chat_limit_does_not_stop_her_hearing(env):
    async def s(g, a, b):
        for pid in g.providers:
            g.configure(pid, allow_private=True)
        a.mode = "429"
        await g.chat(ASK)
        assert g.health["a"].open_until > time.time()
        assert (await g.transcribe(b"RIFF", 1.5))["text"] == "hello" and g.db.one("SELECT provider FROM shared_data ORDER BY rowid DESC LIMIT 1")["provider"] == "a"
        a.mode = "401"  # a key that is refused stays out for everything
        g.health["a"].open_until = 0
        await g.chat(ASK)
        await g.transcribe(b"RIFF", 1.5)
        assert g.db.one("SELECT provider FROM shared_data ORDER BY rowid DESC LIMIT 1")["provider"] == "b"
    run(env, s)


def test_a_provider_that_hears_through_chat(env):
    async def s(g, a, b):
        g.configure("a", allow_private=True)
        assert await g.transcribe(b"RIFF", 1.5) == {"text": "hi", "language": "English", "noise": False}
        part = a.bodies[-1]["messages"][0]["content"][1]
        assert part["type"] == "input_audio" and part["input_audio"]["format"] == "wav"
    run(env, s, speech_chat=True)


def test_the_owner_is_told_who_stands_in_and_when_the_first_choice_is_back(env):
    async def s(g, a, b):
        seen = []
        g.on_switch = lambda *x: seen.append(x)
        await g.chat(ASK)
        a.mode = "500"  # a fault is not a limit
        await g.chat(ASK)
        assert not seen
        a.mode = "429"
        g.health["a"].open_until = 0
        await g.chat(ASK)
        await g.chat(ASK)
        assert [x[:3] for x in seen] == [("chat", "b", "free-model")] and seen[0][3] > time.time() + 60
        a.mode, g.health["a"].open_until, g.health["a"].limited = "ok", 0, 0
        assert (await g.chat(ASK))["_provider"].startswith("a/")
        assert seen[-1] == ("chat", "a", "free-model", 0) and len(seen) == 2
    run(env, s)


def test_a_silent_provider_costs_one_wait_and_is_asked_last_for_a_while(env, monkeypatch):
    from shadow import gateway
    monkeypatch.setitem(gateway.FIRST, "voice", 0.3)

    async def s(g, a, b):
        a.mode = "slow"
        for calls in (1, 1):  # not its second model, and not again with the next sentence
            started = time.monotonic()
            reply = await g.chat(ASK, purpose="voice", on_text=lambda t: None, prefer=("a", "b"))
            assert reply["_provider"].startswith("b/") and a.calls == calls and time.monotonic() - started < 1.5
        a.mode = "ok"
        g.health["a"].quiet = 0
        g.health["a"].open_until = 0
        assert (await g.chat(ASK, purpose="voice", on_text=lambda t: None, prefer=("a", "b")))["_provider"].startswith("a/")
    run(env, s, models=("free-one-70b", "free-two-70b"), fast=(r"free-one.*", r"free-two.*"))
