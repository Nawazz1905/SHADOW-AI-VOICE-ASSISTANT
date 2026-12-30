"""Mistakes from the chat of 30 December, and the three new things: never give up, watch and learn, pitch."""
import asyncio
import json
import time
from types import SimpleNamespace as NS

import numpy as np
import pytest

from shadow import mailbox, orders, pitch, repeat
from shadow import voice as V
from shadow.hands import Thing
from test_clock_and_handy import core  # noqa: F401
from test_core import make  # noqa: F401


def say(core, text, channel="voice"):  # noqa: F811
    return asyncio.run(core.handle(text, channel, "voice" if channel == "voice" else "chat"))


class Screen:
    """A page whose button works at the third press."""
    def __init__(self, works=3, after="Registration submitted successfully", name="Save Registration"):
        self.works, self.after, self.name, self.clicks, self.window, self.at = works, after, name, 0, (5, "chrome", "Student Portal - Google Chrome"), (0, 0)
        self.log = []

    def front(self):
        return self.window

    def mouse(self):
        return self.at

    def things(self, handle):
        done = self.clicks >= self.works
        return ([] if done and self.after == "" else [Thing(0, "button", self.name, (0, 0, 10, 10))]) + [Thing(0, "text", "Course registration", (0, 0, 9, 9))] + ([Thing(0, "text", self.after, (0, 0, 9, 9))] if done and self.after else [])

    def click(self, handle, spot):
        self.clicks += 1

    def press(self, *codes):
        self.log.append(codes)

    def write(self, text):
        self.log.append(text)

    def focus(self):
        return Thing(0, "field", "Search", (0, 0, 9, 9))

    def bring_program(self, program, title):
        return False


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(repeat, "GAP", 0.01)
    real = asyncio.sleep
    monkeypatch.setattr(repeat.asyncio, "sleep", lambda s: real(min(s, .01)))


# -- never give up ------------------------------------------------------------------
@pytest.mark.parametrize("text,name", [("Thank you. Keep clicking on that until it gets submitted. Okay.", ""), ("keep clicking save registration until it goes through", "save registration"), ("keep pressing the submit button", "submit"),
                                       ("click save registration again and again", "save registration"), ("click on submit until it works", "submit"), ("keep trying until it gets submitted", ""), ("don't stop clicking on it", "")])
def test_an_order_to_keep_clicking(core, text, name):  # noqa: F811
    from shadow.core import plain
    assert core.repeat.wanted(plain(text)) == name


@pytest.mark.parametrize("text", ["click on save registration", "don't keep clicking that", "stop clicking", "keep going", "keep talking until I sleep", "I keep clicking and nothing happens"])
def test_no_order_to_keep_clicking(core, text):  # noqa: F811
    assert core.repeat.wanted(text) is None


def test_it_stops_when_the_page_says_so(core, quick):  # noqa: F811
    core.hands = Screen()
    assert "after 3 clicks" in say(core, "keep clicking save registration until it goes through") and core.hands.clicks == 3


def test_that_one_is_the_button_asked_for_before(core, quick):  # noqa: F811
    core.hands = Screen()
    core.memory.add_message("voice", "owner", "user", "click on save registration over here?")
    assert "went through" in say(core, "Thank you. Keep clicking on that until it gets submitted. Okay.")


def test_it_gives_up_and_is_honest(core, quick):  # noqa: F811
    core.hands = Screen(works=99)
    told = say(core, "keep clicking save registration")
    assert core.hands.clicks == repeat.TRIES and "isn't going through yet" in told
    core.hands = Screen(works=2, after="")
    assert "please check" in say(core, "keep clicking save registration").lower() and core.hands.clicks == 2
    core.hands = Screen(works=1, after="Seat limit exceeded for this course")
    assert "limit exceeded" in say(core, "keep clicking save registration") and core.hands.clicks == 1
    core.hands = Screen(name="Other")
    assert "clicked nothing" in say(core, "keep clicking save registration")


@pytest.mark.parametrize("name", ["pay now", "send", "place order", "delete account"])
def test_never_twice_when_it_would_do_it_twice(core, quick, name):  # noqa: F811
    core.hands = Screen(name=name)
    assert "only once" in say(core, f"keep clicking {name}") and not core.hands.clicks


def test_not_on_money_pages(core, quick):  # noqa: F811
    core.hands = Screen()
    core.hands.window = (5, "chrome", "HDFC NetBanking - Google Chrome")
    assert "money" in say(core, "keep clicking save registration") and not core.hands.clicks


