"""Mistakes from the chats of 23 December: a camera picture nobody asked for, and "closing now" with nothing closed."""
import asyncio
from types import SimpleNamespace as NS

import pytest

from shadow.actions import Context, Risk
from shadow.core import plain
from test_core import call, make  # noqa: F401
from test_life import core  # noqa: F401

NO = ["can you flirt with me?", "flirt with me", "how are you", "Why are you taking my picture?", "you can't access my camera", "don't look at me", "watch a movie with me", "what is this song", "I guess I'll watch a movie", "send me the picture from downloads", "tell me about this"]
YES = ["look at me", "take a picture of me", "what am I holding", "turn on the camera", "what do you see", "how do i look", "send me a photo of my room", "who is there", "how many calories does this have"]


@pytest.mark.parametrize("tool,args", [("look_at_thing", {"question": "x"}), ("look_through_camera", {"question": "x"}), ("who_is_there", {}), ("watch_room", {"on": True})])
def test_no_ai_may_use_the_camera_by_itself(core, tool, args):  # noqa: F811
    core.settings.set("webcam_enabled", True)
    for said in NO + [""]:
        for channel in ("voice", "desktop"):
            out = asyncio.run(core.engine.request(tool, args, Context("core", "owner", channel, said=said, sure=True)))
            assert out.status == "denied" and "own words" in out.text, said
        assert core.engine.decide(core.engine.tools[tool], args, Context("core", "owner", "telegram", said=said)) is Risk.ASK
    for said in YES:
        if tool != "watch_room" or said == "turn on the camera":
            core.engine.decide(core.engine.tools[tool], args, Context("core", "owner", "voice", said=said, sure=True))


def test_flirting_takes_no_picture(make, monkeypatch):  # noqa: F811
    core = make(call("look_at_thing", question="how do they look"), "Careful, I might start blushing in purple.")
    core.settings.set("webcam_enabled", True)
    core.eyes.sharpest = lambda: pytest.fail("the camera was used")
    assert "purple" in asyncio.run(core.handle("can you flirt with me?", "desktop")) and not core.db.all("SELECT 1 FROM audit WHERE event='camera.looked'")


def test_she_tells_the_truth_about_the_camera(core):  # noqa: F811
    for q in ("Why are you taking my picture?", "did you use my camera?", "is the camera on?"):
        assert core.say(q, "voice").startswith("No. My log shows no camera picture")
    core.audit.log("camera", "camera.looked")
    assert core.say("Why are you taking my picture?", "voice").startswith("Yes. My log shows one camera picture") and "my mistake" in core.say("did you use my camera?")


@pytest.mark.parametrize("said,meant", [("Okay, well, open Chrome.", "open Chrome."), ("No, close the tab.", "close the tab."), ("Okay, nevermind, close yourself.", "close yourself."), ("I'm asking you to close yourself.", "close yourself."), ("Ask you to close yourself.", "close yourself."),
                                        ("Ya, click on the minimize tab.", "click on the minimize tab."), ("No, it's not opened yet.", "No, it's not opened yet."), ("so what do you think", "so what do you think"), ("I said at 10", "I said at 10"), ("no don't close it", "no don't close it"),
                                        ("I told you to close it, why didn't you?", "I told you to close it, why didn't you?")])
def test_words_around_an_order(said, meant):
    assert plain(said) == meant


def test_closing_and_minimizing_really_happens(core):  # noqa: F811
    did, window = [], [(1, "chrome", "SHADOW")]
    core.hide_window = lambda close: did.append(("self", close)) or True
    core.hands = NS(front=lambda: window[0])
    for name in ("close_window", "resize_window"):
        core.engine.tools[name].fn = lambda a, ctx, n=name: did.append((n, a)) or "Closed."
    run = lambda text: (did.clear(), core.say(text, "voice"), list(did))[1:]
    for text in ("Okay, nevermind, close yourself.", "I'm asking you to close yourself.", "close shadow", "Close this window."):
        said, done = run(text)
        assert "listening" in said and done == [("self", True)], text
    assert run("minimize yourself")[1] == [("self", False)] and run("Ya, click on the minimize tab.")[1] == [("self", False)]
    window[0] = (2, "notepad", "notes")
    assert run("minimize this")[1] == [("resize_window", {"title": "notes", "to": "minimize"})] and run("close this window")[1] == [("close_window", {"name": "notes"})]
    assert run("No, close the tab.")[1][0][1]["only_tab"] is True and run("No, close the tabs which are open right now.")[1][0][1]["only_tab"] is False
    said, done = run("Yeah, close clawed.")
    assert "don't close Claude" in said and done == [("resize_window", {"title": "Claude", "to": "minimize"})]
    window[0] = (3, "claude", "Claude")
    assert "don't close" in run("close this window")[0] and not did


