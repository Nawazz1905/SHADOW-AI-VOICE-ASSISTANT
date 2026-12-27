"""She never says she sent something that was not sent. From real chats of 23 December."""
import asyncio

import pytest

from shadow.core import DOUBT, NOT_CLAUDE, OPEN_SHOT, SAYS_SENT, TO_CLAUDE
from test_friend import core  # noqa: F401

run = lambda core, text: asyncio.run(core.handle(text, "telegram"))  # noqa: E731


@pytest.mark.parametrize("text", ["Send hii to claude and write you sent it", "Okay can you send any text to claude?", "tell claude to continue", "type yes in claude", "claude ko bolo continue kare", "claude ko hii bhejo", "ask claude what is left"])
def test_nothing_is_written_to_claude_and_she_says_so(core, text):  # noqa: F811
    assert run(core, text) == NOT_CLAUDE and not core.asked


@pytest.mark.parametrize("text", ["Send ss", "what is claude doing", "tell me what claude is doing", "send me a screenshot of claude", "Open claude and send screenshot", "open claude", "let me know when claude is done", "claude kya kar raha hai"])
def test_questions_about_claude_are_no_messages_to_it(text):
    assert not TO_CLAUDE.fullmatch(text)


@pytest.mark.parametrize("text, app", [("Open claude and send screenshot", "claude"), ("open whatsapp and send me a screenshot of it", "whatsapp"), ("open chrome then send ss", "chrome"), ("Claude ka window kholke ek screenshot bhjo", "claude"), ("chrome khol ke ss bhejo", "chrome")])
def test_open_something_and_send_a_screenshot(text, app):
    m = OPEN_SHOT.fullmatch(text)
    assert m and (m["a"] or m["b"]).lower().strip() == app


@pytest.mark.parametrize("text", ["open whatsapp and send hi to ravi", "open chrome", "open claude and tell me what it says"])
def test_other_orders_are_not_screenshots(text):
    assert not OPEN_SHOT.fullmatch(text)


def test_open_and_screenshot_runs_both(core, monkeypatch):  # noqa: F811
    did = []
    core.engine.tools["open_app"].fn = lambda a, ctx: did.append(a["name"]) or "Asked Windows to open Claude."
    core.engine.tools["send_screenshot"].fn = lambda a, ctx: did.append("shot") or "sent"

    async def quick(_):
        pass
    monkeypatch.setattr("shadow.core.asyncio.sleep", quick)
    assert "here's your screen" in run(core, "Open claude and send screenshot") and did == ["claude", "shot"]


@pytest.mark.parametrize("text, says", [("Done, sent 'hii' to Claude for you.", True), ("I just sent “hii” in the chat.", True), ("I've already typed it.", True), ("bhej diya", True), ("Sent!", True), ("I haven't sent it.", False),
                                        ("I couldn't send that.", False), ("Should I send it?", False), ("The mail you sent is old.", False), ("Opened Chrome.", False)])
def test_words_that_claim_a_message(text, says):
    assert bool(SAYS_SENT.search(text)) == says


def advance(core, *tools):  # noqa: F811
    """The model calls these tools, then claims that it sent the message."""
    async def fake(agent, state, ctx, *a, **k):
        from shadow.actions import Outcome
        state["messages"].append({"role": "assistant", "content": "", "tool_calls": [{"id": str(i), "function": {"name": n, "arguments": "{}"}} for i, (n, _) in enumerate(tools)]})
        state["messages"] += [{"role": "tool", "tool_call_id": str(i), "content": c} for i, (_, c) in enumerate(tools)]
        return Outcome("done", "Done, sent 'hii' to Ravi for you.")
    core._advance = fake


def test_a_window_brought_to_the_front_is_not_a_sent_message(core):  # noqa: F811
    advance(core, ("focus_window", "Switched to WhatsApp"))
    out = run(core, "Send hii to Ravi")
    assert "nothing was sent" in out and "focus window" in out
    advance(core, ("focus_window", "ok"), ("use_laptop", "Done."))
    assert run(core, "Send hii to Ravi").startswith("Done, sent")
    advance(core, ("focus_window", "ok"), ("use_laptop", "[failed] RuntimeError: no"), ("open_app", "ok"))
    assert "nothing was sent" in run(core, "Send hii to Ravi")


def test_when_the_owner_doubts_she_sees_her_real_log(core):  # noqa: F811
    for text in ("Where did you sent hi?", "I can't see any hi here", "did you send it?", "nahi aaya"):
        assert DOUBT.search(text), text
    assert "no tool ran" in core._really_did()
    run(core, "I can't see any hi here")
    assert "your own log of the last hour" in str(core.asked[-1])


def test_the_old_typing_tools_stay_out_of_claude(monkeypatch):
    import ctypes
    from types import SimpleNamespace as NS

    from shadow import tools_pc
    sent = []
    monkeypatch.setattr(tools_pc, "_windows", lambda: [(5, "Claude")])
    monkeypatch.setattr(tools_pc, "_send_text", sent.append)
    monkeypatch.setattr(tools_pc.psutil, "Process", lambda pid: NS(name=lambda: "claude.exe"))
    monkeypatch.setattr(ctypes.windll.user32, "GetForegroundWindow", lambda: 5, raising=False)
    tools = {t.name: t for t in tools_pc.build(NS(settings=NS(get=lambda *a: None), vault=None, db=None, core=None))}
    for name, args in (("type_text", {"window": "Claude", "text": "yes"}), ("click_at", {"window": "Claude", "x": 1, "y": 1})):
        with pytest.raises(PermissionError, match="nothing was done"):
            tools[name].fn(args, None)
    assert sent == []
