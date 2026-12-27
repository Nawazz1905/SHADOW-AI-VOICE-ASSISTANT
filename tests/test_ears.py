"""The listening loop with real speech models and synthetic voices: background talk, being called, strangers. No microphone, no network."""
import asyncio
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from shadow import voice as module
from shadow.voice import BLOCK, MODELS, RATE, Near, Voice, loudness

pytestmark = pytest.mark.skipif(not MODELS.exists(), reason="speech models are not installed")
SPEED = 4


def level(x, db):
    return x * 10 ** ((db - loudness(x)) / 20)


@pytest.fixture(scope="module")
def say():
    voice = Voice(SimpleNamespace(settings=None))

    def made(text, language="en"):
        x, rate = voice.synthesize(text, language=language)
        n = int(len(x) * RATE / rate)
        return np.interp(np.arange(n) * rate / RATE, np.arange(len(x)), x).astype(np.float32)
    return made


@pytest.fixture(scope="module")
def tv(say):
    return np.concatenate([say(t, "video") for t in ("The minister said on Tuesday that the new road will open before the end of the year.", "Officials expect heavy traffic for several weeks while the work goes on.")] * 2)


def listen(monkeypatch, audio, name="", owner=None):
    """(seconds in the audio at which each recording was sent, lengths, what she said by herself)"""
    conf, sent, spoken, at = {"wake_enabled": True, "muted": False, "danger_mode": False}, [], [], [0]

    class Gateway:
        async def transcribe(self, wav, seconds=0, **_):
            sent.append((round(at[0] / RATE, 1), round(seconds, 1)))
            return {"text": "..."}
    core = SimpleNamespace(settings=SimpleNamespace(get=lambda k, d=None: conf if k == "voice" else name if k == "owner_name" else d), engine=SimpleNamespace(locked=False), gateway=Gateway(),
                           emit=lambda *a: None, spawn=lambda c: c.close(), principal="owner")
    voice = Voice(core)
    voice.owner = owner
    monkeypatch.setattr(voice, "_chime", lambda: spoken.append("chime"))
    if name:
        voice._make_greetings()
        real = voice._greet
        monkeypatch.setattr(voice, "_greet", lambda loop: (real(loop), spoken.append(voice._last_greeting)))

    class Out:
        __init__ = lambda self, **_: None
        __enter__ = lambda self: self
        __exit__ = lambda self, *_: None
        write = lambda self, block: time.sleep(len(block) / 22050 / SPEED)

    class Stream:
        def __init__(self, callback=None, **_):
            self.callback = callback

        def __enter__(self):
            def feed():
                for start in range(0, len(audio) - BLOCK, BLOCK):
                    at[0] = start
                    self.callback(audio[start:start + BLOCK].reshape(-1, 1), BLOCK, None, None)
                    time.sleep(BLOCK / RATE / SPEED)
                conf["muted"] = True
            threading.Thread(target=feed, daemon=True).start()

        def __exit__(self, *_):
            pass
    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(InputStream=Stream, OutputStream=Out))

    async def go():
        await asyncio.wait_for(asyncio.to_thread(voice._listen, asyncio.get_running_loop()), 60)
        await asyncio.sleep(0.2)
    asyncio.run(go())
    return sent, spoken


def scene(speech, background, seconds):
    x = np.resize(background, seconds * RATE).astype(np.float32) if background is not None else np.zeros(seconds * RATE, dtype=np.float32)
    x = x.copy()
    x[RATE:RATE + len(speech)] += speech
    return x


@pytest.mark.parametrize("db", [None, -48, -38])
def test_a_television_does_not_keep_her_waiting(say, tv, monkeypatch, db):
    me = level(say("Hey Shadow, what is the weather going to be like tomorrow?"), -26)
    sent, _ = listen(monkeypatch, scene(me, level(tv, db) if db else None, 9))
    assert sent and sent[0][0] - (1 + len(me) / RATE) < 1.5, sent