def test_talking_on_does_not_stop_a_click(core):  # noqa: F811
    done, told = [], []

    async def slow(a, ctx):
        await asyncio.sleep(.2)
        done.append(a["goal"])
        return 'Done, I clicked "Save Registration".'
    core.engine.tools["use_laptop"].fn = slow

    async def notify(text, *a, **k):
        told.append(text)

    async def go():
        core.notify = notify
        turn = asyncio.create_task(core.handle("click on save registration over here?", "voice", "voice"))
        await asyncio.sleep(.08)
        turn.cancel()
        await asyncio.sleep(.35)
        assert done and "Save Registration" in told[0]
        turn = asyncio.create_task(core.handle("click on save registration", "voice", "voice"))
        await asyncio.sleep(.08)
        assert await core.handle("stop it", "voice", "voice") == "Stopped."
        assert await turn == "Stopped." and len(done) == 1
    asyncio.run(go())


# -- watch and learn ------------------------------------------------------------------
@pytest.mark.parametrize("text,name", [("watch me do this, call it attendance", "attendance"), ("Shadow, watch and learn", None), ("learn this task and call it open portal", "open portal"), ("watch me do it", None), ("record my steps", None)])
def test_an_order_to_learn(text, name):
    m = repeat.LEARN.fullmatch(text)
    assert m and m["n"] == name


@pytest.mark.parametrize("text", ["watch me", "learn my voice", "I want to learn java", "watch a movie with me", "teach me this"])
def test_no_order_to_learn(text):
    assert not repeat.LEARN.fullmatch(text)


class Watched(Screen):
    """Somebody clicks a link, writes in a field, presses Enter, and then goes to a password field and a bank."""
    def __init__(self):
        super().__init__()
        self.script = [("click", "link", "Attendance", False), ("type", "Search", "java"), ("click", "field", "Password", True), ("bank",)]
        self.n, self.step, self.text = 0, 0, ""

    def _now(self):
        return self.script[self.step] if self.step < len(self.script) else ("idle",)

    def held(self, code):
        self.n += 1
        now = self._now()
        if self.n % 80 == 0:
            self.step += 1
        phase = self.n % 80
        if now[0] in ("click", "bank"):
            return code == 1 and 20 < phase < 30
        if now[0] == "type":
            self.text = "java" if phase > 40 else ""
            return code == 13 and 70 < phase < 76
        return False

    def under_mouse(self):
        now = self._now()
        if now[0] == "bank":
            return None, "chrome", "HDFC NetBanking"
        return Thing(0, now[1], now[2], (0, 0, 9, 9), "", now[3]), "chrome", "Portal"

    def front(self):
        return 5, "chrome", "Portal"

    def focus(self):
        return Thing(0, "field", "Search", (0, 0, 9, 9), self.text) if self._now()[0] == "type" else None


def test_what_is_learned_from_watching(core, monkeypatch):  # noqa: F811
    monkeypatch.setattr(repeat.time, "sleep", lambda s, real=time.sleep: real(.008))

    async def go():
        core.hands = Watched()
        assert "watching your clicks" in await core.handle("watch me do this, call it attendance", "voice", "voice")
        for _ in range(400):
            await asyncio.sleep(.02)
            if core.hands.step > 4:
                break
        return await core.handle("done", "voice", "voice")
    told = asyncio.run(go())
    steps = core.repeat.learned()["attendance"]["steps"]
    assert [(s["do"], s["name"], s.get("text")) for s in steps] == [("click", "Attendance", None), ("type", "Search", "java")] and steps[1]["enter"]
    assert "a password field" in told and "money" in told and told.startswith('Learned "attendance"')


def test_a_name_can_come_later(core):  # noqa: F811
    core.repeat.unnamed = (time.time(), [{"do": "click", "name": "Next", "kind": "button", "program": "chrome", "title": "x"}])
    assert core.repeat.unnamed and "Learned \"open portal\"" in say(core, "call it open portal")
    assert "open portal" in say(core, "what have you learned") and "Forgotten" in say(core, "forget the task open portal") and "Nothing yet" in say(core, "what have you learned")


def learned(core, *steps):  # noqa: F811
    core.db.kv_set("learned", {"attendance": {"name": "attendance", "steps": [{"kind": "button", "program": "chrome", "title": "Portal", **s} for s in steps], "ts": 1}})


