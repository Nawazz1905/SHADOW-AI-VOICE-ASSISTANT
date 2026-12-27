"""What went wrong on 23 December: cut off by noises, sleep that hibernated, a promised repair, an impossible playlist."""
import asyncio
import re
import time
from types import SimpleNamespace

import numpy as np
import pytest

from shadow import eyes, selfcare, vision, watchtime
from shadow import voice as V
from shadow.gateway import THOUGHT


@pytest.fixture
def talking(monkeypatch):
    """She is speaking and was paused by a sound. Returns a function: what recognition made of it -> does she go on?"""
    def run(text, mine=None, likeness=0.0, by_name=False, later=False):
        answered = []

        class Gateway:
            async def transcribe(self, *_, **__):
                return {"text": text}
        core = SimpleNamespace(settings=SimpleNamespace(get=lambda k, d=None: d), gateway=Gateway(), emit=lambda *a: None, spawn=lambda c: c.close(), principal="owner", cut=lambda *a: None)
        voice = V.Voice(core)
        voice.by_name = by_name
        monkeypatch.setattr(voice, "_who", lambda *_: (setattr(voice, "likeness", likeness), mine)[1])
        monkeypatch.setattr(type(voice), "wanted", property(lambda self: True))

        async def answer(said, *_):
            answered.append(said)
            return "answered"

        async def until(_):
            pass
        voice._answer, voice._until, voice.core.is_order = answer, until, lambda _: False
        talk = V.Talk(voice)
        talk.now, talk.said = "Sure, I will look at it now.", []
        talk.paused.set()
        asyncio.run(voice.turn(np.full(16000, 0.2, np.float32), None, talk, None, later))
        goes_on = not talk.paused.is_set() and not talk.stopped.is_set()
        return goes_on, answered
    return run


@pytest.mark.parametrize("text", ["haan yaar, theek hai.", "Sissy.", "That's right.", "Thank you.", "I'm not interested.", "Uh,", ""])
def test_a_noise_does_not_end_her_sentence(talking, text):
    assert talking(text) == (True, [])


@pytest.mark.parametrize("text, kw", [("Something is wrong with you, check it once.", {}), ("Open YouTube please.", {"mine": True, "likeness": .6}), ("What time is it?", {"by_name": True})])
def test_the_owner_can_still_interrupt(talking, text, kw):
    assert talking(text, **kw) == (False, [text])


def test_stop_still_stops_her(talking):
    assert talking("Stop.") == (False, [])