def test_a_failed_close_is_told(core):  # noqa: F811
    core.hide_window = lambda close: False
    assert "didn't close" in core.say("close yourself", "voice")


@pytest.mark.parametrize("claim", ["All tabs are closed now.", "You got it—opening it now.", "I'm already on it.", "Sure thing.", "Closing it now."])
def test_an_order_without_a_deed_is_never_claimed_aloud(make, claim):  # noqa: F811
    core, aloud = make(claim, claim), []
    out = asyncio.run(core.handle("close the blue thing over there", "voice", "voice", on_text=aloud.append))
    assert "didn't do anything" in out and claim not in "".join(aloud)


def test_a_spoken_yes_does_not_pretend(core):  # noqa: F811
    assert core.say("Denna je approved.", "voice") == "Nothing is waiting for your approval."


def test_no_volume_nobody_asked_for(core, monkeypatch):  # noqa: F811
    got = []

    async def play(words, volume, ctx):
        got.append(volume)
        return "ok"
    monkeypatch.setattr(core.songs, "play", play)
    for said in ("no it's not opened yet", "play it at 50"):
        asyncio.run(core.engine.request("play_song", {"song": "x", "volume": 50}, Context("core", "owner", "voice", said=said)))
    assert got == [None, 50]


def test_glued_words_and_two_orders_in_one(core):  # noqa: F811
    did = []
    for name in ("open_app", "laptop_setting", "play_song"):
        core.engine.tools[name].fn = lambda a, ctx, n=name: did.append((n, a.get("name") or a.get("what") or a.get("song"))) or f"{n} ok."
    core.say("OpenChrome.", "voice")
    assert did.pop() == ("open_app", "Chrome") and plain("OpenAI is a company") == "OpenAI is a company"
    core.say("Turn on the Bluetooth and open Chrome.", "voice")
    assert did == [("laptop_setting", "bluetooth"), ("open_app", "Chrome")]
    for whole in ("open youtube and play kesariya", "open whatsapp and send hi to Ravi", "play rock and roll", "open chrome and search for cats"):
        assert core._together(whole) == []
    did.clear()
    core.say("No, Chrome is not open.", "voice")
    assert did == [("open_app", "Chrome".lower())]


def test_an_app_that_shows_no_window_is_not_called_open(core, monkeypatch):  # noqa: F811
    async def broken(a, ctx):
        raise RuntimeError("I started Spotify, but I don't see its window")
    core.engine.tools["open_app"].fn = broken
    out = core.say("open spotify", "voice")
    assert "don't see its window" in out and "is open" not in out


def test_it_is_not_opened_brings_the_browser_forward(core):  # noqa: F811
    core.engine.tools["open_website"].fn = lambda a, ctx: "ok"
    core.say("open youtube", "voice")
    assert "in front now" in core.say("No, it's not opened yet.", "voice")


def test_a_program_is_closed_by_its_own_name_only(core, monkeypatch):  # noqa: F811
    from shadow import tools_pc
    did = []
    core.engine.tools["close_window"].fn = lambda a, ctx: did.append(a["name"]) or "Closed 1 window."
    monkeypatch.setattr(tools_pc, "_windows", lambda: [(1, "Calculator tips - YouTube - Google Chrome"), (2, "Calculator"), (3, "todo - Notepad")])
    monkeypatch.setattr(tools_pc, "_program", lambda h: {1: "chrome.exe", 2: "applicationframehost.exe", 3: "notepad.exe"}[h])
    assert core.say("close calculator", "voice") == "Closed 1 window." and core.say("Okay, close notepad please.", "voice") and did == ["Calculator", "todo - Notepad"]
    assert core.say("close spotify", "voice") == "I don't see spotify open, so there's nothing to close." and len(did) == 2
    assert core.say("close instagram", "voice").startswith("I can only see the tab in front") and len(did) == 2
    seen = []
    core.engine.tools["close_window"].fn = lambda a, ctx: seen.append(a) or "Closed one tab: Calculator tips"
    assert core.say("close youtube", "voice") and seen == [{"name": "Calculator tips - YouTube - Google Chrome", "only_tab": True}]