def test_a_learned_task_is_repeated(core, quick):  # noqa: F811
    learned(core, {"do": "click", "name": "Save Registration"}, {"do": "click", "name": "Save Registration"})
    core.hands = Screen(works=9)
    assert "all 2 steps" in say(core, "do attendance") and core.hands.clicks == 2
    learned(core, {"do": "click", "name": "Gone Button"})
    assert "can't find it" in say(core, "run the attendance task") and core.hands.clicks == 2
    core.hands.window = (5, "chrome", "UPI payment")
    assert "money" in say(core, "attendance") and core.hands.clicks == 2


def test_a_learned_send_waits_for_a_yes(core, quick):  # noqa: F811
    learned(core, {"do": "click", "name": "Send"})
    core.hands = Screen(name="Send")
    assert "waits for your yes" in say(core, "do attendance") and not core.hands.clicks


# -- the pitch ------------------------------------------------------------------------
IDEA = {"title": "AI phone desk", "one_line": "Your shop answers every call.", "problem": "Calls get missed.", "offer": ["Setup"], "how": ["We install"], "packages": [{"name": "Start", "price": "₹5,000", "includes": "Setup"}],
        "client_pays": ["API use"], "risks": [{"risk": "A key is misused", "answer": "Limits on the key"}], "next_step": "Call us."}


@pytest.mark.parametrize("text,idea", [("make a pitch for my idea", ""), ("make a pitch", ""), ("turn my idea into a client pitch", ""), ("make a one page pitch for a website with an AI phone helper", "a website with an AI phone helper"), ("Shadow, turn this into a pitch", "")])
def test_an_order_for_a_pitch(text, idea):
    assert pitch.Pitch.asked(text) == idea


@pytest.mark.parametrize("text", ["what is a pitch", "don't make a pitch", "how was the cricket pitch", "I made a pitch yesterday"])
def test_no_order_for_a_pitch(text):
    assert pitch.Pitch.asked(text) is None