def test_someone_nearly_as_loud_is_told_apart_by_the_voice(say, tv, monkeypatch):
    me = level(say("Hey Shadow, what is the weather going to be like tomorrow evening after the gym?"), -26)
    voice_of = lambda x: 0.05 if x is not None and loudness(x[-RATE:]) < -29 else 0.7  # in this scene only the television is this quiet
    owner = SimpleNamespace(enrolled=True, limit=0.43, score=lambda x: (voice_of(x) > 0.43, voice_of(x)))
    loud = level(tv, -31)
    loud[:RATE * 2] *= 0.1  # it gets loud after her name; hearing the name itself over it is another matter, and a matter of luck
    sent, _ = listen(monkeypatch, scene(me, loud, 12), owner=owner)
    assert sent and sent[0][0] - (1 + len(me) / RATE) < 4.5, sent


def test_called_by_name_she_answers_and_then_listens(say, monkeypatch):
    call, ask = level(say("Hey Shadow!"), -26), level(say("What time is it in London?"), -26)
    x = scene(np.concatenate([call, np.zeros(int(RATE * 2.6), dtype=np.float32), ask]), None, 9)
    sent, spoken = listen(monkeypatch, x, name="Sam")
    assert len(spoken) == 1 and spoken[0] != "chime" and len(sent) == 1, (sent, spoken)


def test_she_does_not_talk_into_a_request(say, monkeypatch):
    sent, spoken = listen(monkeypatch, scene(level(say("Hey Shadow, what time is it in London right now?"), -26), None, 7), name="Sam")
    assert not spoken and len(sent) == 1


def test_a_stranger_gets_no_answer(monkeypatch):
    said = []

    async def transcribe(*a, **k):
        return {"text": "what is on the screen"}

    async def handle(*a, **k):
        said.append(a)
        return "x"
    core = SimpleNamespace(settings=SimpleNamespace(get=lambda k, d=None: {"wake_enabled": True, "muted": False} if k == "voice" else d), engine=SimpleNamespace(locked=False), principal="owner",
                           gateway=SimpleNamespace(transcribe=transcribe), emit=lambda *a: None, handle=handle)
    voice = Voice(core)
    voice.owner = SimpleNamespace(enrolled=True, limit=0.43, score=lambda x: (False, 0.05))
    assert asyncio.run(voice.turn(np.ones(RATE * 2, dtype=np.float32) * 0.1)) == "ok" and not said


def test_near_follows_a_softer_voice():
    near, tone = Near(), np.sin(np.arange(BLOCK) * 0.3).astype(np.float32)
    near.start(np.tile(tone * 0.1, 8))
    soft = tone * 0.02  # 14 dB softer than the call
    assert not near.take(soft).any()
    assert any(near.take(soft).any() for _ in range(40))


def test_hum_is_taken_out_and_the_voice_stays():
    t = np.arange(RATE * 2) / RATE
    run = lambda x: (lambda clean: np.concatenate([clean(x[i:i + BLOCK].astype(np.float32)) for i in range(0, len(x), BLOCK)]))(module.Clean())[RATE:]
    assert loudness(run(np.sin(2 * np.pi * 45 * t) + 0.1)) < -22  # it went in at -3
    assert abs(loudness(run(np.sin(2 * np.pi * 220 * t))) - loudness(np.sin(2 * np.pi * 220 * t))) < 0.5


@pytest.mark.parametrize("names, wanted", [(["Microphone (ZEB LIVE PRO)", "Microphone Array (Realtek"], 1), (["Microphone Array (Realtek"], 0), (["Headset (Buds 3)", "Microphone Array (Realtek"], 1), (["Microphone (ZEB LIVE PRO)"], None)])
def test_always_the_laptops_own_microphone(names, wanted):
    devices = [{"name": n, "max_input_channels": 1, "hostapi": 0} for n in names]
    assert module.own_microphone(SimpleNamespace(query_devices=lambda i=None, kind=None: devices[0] if kind else devices)) == wanted


def test_wireless_earphones_are_woken_first():
    named = lambda name: SimpleNamespace(query_devices=lambda kind=None: {"name": name})
    voice = SimpleNamespace(played=[])
    assert len(module.waking(named("Headphones (OnePlus Nord Buds)"), voice, 22050)) == 13230 and not len(module.waking(named("Speakers (Realtek)"), voice, 22050))
    voice.played = [(time.monotonic(), -30.0)]
    assert not len(module.waking(named("Headphones (OnePlus Nord Buds)"), voice, 22050))
