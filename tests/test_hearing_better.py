"""24 December: "close yourself" heard as "close your cell", the owner taken for a guest, and small models answering while big ones were free."""
import asyncio
import io
import wave
from types import SimpleNamespace

import numpy as np
import pytest

from shadow import orders
from shadow import voice as module
from shadow.voice import MODELS, RATE, Voice, mend
from test_core import make  # noqa: F401
from test_gateway import ASK, run

ears = pytest.mark.skipif(not MODELS.exists(), reason="speech models are not installed")


@pytest.mark.parametrize("heard,meant", [("close the event calendar and close your cell.", "close the event calendar and close yourself."), ("Close event calendar and close your self shadow.", "Close event calendar and close yourself shadow."),
                                         ("close the class chrome", "close Chrome"), ("Open WhatsApp and also open Claudet.", "Open WhatsApp and also open Claude."), ("open the cloud storage page", "open the cloud storage page"),
                                         ("I want to sell your cell phone", "I want to sell your cell phone"), ("open event calender", "open event calendar"), ("Close Chrome.", "Close Chrome.")])
def test_known_mishearings_are_put_right(heard, meant):
    assert mend(heard) == meant


def test_closing_two_things_at_once(make):  # noqa: F811
    core = make()
    parts = core._together(mend("Close event calendar and close your self shadow."))
    assert len(parts) == 2 and orders.CLOSE_SELF.fullmatch(parts[1])


def talk(scores, monkeypatch):
    """What a turn does for sentences with these likenesses: (text, taken as whom)."""
    got, said, asked = [], [], []

    async def transcribe(*a, **k):
        return {"text": said[-1]}

    async def ask_phone(text):
        asked.append(text)
        return False
    core = SimpleNamespace(settings=SimpleNamespace(get=lambda k, d=None: {"wake_enabled": True, "muted": False} if k == "voice" else d), engine=SimpleNamespace(locked=False), principal="owner", emit=lambda *a: None,
                           gateway=SimpleNamespace(transcribe=transcribe), is_order=lambda t: True, can_ask_phone=lambda: True, ask_phone=ask_phone)
    voice = Voice(core)

    async def answer(text, principal, *_):
        got.append((text, principal))
        return "answered"

    async def speak(text):
        pass
    voice._answer, voice.speak = answer, speak
    for text, score in scores:
        said.append(text)
        voice.owner = SimpleNamespace(enrolled=True, limit=.43, score=lambda x, s=score: (None, 0.0) if s is None else (s >= .43, s))
        asyncio.run(voice.turn(np.ones(RATE * 2, dtype=np.float32) * .1))
    return got, asked


def test_a_friend_who_sounds_a_little_like_the_owner_is_not_them(monkeypatch):
    got, asked = talk([("Any reminders?", .6), ("Close yourself.", .36), ("Open your settings.", .32), ("Any reminders?", .6)], monkeypatch)  # 25 December, a friend at the laptop
    assert got == [("Any reminders?", "owner")] * 2 and asked == ["Close yourself.", "Open your settings."]


def test_a_sound_too_short_to_judge_belongs_to_whoever_spoke_before(monkeypatch):
    got, asked = talk([("Close Chrome.", None), ("Open Chrome", .3), ("Close it.", None), ("Any reminders?", .6), ("Close it.", None)], monkeypatch)
    assert [x for x, _ in got] == ["Close Chrome.", "Any reminders?", "Close it."] and asked == ["Open Chrome", "Close it."]


@ears
def test_soft_word_endings_reach_the_recogniser(monkeypatch):
    import test_ears
    maker = Voice(SimpleNamespace(settings=None))
    x, rate = maker.synthesize("Hey Shadow, close the calendar and minimize yourself.", language="en")
    n = int(len(x) * RATE / rate)
    x = np.interp(np.arange(n) * rate / RATE, np.arange(len(x)), x).astype(np.float32)
    x = test_ears.level(x * np.linspace(1, .12, n), -26).astype(np.float32)
    clips = []
    real = module.to_wav

    def keep(samples, rate):
        clips.append(samples)
        return real(samples, rate)
    monkeypatch.setattr(module, "to_wav", keep)
    scene = test_ears.scene(x, None, 7)
    scene += np.random.default_rng(1).normal(size=len(scene)).astype(np.float32) * 5e-4
    sent, _ = test_ears.listen(monkeypatch, scene)
    assert sent and np.mean(clips[0] == 0) < .02  # nothing is cut out to pure silence
    with wave.open(io.BytesIO(real(clips[0], RATE))) as w:
        assert w.getnframes() == len(clips[0])


def test_a_big_model_elsewhere_goes_before_a_small_one_here(env):
    async def s(g, a, b):
        a.mode = "429"
        b.mode = "ok"
        assert (await g.chat(ASK, purpose="chat"))["_provider"] == "b/free-model"
        assert [x["model"] for x in a.bodies] == ["free-120b"]
        b.mode = "500"
        a.mode = "ok"
        assert (await g.chat(ASK, purpose="chat"))["_provider"] == "a/free-20b"  # and it still helps when nothing else is left
    run(env, s, models=("free-120b", "free-20b"), fast=(r"free-120b", r"free-20b"))