def test_only_close_speech_pauses_her():
    if not V.MODELS.exists():
        pytest.skip("speech models are not installed")
    voice = V.Voice(SimpleNamespace(settings=None))
    x, rate = voice.synthesize("Wait, that is not what I meant.", language="en")
    x = np.interp(np.arange(int(len(x) * V.RATE / rate)) * rate / V.RATE, np.arange(len(x)), x).astype(np.float32)[:V.BLOCK * 12]
    near = V.Near()
    near.start(x)
    rng = np.random.default_rng(1)
    n = V.BLOCK * 9
    knock = (rng.normal(size=n) * 0.4 * np.exp(-(np.arange(n) % (n // 2)) / 1500)).astype(np.float32)
    hum = (np.sin(np.arange(n) * 2 * np.pi * 180 / V.RATE) * 0.2).astype(np.float32)
    assert voice._speaks(x, near) and not voice._speaks(x * 0.1, near) and not voice._speaks(knock, near) and not voice._speaks(hum, near)
    stop, rate = voice.synthesize("Stop!", language="en")
    stop = np.interp(np.arange(int(len(stop) * V.RATE / rate)) * rate / V.RATE, np.arange(len(stop)), stop).astype(np.float32)
    whole = np.concatenate([np.zeros(n, np.float32), stop, np.zeros(V.BLOCK * 4, np.float32)])
    assert any(voice._speaks(whole[i:i + n], V.Near()) for i in range(V.BLOCK * 3, len(whole) - n + 1, V.BLOCK))


def test_a_lone_end_of_thinking_is_dropped():
    assert THOUGHT.sub("", "What did I do? </think> I did nothing.") == "What did I do? I did nothing."


@pytest.mark.parametrize("text", ["If there are any errors or bugs in you, please fix it by yourself.", "And I asked you to check any updates if you want to make it in yourself. What did you do about that?", "Can you fix yourself?", "check yourself"])
def test_she_does_not_promise_to_repair_herself(text):
    core = SimpleNamespace(online=True, voice=SimpleNamespace(error=""), telegram=None, gateway=SimpleNamespace(providers={}, health={}))
    assert selfcare.direct(core, text).startswith("I can't change my own code")


@pytest.mark.parametrize("text", ["Fix the bugs in my project", "check for windows updates", "restart the laptop", "remind me to look after myself", "can you improve my resume yourself"])
def test_other_requests_are_not_about_her(text):
    assert selfcare.direct(SimpleNamespace(), text) == ""


def test_restart_yourself():
    done = []
    assert "restarting" in selfcare.direct(SimpleNamespace(restart=lambda: done.append(1) or True), "restart yourself") and done
    assert "missing" in selfcare.direct(SimpleNamespace(restart=lambda: False), "Shadow, restart yourself please")


def test_playlist_mixes_the_searches_and_leaves_out_long_mixes(monkeypatch):
    async def found(words, web):
        return [(f"{words[0]}{i:010d}", f"{words} {i}") for i in range(5)]
    monkeypatch.setattr(watchtime, "songs", found)
    link, titles = asyncio.run(watchtime.make(["hindi gym", "telugu gym"], 4))
    assert titles == ["hindi gym 0", "telugu gym 0", "hindi gym 1", "telugu gym 1"]
    assert re.fullmatch(r"https://www\.youtube\.com/watch_videos\?video_ids=([\w-]{11},){3}[\w-]{11}", link)


def test_one_picture_uses_the_camera_that_shows_something(monkeypatch):
    shot = SimpleNamespace(read=lambda: (True, np.full((4, 4, 3), 90, np.uint8)), release=lambda: None)
    core = SimpleNamespace(emit=lambda *a: None, audit=SimpleNamespace(log=lambda *a: None), eyes=SimpleNamespace(watching=False, _open=lambda: shot))
    assert vision._snapshot(core).size == (4, 4)
    assert eyes.SEE.fullmatch("you never saw me do you want to see me?") and not eyes.SEE.fullmatch("do you want to see a movie?")


def test_only_the_webcam_is_opened_never_the_laptops_camera(monkeypatch):
    cv2 = pytest.importorskip("cv2")
    opened = []

    class Camera:
        def __init__(self, number, _): opened.append(number)
        def set(self, *_): pass
        def read(self): return True, np.full((4, 4, 3), 90, np.uint8)
        def release(self): pass
    monkeypatch.setattr(cv2, "VideoCapture", Camera)
    seen = eyes.Eyes(SimpleNamespace())
    monkeypatch.setattr(eyes, "cameras", lambda: [(0, "USB2.0 HD UVC WebCam"), (1, "ZEB LIVE PRO")])
    seen._open()
    assert opened == [1] and seen.name == "ZEB LIVE PRO"
    monkeypatch.setattr(eyes, "cameras", lambda: [(0, "USB2.0 HD UVC WebCam")])
    with pytest.raises(RuntimeError, match="not plugged in"):
        seen._open()
    assert opened == [1]


def test_a_playlist_needs_no_approval_even_after_reading_the_web():
    from shadow.actions import Risk
    tool = next(t for t in watchtime.build(SimpleNamespace()) if t.name == "make_playlist")
    assert tool.risk is Risk.READ and tool.safe_target({"searches": ["hindi gym songs"]}, None)
    assert not tool.safe_target({"searches": ["call 9876543210"]}, None)
