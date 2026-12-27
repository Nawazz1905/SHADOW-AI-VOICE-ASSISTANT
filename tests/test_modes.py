"""Stay-awake mode and routines. Windows, screen and battery are imitated."""
import asyncio
import datetime as dt
import time
from types import SimpleNamespace as NS

import pytest

from shadow import courier, modes
from shadow.actions import Context
from test_core import make  # noqa: F401

NOON = dt.datetime(2026, 12, 23, 12, 0)


@pytest.mark.parametrize("text, want", [
    ("stay awake", {"do": "on"}), ("Shadow, please stay awake for 3 hours", {"do": "on", "minutes": 180}), ("keep my laptop awake till 6pm", {"do": "on", "minutes": 360}),
    ("stay-awake mode on", {"do": "on"}), ("don't let the laptop sleep", {"do": "on"}), ("stay awake until 5:30", {"do": "on", "minutes": 330}), ("laptop ko jagaye rakhna", {"do": "on"}),
    ("stay awake till 9 am", {"do": "on", "minutes": 21 * 60}), ("stop staying awake", {"do": "off"}), ("turn off stay awake mode", {"do": "off"}), ("you can sleep now", {"do": "off"}), ("is stay awake on?", {"do": "status"})])
def test_orders_to_stay_awake(text, want):
    assert modes.awake_order(text, NOON) == want


@pytest.mark.parametrize("text", ["i was awake till 3", "stay awake with me bro i am bored", "how do i stay awake in class", "are you awake", "i can't sleep", "remind me to stay awake"])
def test_talk_about_being_awake_is_no_order(text):
    assert modes.awake_order(text, NOON) is None


@pytest.mark.parametrize("text, steps", [
    ("stay awake, mute and show my plan", ["stay awake", "mute", "show my plan"]), ("open youtube and play lofi, then volume 30", ["open youtube and play lofi", "volume 30"]),
    ("1. Open VS Code\n2. Set the volume low", ["Open VS Code", "Set the volume low"]), ("open whatsapp and send hi to Mom", ["open whatsapp and send hi to Mom"]), ("open spotify and turn on bluetooth", ["open spotify", "turn on bluetooth"]),
    ("remind me to buy bread and milk", ["remind me to buy bread and milk"])])
def test_steps(text, steps):
    assert modes.split(text) == steps


@pytest.fixture
def core(make, monkeypatch):  # noqa: F811
    core = make()
    core.held, core.levels, core.off, core.sound = [], [], [], {"volume": 0.4, "muted": False}
    core.away, core.power = 0, NS(percent=80, power_plugged=False)
    core.hands = NS(front=lambda: (7, "chrome", "x"))

    async def level():
        return core.levels[-1] if core.levels else 100

    async def light(n):
        core.levels.append(n)

    def speakers(volume=None, mute=None):
        if volume is not None or mute is not None:
            core.sound = {"volume": core.sound["volume"] if volume is None else volume, "muted": core.sound["muted"] if mute is None else mute}
        return dict(core.sound)
    monkeypatch.setattr(modes, "hold", core.held.append)
    monkeypatch.setattr(modes, "light", light)
    monkeypatch.setattr(modes, "idle", lambda: core.away)
    monkeypatch.setattr(modes.tools_pc, "screen_brightness", level)
    monkeypatch.setattr(modes.psutil, "sensors_battery", lambda: core.power)
    monkeypatch.setattr(modes.laptop, "screen_off", lambda: core.off.append(1))
    monkeypatch.setattr(modes.winaudio, "speakers", speakers)
    core.awake._run = lambda: None
    core.say = lambda text, channel="telegram": asyncio.run(core.handle(text, channel))
    return core


def test_awake_on_status_and_off(core):
    out = core.say("stay awake for 2 hours")
    assert "Staying awake until" in out and "80%" in out and "lid" in out and core.held == [True] and abs(core.awake.until - time.time() - 7200) < 5
    assert "keeping the laptop awake" in core.say("is stay awake on?")
    assert "off" in core.say("stop staying awake") and core.held[-1] is False and not core.awake.until
    assert "wasn't on" in core.say("stop staying awake")


def test_a_locked_laptop_is_said(core):
    core.hands.front = lambda: (0, "", "")
    assert "locked" in core.say("stay awake")


def test_the_screen_is_dimmed_only_while_nobody_is_there(core):
    core.say("stay awake")
    asyncio.run(core.awake.look())
    assert core.levels == []
    core.away = 300
    asyncio.run(core.awake.look())
    asyncio.run(core.awake.look())
    assert core.levels == [10]
    core.away = 1
    asyncio.run(core.awake.look())
    assert core.levels == [10, 100]


