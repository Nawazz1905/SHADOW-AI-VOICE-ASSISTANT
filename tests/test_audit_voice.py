"""The microphone problem from the v0.1.0 audit: real speech models, synthetic speech, no microphone."""
import asyncio
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from shadow import voice as module
from shadow.voice import BLOCK, MODELS, RATE, Voice

pytestmark = pytest.mark.skipif(not MODELS.exists(), reason="speech models are not installed")
SPEED = 6
TALK = ["Did you call the doctor about the results?", "Yes, she said to come back on Friday.", "The rent is going up again next month.", "I will move some money from the savings account.",
        "Do not tell your brother about this yet.", "He will notice sooner or later.", "What should we cook for dinner tonight?", "Maybe rice and lentils, it is quick."]


@pytest.fixture(scope="module")
def audio():
    voice = Voice(SimpleNamespace(settings=None))

    def say(text):
        samples, rate = voice.synthesize(text, language="en")
        count = int(len(samples) * RATE / rate)
        return np.concatenate([np.interp(np.arange(count) * rate / RATE, np.arange(len(samples)), samples), np.zeros(int(RATE * 1.5))]).astype(np.float32)
    return say("Hey Shadow, what time is it?"), np.concatenate([say(t) for t in TALK])


def listen(monkeypatch, audio, heard):
    for name in ("IDLE_AFTER", "START_WITHIN", "FOLLOW_WITHIN"):
        monkeypatch.setattr(module, name, getattr(module, name, 25) / SPEED, raising=False)
    conf, clips = {"wake_enabled": True, "muted": False, "danger_mode": False}, []

    class Gateway:
        async def transcribe(self, wav, seconds=0, **_):
            clips.append(len(wav))
            return {"text": heard}

    async def handle(text, *_, **__):
        return "Fine."
    core = SimpleNamespace(settings=SimpleNamespace(get=lambda k, d=None: conf if k == "voice" else d), engine=SimpleNamespace(locked=False), gateway=Gateway(), emit=lambda *a: None, handle=handle, spawn=lambda c: asyncio.ensure_future(c))
    voice = Voice(core)

    async def speak(text):
        await asyncio.sleep(0.05)
    voice.speak = speak

    class Silent(module.Talk):
        def _put(self, text):
            pass
    monkeypatch.setattr(module, "Talk", Silent)
    monkeypatch.setattr(voice, "_chime", lambda: None)

    class Stream:
        def __init__(self, callback=None, **_):
            self.callback = callback

        def __enter__(self):
            def feed():
                for start in range(0, len(audio) - BLOCK, BLOCK):
                    self.callback(audio[start:start + BLOCK].reshape(-1, 1), BLOCK, None, None)
                    time.sleep(BLOCK / RATE / SPEED)
                conf["muted"] = True
            threading.Thread(target=feed, daemon=True).start()

        def __exit__(self, *_):
            pass
    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(InputStream=Stream))

    async def go():
        await asyncio.wait_for(asyncio.to_thread(voice._listen, asyncio.get_running_loop()), 90)
        await asyncio.sleep(0.2)
    asyncio.run(go())
    return len(clips)


def test_h3_nothing_is_sent_without_the_wake_word(audio, monkeypatch):
    assert listen(monkeypatch, audio[1], "hello") == 0


def test_h3_one_wake_word_sends_one_recording(audio, monkeypatch):
    assert listen(monkeypatch, np.concatenate(audio), "...") == 1  # nothing understood, so no follow-up either


def test_h3_a_conversation_ends_by_itself(audio, monkeypatch):
    assert 2 <= listen(monkeypatch, np.concatenate(audio), "what time is it") <= 1 + module.FOLLOW_UPS
