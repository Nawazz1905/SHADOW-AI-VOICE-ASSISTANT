"""Everyday basics without any AI."""
import asyncio
import datetime as dt
import time
from types import SimpleNamespace as NS

import pytest

from shadow import basics
from test_core import make  # noqa: F401
from test_life import NOW, core  # noqa: F401


@pytest.fixture
def b(core, monkeypatch):  # noqa: F811
    monkeypatch.setattr(core.basics, "now", lambda: NOW)
    return core


@pytest.mark.parametrize("text,answer", [
    ("what is 18% of 2,400", "432."), ("45*12", "540."), ("what's 7 plus 5", "12."), ("calculate (3+4)*2^3", "56."), ("10 divided by 4", "2.5."), ("5/0 =", "You can't divide by zero."), ("convert 10 km to miles", "6.2137 miles."),
    ("100 f to c", "37.8°C."), ("5 kg in pounds", "11.0231 pounds."), ("days until 1 january", "9 days, it's a Friday."), ("what's the date today", "Wednesday, 23 December 2026.")])
def test_answers(b, text, answer):
    assert b.say(text) == answer


@pytest.mark.parametrize("text", ["24/7", "12/3", "bench press 3x8", "9876543210", "i have 5 kg in my bag", "10", "add ravi to the group", "set a timer", "what time is it in the movie", "9**9**9**9", "2020-2024", "remind me in 10 minutes"])
def test_ordinary_words_are_left_alone(b, text):
    assert asyncio.run(b.basics.answer(text)) is None


def test_no_code_in_a_sum():
    for bad in ("__import__('os')", "a+1", "9^9999", "(1).real"):
        with pytest.raises((ValueError, SyntaxError, OverflowError)):
            basics.work_out(bad)


def test_lists(b):
    assert "Added milk, eggs" in b.say("add milk and eggs to my shopping list") and "- milk" in b.say("show my shopping list")
    assert b.say("remove milk from my shopping list") == "Off the list: milk." and "isn't on" in b.say("remove bread from my shopping list")
    assert "It had: eggs" in b.say("clear my shopping list")


def test_keys_never_go_to_a_closed_or_wrong_window(b):
    pressed = []
    window = [(1, "chrome", "YouTube")]
    b.hands = NS(front=lambda: window[0], press=lambda *k: pressed.append(k))
    assert b.say("open a new tab") == "New tab." and pressed == [(0x11, 0x54)]
    window[0] = (1, "claude", "Claude")
    assert "must not control" in b.say("scroll down")
    window[0] = (1, "notepad", "a")
    assert "isn't in front" in b.say("refresh the page")
    window[0] = (0, "", "")
    assert "locked" in b.say("new tab") and len(pressed) == 1
