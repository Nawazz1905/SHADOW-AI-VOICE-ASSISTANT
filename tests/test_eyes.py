"""Her eyes with made-up pictures: who is greeted when, what counts as a shown thing. No camera, no network."""
import asyncio
from types import SimpleNamespace

import numpy as np
import pytest

from shadow import eyes, vision
from test_core import make  # noqa: F401

ROOM = np.full((1080, 1920, 3), 120, np.uint8)


@pytest.fixture
def core(make, monkeypatch):  # noqa: F811
    core = make()
    core.settings.set("webcam_enabled", True)
    core.present, core.asked, core.answer = [], [], "That's a banana, about 105 calories. That's an estimate."
    core.faces = SimpleNamespace(names=lambda: [{"name": "Sam"}], prints=lambda im: [(n, None) for n in core.present], who=lambda v: v, look=lambda im: [])

    async def ask(c, image, question, agent, **k):
        core.asked.append(question)
        return core.answer
    monkeypatch.setattr(vision, "ask", ask)
    monkeypatch.setattr(core.gateway, "require", lambda *_: None, raising=False)
    monkeypatch.setattr(core.eyes, "sharpest", lambda: "picture")
    core.say = lambda text, channel="voice": asyncio.run(core.handle(text, channel, "voice" if channel == "voice" else "owner"))
    return core


def watch(core, who, start, seconds, frame=ROOM):
    core.present = who
    return [g for t in range(seconds) if (g := core.eyes.notice(frame, 1e6 + start + t)) is not None]


def test_the_owner_is_greeted_only_after_being_away(core):
    assert watch(core, ["Sam"], 0, 5) == []          # she just started; nobody came back
    assert watch(core, [], 5, 200) == [] and watch(core, ["Sam"], 205, 5) == []  # a short while
    assert watch(core, [], 210, 400) == [] and watch(core, ["Sam"], 610, 10) == ["Sam"]  # once


def test_strangers_are_not_greeted_and_do_not_count_as_the_owner(core):
    watch(core, ["Sam"], 0, 3)
    assert watch(core, [""], 3, 600) == [] and watch(core, ["Sam"], 603, 4) == ["Sam"]


def test_moving_without_a_face_is_still_being_there(core):
    watch(core, ["Sam"], 0, 3)
    core.present = []
    for t in range(500):
        core.eyes.notice(np.roll(np.tile(np.linspace(0, 255, 1920, dtype=np.uint8)[None, :, None], (1080, 1, 3)), t % 2 * 700, 1), 1e6 + 3 + t)
    assert watch(core, ["Sam"], 503, 4) == []


@pytest.mark.parametrize("text", ["tell me what is this used for", "Shadow, how many calories are there in this?", "what am I holding", "is this medicine okay for a headache", "ye cream kis kaam aati hai", "is this snack healthy"])
def test_questions_about_a_shown_thing_use_the_camera(core, text):
    assert core.say(text) == core.answer and len(core.asked) == 1


@pytest.mark.parametrize("text", ["what is this error on my screen used for", "how many calories are in a banana", "what is the use of this app", "when is my exam"])
def test_other_questions_do_not(core, text):
    assert core.eyes.means_thing(text) == ""


def test_what_is_this_looks_first_and_otherwise_leaves_it_to_the_screen(core):
    assert core.eyes.means_thing("what is this") == ""
    core.eyes.state = "watching"
    assert core.say("what is this") == core.answer
    core.answer = "NOTHING"
    assert asyncio.run(eyes.direct(core, "what is this", "voice")) is None
    assert "closer" in core.say("what is this used for")


def test_from_the_phone_the_camera_is_not_used_for_this(core):
    assert asyncio.run(eyes.direct(core, "what is this used for", "telegram")) is None and not core.asked


def test_opening_and_closing_her_eyes(core):
    assert "stays on" in core.say("Shadow, start watching") and core.eyes.wanted
    assert "camera is off" in core.say("stop watching me") and not core.eyes.wanted
    core.settings.set("webcam_enabled", False)
    assert "PIN" in core.say("turn on the camera") and not core.eyes.wanted
    assert eyes.direct and core.eyes.means_thing("what is this used for") == ""


def test_can_you_see_me(core, monkeypatch):
    core.answer = "Yes, hi! Nice blue shirt."
    assert core.say("can you see me?") == core.answer and "friend" in core.asked[0]

    async def none(*a, **k):
        raise eyes.NoProvider("limit", 0)
    monkeypatch.setattr(vision, "ask", none)
    assert "don't see your face" in core.say("can you see me")
