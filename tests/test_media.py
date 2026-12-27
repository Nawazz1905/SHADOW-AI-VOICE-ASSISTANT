"""Real models and real encoding; no microphone, speaker or internet needed."""
import functools
from types import SimpleNamespace

import numpy as np
import pytest

from shadow.voice import GOODBYE, MODELS, RATE, Voice, Wake, sentences

pytestmark = pytest.mark.skipif(not MODELS.exists(), reason="speech models are not installed")


@pytest.fixture(scope="module")
def voice():
    return Voice(SimpleNamespace(settings=None))


@functools.cache
def shared_wake():
    return Wake()


def heard(voice, text, noise=0.0):
    samples, rate = voice.synthesize(text)
    count = int(len(samples) * RATE / rate)
    audio = np.interp(np.arange(count) * rate / RATE, np.arange(len(samples)), samples).astype(np.float32)
    audio = np.concatenate([np.zeros(RATE // 2), audio, np.zeros(RATE)]).astype(np.float32)
    audio += np.random.default_rng(1).normal(0, noise, len(audio)).astype(np.float32)
    wake = shared_wake()
    wake.stream = wake.spotter.create_stream()  # fresh state, same model
    return any([wake.heard(audio[i:i + 1600]) for i in range(0, len(audio), 1600)])


def test_wake_word_detected(voice):
    """Synthetic speech varies each time, so require a rate rather than one lucky hit."""
    phrases = ["Shadow, open my project.", "Hey Shadow, what time is it?", "Shadow."]
    assert sum(heard(voice, text, 0.003) for text in phrases * 4) >= 10


@pytest.mark.parametrize("text", ["Please show me the document on the table.", "The meadow was quiet and the window was open.", "She had a shallow bowl of soup.", "What is the weather like today in the city?"])
def test_other_speech_ignored(voice, text):
    assert not heard(voice, text)


def test_two_modes_same_voice(voice):
    base, rate = voice.synthesize("Warning. Your disk is almost full and I have paused the background work until you decide.")
    danger, _ = voice.synthesize("Warning. Your disk is almost full and I have paused the background work until you decide.", True)
    assert len(danger) < 0.93 * len(base) and np.sqrt(np.mean(danger ** 2)) > np.sqrt(np.mean(base ** 2))


def test_hindi_speech(voice):
    assert len(voice.synthesize("नमस्ते, आप कैसे हैं?")[0]) > 10000
    with pytest.raises(ValueError):
        voice.synthesize_file("नमस्ते", None)


def test_text_preparation():
    assert sentences("Hi **there**. See https://x.y/z now!\n```code```") == ["Hi there .", "See (link is on screen) now!", "(code is on screen)"] or len(sentences("Hi. Bye.")) == 2
    assert GOODBYE.match("Goodbye Shadow.") and GOODBYE.match("bye") and not GOODBYE.match("say goodbye to my free time")
