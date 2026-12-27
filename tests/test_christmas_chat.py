"""Bugs from the chats of 24 and 25 December 2026, with the sentences as they were heard."""
import asyncio
import datetime as dt
import time

import pytest

from shadow import eyes, orders
from shadow.actions import Context
from shadow.core import DOUBT, SCREEN_ASK, SITE, plain
from shadow.friend import human
from shadow.voice import mend
from test_core import make  # noqa: F401


@pytest.mark.parametrize("said,meant", [
    ("Close YouTube, sorry close Chrome.", "close Chrome."), ("Open WhatsApp, no wait, open Telegram", "open Telegram"), ("Sorry, close Chrome", "Sorry, close Chrome"),
    ("Okay, now I'm about to eat my breakfast which is five eggs. So open Chrome so that I can watch something.", "open Chrome"),
    ("Close Chrome. Open Notepad.", "Close Chrome. Open Notepad."), ("What, open yourself.", "open yourself."), ("Come in close settings on laptop.", "close settings on laptop."),
    ("I had no time today. Remind me to open Chrome", "I had no time today. Remind me to open Chrome"), ("What time do shops open?", "What time do shops open?")])
def test_the_order_inside_a_sentence(said, meant):
    assert plain(said) == meant


def test_a_thank_you_opens_nothing(make):  # noqa: F811
    core = make()
    for said in ("Thank you.", "Hey.", "Good morning.", "Thanks, man.", "Lol, you're funny."):
        assert orders.unasked(core, "open_website", {"url": "https://www.youtube.com"}, None, Context("core", said=said)), said
        assert orders.unasked(core, "media", {"do": "play"}, None, Context("core", said=said)), said
    for said in ("yes", "okay", "youtube please", "Good morning, open YouTube", "hey play something"):
        assert not orders.SMALL.fullmatch(said), said


def test_not_in_my_hands_is_not_about_the_camera(make):  # noqa: F811
    core = make()
    core.settings.set("webcam_enabled", True)
    said = "Yeah, I'll hit the gym if gym is open, otherwise I can't do anything, right? That's not in my hands. But yeah, I'll definitely try to go to the gym."
    assert not eyes.wished(core, said) and not core.eyes.means_thing(said)
    assert core.eyes.means_thing("what is this in my hand") == "thing"


def test_sentences_keep_their_space():
    assert human("Binge that movie. Let me know if you need more. Or just chill.") == "Binge that movie. Or just chill."
    assert human("One.\n\nTwo.") == "One.\n\nTwo."


def test_sleep_is_put_right_when_they_say_so(make, monkeypatch):  # noqa: F811
    core = make()
    x = core.extras
    at = x.now().replace(hour=10, minute=38, second=0, microsecond=0)
    monkeypatch.setattr(type(x), "now", lambda self: at)
    monkeypatch.setattr(x.life, "now", lambda: at)
    x._put("sleep", 10.83)
    from shadow.extras import direct
    assert "7 h 38 min" in direct(core, "No, actually you've mentioned here wrong. I slept at around 3 o'clock.")
    assert [round(r["amount"], 2) for r in core.db.all("SELECT amount FROM counts WHERE kind='sleep'")] == [7.63]
    assert "7 h 10 min" in direct(core, "Where did I sleep for 3 hours. I slept like 3 o'clock and I woke up around 10-10.")
    assert "10 h" in direct(core, "I slept at 12 and woke up at 10")
    assert "Noted, 7 h" in direct(core, "slept 7 hours") and not direct(core, "I slept at my friend's place")


def test_her_own_page_and_what_she_did_with_it(make):  # noqa: F811
    core = make()
    assert asyncio.run(core.handle("open event calendar", "desktop")).startswith("Here you go")
    assert asyncio.run(core.handle("open clock in that", "desktop")).startswith("Here you go") and core.panel[1] == "Board:clock"
    assert "opened my own clock page" in core._really_did()
    assert asyncio.run(core.handle(mend("Close Clock.com."), "desktop")) == "Hidden." and "closed my own pages" in core._really_did()
    assert DOUBT.search("No, you did open the settings button") and DOUBT.search("you shouldn't have done that") and DOUBT.search("WTF did you just do?")


def test_turn_down_the_laptop_is_asked_about(make):  # noqa: F811
    core, did = make(), []

    async def request(tool, args, ctx, **k):
        from shadow.actions import Outcome
        did.append((tool, args))
        return Outcome("done", "ok")
    core.engine.request = request
    assert asyncio.run(core.handle("Turn down the laptop.", "desktop")).endswith("?") and not did
    asyncio.run(core.handle("the volume", "desktop"))
    assert did == [("volume", {"change": "down"})]
    asyncio.run(core.handle("Turn down the laptop.", "desktop"))
    asyncio.run(core.handle("shut it down", "desktop"))
    assert did[-1] == ("power", {"do": "shutdown"})


def test_small_things(make):  # noqa: F811
    core = make()
    assert core._together("Open Chrome and Youtube in there.") == ["Open Chrome", "open Youtube in there"]
    assert SITE.fullmatch("open youtube here") and SCREEN_ASK.search("See that Google thing over there on my screen. That's cute, right?")
    for t in ("In fullscreen mode.", "open yourself in full screen", "maximize yourself", "full screen"):
        assert orders.FULL.fullmatch(t), t
    assert not orders.FULL.fullmatch("open chrome")
    for t in ("make changes in yourself?", "No, I'm asking like, why can't you change your code?", "I mean, I want you to change your code and develop yourself."):
        assert "backup" in core._truth(t), t
    assert not core._truth("I want to improve myself") and "only look when you ask" in core._truth("Can you access my screen right now?")


def test_last_nights_order_is_not_carried_out_in_the_morning(make):  # noqa: F811
    core, went = make(), []
    tid = core.tasks.create("play it", "core", "play it", checkpoint={"messages": [], "tainted": False, "private": False, "steps": 0, "waits": {"c1": "act_x"}}, status="queued")
    core.engine.get = lambda a: {"status": "expired"}

    async def advance(*a, **k):
        went.append(1)
        raise RuntimeError("ran")
    core._advance = advance
    row = core.tasks.get(tid)
    asyncio.run(core._run_task({**row, "created": time.time() - 12 * 3600}))
    assert not went and core.tasks.get(tid)["status"] == "cancelled"


def test_rung_timers_are_not_in_the_morning_briefing(make):  # noqa: F811
    core = make()
    core.tasks.create("Timer: 1 hour elapsed", "owner", deadline=time.time() - 40000, status="paused")
    core.tasks.create("Return the book", "owner", deadline=time.time() + 3600, status="paused")
    text = asyncio.run(core.briefing(dt.datetime.now(dt.timezone.utc)))
    assert "Return the book" in text and "Timer" not in text