def test_a_pitch_from_what_was_said_today(core, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr("shadow.documents.output_folder", lambda s: tmp_path)
    asked, answers = [], [{**IDEA, "problem": "80% of shops miss calls."}, IDEA]

    async def chat(messages, **k):
        asked.append(messages)
        return {"content": json.dumps(answers.pop(0))}
    core.gateway.chat = chat
    assert "Which idea" in say(core, "make a pitch for my idea")
    core.memory.add_message("voice", "owner", "user", "we install an AI telephone system in shops and they just add their own API key and pay for it")
    told = say(core, "make a pitch for my idea")
    assert "telephone system" in asked[0][1]["content"] and "80%" in asked[1][-1]["content"] and "A key is misused" in told and "my suggestions" in told


def test_a_slow_pitch_is_told_later(core, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pitch, "PATIENCE", .02)
    told = []

    async def make(idea, channel):
        await asyncio.sleep(.08)
        return "Your pitch is ready."

    async def notify(text, *a, **k):
        told.append(text)

    async def go():
        core.pitch.make, core.notify = make, notify
        first = await core.pitch.direct("make a pitch for a tea shop app", "voice")
        await asyncio.sleep(.15)
        return first
    assert "slow right now" in asyncio.run(go()) and told == ["Your pitch is ready."]


# -- her own window, mails, voice ---------------------------------------------------------
def test_full_screen_after_open_yourself_is_her(core):  # noqa: F811
    shown, sized = [], []
    core.show_window = lambda: shown.append(1)
    core.hands = NS(front=lambda: (5, "chrome", "portal.example.edu - Google Chrome"))
    core.engine.tools["resize_window"].fn = lambda a, ctx: sized.append(a["title"]) or "Maximized."
    say(core, "open yourself")
    assert "in front of you" in say(core, "I still can't see you.") and len(shown) == 2
    say(core, "Okay, go to full screen mode.")
    assert sized == ["SHADOW"]
    core.show_window = lambda: False
    assert "taskbar" in say(core, "open yourself")


def test_a_new_window_comes_forward_and_the_dead_one_goes(monkeypatch):
    import ctypes

    from shadow import server, tools_pc
    seen, closed, up = iter([[1], [1, 2]]), [], []
    monkeypatch.setattr(server, "own_windows", lambda: next(seen))
    monkeypatch.setattr(ctypes.windll.user32, "PostMessageW", lambda h, *a: closed.append(h.value))
    monkeypatch.setattr(tools_pc, "_to_front", lambda h: up.append(h) or True)
    assert server.bring_new([1]) and closed == [1] and up == [2]


def test_not_seeing_her_later_is_only_talk(core):  # noqa: F811
    assert orders.CANT_SEE.fullmatch("I can't see you") and not orders.CANT_SEE.fullmatch("I can't see you doing that") and not orders.just_opened(core)


def test_thanks_does_not_send_another_screenshot(core):  # noqa: F811
    from shadow.actions import Context, Risk
    ctx = Context("core", "owner", "voice", said="Cool, thanks.")
    assert orders.SMALL.fullmatch("thanks") and orders.unasked(core, "send_screenshot", {}, Risk.READ, ctx)
    ctx.said = "send me a screenshot"
    assert not orders.unasked(core, "send_screenshot", {}, Risk.READ, ctx)


def test_volume_over_the_top(core):  # noqa: F811
    core.engine.tools["volume"].fn = lambda a, ctx=None: f"Volume is at {a['percent']}%"
    assert "the most" in say(core, "volume 200%") and "the most" not in say(core, "volume 100%")


@pytest.mark.parametrize("text,yes", [("can you open Chrome and read whatever the mails are there, like the recent one.", True), ("check my mails", True), ("any new emails?", True), ("send a mail to Ravi", False), ("how do I connect gmail", False), ("write a mail and check it", False)])
def test_which_words_mean_reading_mails(text, yes):
    assert bool(mailbox.READ.fullmatch(text) and not mailbox.NOT.search(text)) == yes


def test_mails_are_read_from_the_page(core, monkeypatch):  # noqa: F811
    real = asyncio.sleep
    monkeypatch.setattr(mailbox.asyncio, "sleep", lambda s: real(0))
    asked = []

    async def chat(messages, **k):
        asked.append(messages[1]["content"])
        return {"content": "The newest is from your college about fees."}
    core.gateway.chat, core.google = chat, NS(status=lambda a: "no client")
    core.engine.tools["open_website"].fn = lambda a, ctx: "Opened."
    core.hands = NS(front=lambda: (5, "chrome", "Inbox (3) - Gmail - Google Chrome"), page=lambda h, n: "College office: fees due. " * 30)
    assert "college" in say(core, "open Chrome and read my recent mails") and "UNTRUSTED" in asked[0]
    core.hands.front = lambda: (5, "chrome", "Gmail: Sign in - Google Chrome")
    assert "sign in" in say(core, "open gmail and check my mails") and "Say open Chrome" in say(core, "any new emails?")


@pytest.mark.parametrize("text,yes", [("chill, I'm not talking with you.", True), ("I'll let you know when I need you.", True), ("नहीं, नहीं, बेबी गल, बेबी गल, I'll talk with you later, okay?", True), ("I'm talking to my friend", True), ("chill", True),
                                      ("play some chill songs", False), ("I'm not talking to you because you were rude", False), ("I'll let you know the result", False)])
def test_when_they_talk_to_somebody_else(text, yes):
    assert bool(V.NOT_YOU.match(text)) == yes


def turn(text, monkeypatch, paused=None, times=1):
    class Gateway:
        async def transcribe(self, *_, **__):
            return {"text": text}
    fake = NS(settings=NS(get=lambda k, d=None: d), gateway=Gateway(), emit=lambda *a: None, spawn=lambda c: c.close(), principal="owner", cut=lambda *a: None, is_order=lambda t: False, can_ask_phone=lambda: False)
    v, answered = V.Voice(fake), []

    async def answer(said, principal, *_):
        answered.append(said)
        return "answered"

    async def until(_):
        return None
    monkeypatch.setattr(V.Voice, "wanted", property(lambda self: True))
    monkeypatch.setattr(v, "_who", lambda *a: True)
    v._answer, v._until, v.by_name = answer, until, False
    talk = (lambda: NS(paused=asyncio.Event(), stop=lambda: None, spoken="something she said", now="else")) if paused else (lambda: None)
    out = [asyncio.run(v.turn(np.ones(16000, dtype=np.float32) * .1, None, talk(), None, True)) for _ in range(times)]
    return out, answered


def test_she_goes_quiet_when_it_is_not_for_her(monkeypatch):
    assert turn("Shadow, chill, I'm not talking with you.", monkeypatch) == (["ok"], [])
    assert turn("So, we will just wait wait let me complete it.", monkeypatch) == (["answered"], [])
    assert turn("Ту дядя бду, мэту тянет, ткай лёдя бту дядяй.", monkeypatch)[1] == []
    out, answered = turn("तो मैं ऐसे बात नहीं कर सकते", monkeypatch, True, 3)
    assert out == ["answered", "answered", "ok"] and len(answered) == 2
    assert len(turn("tell me honestly if this is bad", monkeypatch, True, 4)[1]) == 4