def test_a_brightness_set_meanwhile_stays(core):
    core.say("stay awake")
    core.away = 300
    asyncio.run(core.awake.look())
    core.levels.append(60)
    core.say("stop staying awake")
    assert core.levels[-1] == 60


@pytest.mark.parametrize("away, off", [(600, 1), (2, 0)])
def test_a_low_battery_ends_it_and_is_told(core, away, off):
    core.say("stay awake")
    core.away, core.power = away, NS(percent=18, power_plugged=False)
    assert asyncio.run(core.awake.look()) and not core.awake.until and core.held[-1] is False
    time.sleep(0.05)
    assert len(core.off) == off and "18%" in core.sent[-1][0]


def test_plugged_in_goes_on_and_the_time_ends_it(core):
    core.say("stay awake")
    core.power = NS(percent=5, power_plugged=True)
    assert not asyncio.run(core.awake.look())
    core.db.kv_set("awake", time.time() - 1)
    core.awake.__class__.until.fget(core.awake)
    assert asyncio.run(core.awake.look()) and "time for staying awake is over" in core.sent[-1][0]


def test_it_goes_on_after_a_restart(core):
    core.awake.resume()
    assert core.held == []
    core.db.kv_set("awake", time.time() + 500)
    core.awake.resume()
    assert core.held == [True]


def test_a_routine_is_saved_run_step_by_step_and_ended(core):
    out = core.say("college mode means stay awake, mute and what is my name")
    assert "1. stay awake\n2. mute\n3. what is my name" in out
    core.answer = "Kabir"
    out = core.say("Shadow, start college mode")
    assert out.startswith("College mode:") and "• stay awake: Staying awake" in out and "• mute: Sound is off." in out and "• what is my name: " in out
    assert core.sound["muted"] and core.awake.until
    out = core.say("college mode off")
    assert "stay-awake is off" in out and "40%" in out and not core.sound["muted"] and not core.awake.until
    assert "isn't on" in core.say("college mode off")


def test_stay_awake_from_before_is_not_ended_by_a_routine(core):
    core.say("college mode: stay awake, mute")
    core.say("stay awake")
    core.say("college mode")
    core.say("stop college mode")
    assert core.awake.until


def test_a_step_that_fails_is_told_as_it_was(core, monkeypatch):
    async def handle(text, channel="", gate=None, **k):
        if text == "boom":
            raise RuntimeError("no such thing")
        return "Fine."
    monkeypatch.setattr(core, "handle", handle)
    out = asyncio.run(modes.run(core, "study", "boom\nmute", "telegram"))
    assert "• boom: That didn't work: no such thing" in out and "• mute: Fine." in out
    assert "did not work: boom" in asyncio.run(modes.run(core, "study", "boom\nmute", "voice"))


def test_a_routine_cannot_start_itself(core):
    core.db.kv_set("protocols", {"loop": "loop mode"})
    core.answer = "hm"
    assert core.say("loop mode").count("Loop mode:") == 1


def test_routines_are_listed_changed_and_deleted(core):
    assert "No routines yet" in core.say("show my routines")
    core.say("when I say gym mode, open spotify and set volume to 80")
    assert "Gym mode\n1. open spotify\n2. set volume to 80" in core.say("my routines")
    assert "3. turn on bluetooth" in core.say("add turn on bluetooth to gym mode")
    assert "open spotify" not in core.say("remove open spotify from gym mode")
    assert "1. set volume to 80" in core.say("what does gym mode do?")
    assert "deleted" in core.say("delete gym mode") and not core.db.kv_get("protocols", {})


@pytest.mark.parametrize("text", ["dark mode on", "what is airplane mode", "exam mode: operating systems", "power saver mode", "i like college mode in games", "is dark mode good?"])
def test_other_modes_are_left_alone(core, text):
    assert asyncio.run(modes.direct(core, text, "telegram")) is None and not core.db.kv_get("protocols", {})


def test_steps_that_need_a_yes_still_ask(core):
    core.say("night mode: shut down the laptop")
    assert "did not work" in core.say("night mode", "voice") and core.engine.pending()  # a voice she is not sure of


def test_a_guest_neither_makes_nor_runs_routines(core):
    with pytest.raises(IndexError):  # it goes to the AI, which has no answer here, like any other sentence of a guest
        asyncio.run(core.handle("college mode means stay awake", "voice", principal="guest"))
    assert not core.db.kv_get("protocols", {})


def test_only_the_answer_of_chatgpt_comes_back():
    page = "47\n\ufffc\nFeedback\nRead aloud\nShare\nMore actions\nIs this conversation helpful so far?\nYes"
    assert courier.reply_only(page) == "47"
    assert courier.reply_only("Share your notes.\nRead aloud to learn.\n\ufffc\nRead aloud\nShare") == "Share your notes.\nRead aloud to learn."
