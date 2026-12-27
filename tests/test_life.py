"""Birthdays, gym coach, smoke, water and money, exam mode. The AI is imitated here."""
import asyncio
import datetime as dt
import json
import time
from zoneinfo import ZoneInfo

import pytest

from shadow import life
from shadow.actions import Context
from shadow.gateway import NoProvider
from test_core import make  # noqa: F401

NOW = dt.datetime(2026, 12, 23, 17, 0, tzinfo=ZoneInfo("Asia/Kolkata"))


@pytest.fixture
def core(make, monkeypatch):  # noqa: F811
    core = make()
    core.at, core.replies, core.asked = NOW, [], []

    async def chat(messages, *a, **k):
        assert core.replies, "no AI is needed for this"
        core.asked.append(messages[-1]["content"])
        reply = core.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return {"role": "assistant", "content": reply}
    monkeypatch.setattr(core.gateway, "chat", chat)
    monkeypatch.setattr(core.planner, "now", lambda: core.at)
    core.say = lambda text, channel="telegram": asyncio.run(core.handle(text, channel))
    return core


def test_birthdays_are_told_before_and_on_the_day_once(core):
    assert "in 3 days" in core.say("Ravi's birthday is 26 December 2004") and "in 79 days" in core.say("remember that Sana's bday is on March 12th")
    assert core.life.dates()[0]["age"] == 22 and "Ravi" in core.say("show my birthdays")
    first = core.life.dates_due()
    assert first == [("Ravi's birthday is in 3 days, Saturday 26 December.", False)] and core.life.dates_due() == []
    core.at = NOW.replace(day=26, hour=7)
    assert core.life.dates_due() == []
    core.at = NOW.replace(day=26, hour=9)
    text = core.life.dates_due()[0][0]
    assert "Ravi's birthday today, turning 22" in text and "copy" in text and core.life.dates_due() == []
    core.at = NOW.replace(day=27)
    assert core.life.dates()[-1]["left"] == 364


def test_one_time_dates_end_and_leap_days_work(core):
    core.life.save_date("Maths exam", 12, 24, 2026, "date")
    core.life.save_date("Leap", 2, 29)
    assert [r["name"] for r in core.life.dates()] == ["Maths exam", "Leap"] and core.life.dates()[1]["on"] == dt.date(2027, 2, 28)
    core.at = NOW.replace(day=25)
    assert [r["name"] for r in core.life.dates()] == ["Leap"]
    assert "didn't save" in core.say("Tom's birthday is 31 February")


def test_counting_smoke_water_and_money(core):
    assert core.say("smoked 2 cigarettes") == "Logged. 2 today." and core.say("I had a cigarette").startswith("Logged. 3 today")
    assert core.say("my smoking limit is 3") == "Got it, 3 cigarettes a day."
    assert "over your limit" in core.say("cigarette +1")
    assert core.say("drank 2 glasses of water") == "Nice, 0.5 of 2.5 litres today." and "Goal reached" in core.say("had 2 litres of water")
    assert core.say("spent 200 on lunch").startswith("Noted, ₹200 for lunch.") and "₹1,450 today" in core.say("I paid rs 1,250 for gym shoes")
    assert core.say("how much did i spend today") == "₹1,450 today:\n- gym shoes: ₹1,250\n- lunch: ₹200"
    assert core.say("how many cigarettes did i smoke this week") == "4 cigarettes this week." and core.say("how much water today") == "2.5 litres of water today."
    assert "gym shoes" in core.say("undo last expense") and core.life.total("money") == 200
    assert core.life.log("money", 5) and core.life.summary("money", "yesterday") == "₹0 yesterday."


@pytest.mark.parametrize("text", ["I had two exams", "how much is the fish", "I spent the day with Ravi", "what is a quiz", "my friend's birthday party was fun", "I had 2", "is smoking bad?", "stop"])
def test_ordinary_talk_is_not_logged(core, text):
    assert asyncio.run(life.direct(core, text)) == "" and asyncio.run(core.life.answer(text)) == ""


def test_an_amount_nobody_said_is_not_logged(core):
    out = asyncio.run(core.engine.request("track", {"kind": "money", "amount": 500}, Context("core", said="I bought lunch for 200")))
    assert out.status != "done" and core.life.total("money") == 0


def test_water_nudges_are_rare_and_only_for_those_who_track(core):
    assert core.life.nudge() == ""
    core.at = NOW.replace(hour=11)
    core.life.log("water", 250)
    core.at = NOW.replace(hour=13)
    assert core.life.nudge() == ""
    core.at = NOW.replace(hour=14, minute=5)
    assert "0.25 of 2.5" in core.life.nudge() and core.life.nudge() == ""
    core.at = NOW.replace(hour=22)
    assert core.life.nudge() == ""


def lift(core, days_ago, *row):
    core.db.run("INSERT INTO workouts(ts,exercise,weight_kg,sets,reps,note) VALUES(?,?,?,?,?,'')", time.time() - days_ago * 86400, *row)


def test_the_coach_adds_repetitions_then_weight(core):
    assert "don't know your weights" in core.say("what should I lift today?")
    lift(core, 3, "bench press", 40, 3, 10)
    lift(core, 3, "squat", 60, 3, 12)
    for d in (9, 6, 3):
        lift(core, d, "shoulder press", 20, 3, 8)
    lift(core, 3, "push up", 0, 3, 15)
    n = core.life.next_set
    assert n("bench press").startswith("40 kg, 3 x 11") and n("squat").startswith("65 kg, 3 x 8") and n("shoulder press").startswith("18 kg, 3 x 10") and n("push up").startswith("3 x 17")
    core.planner.add("Push workout", every=["wed"])
    out = core.say("what should I lift today?")
    assert out.startswith("Today is push") and "Bench press" in out and "Squat" not in out
    assert core.say("what's my next weight for squat").startswith("Squat: 65 kg") and "Next time: 42.5 kg, 3 x 8" in core.say("bench press, 40 kg, 3 sets, 12 reps")


CARDS = json.dumps([{"q": f"What is {i}+{i}?", "a": str(2 * i)} for i in range(1, 9)])


def test_a_quiz_from_question_to_score(core):
    core.replies = ["Sure!\n" + CARDS]
    out = core.say("quiz me on adding, 3 questions")
    assert "3 questions" in out and "Question 1:" in out
    answer = lambda: core.db.one("SELECT a FROM cards WHERE id=?", core.life.session["ids"][core.life.session["i"]])["a"]
    assert core.say(answer()).startswith("✅")
    core.replies = ["WRONG. Close, but not quite."]
    out = core.say("ninety nine")
    assert out.startswith("❌ Close, but not quite. The answer is:") and "Question 3" in out
    core.replies = ["RIGHT. Spot on!"]
    assert "2 of 3 right" in core.say("the right one in words") and core.life.session is None
    assert core.db.one("SELECT count(*) AS n FROM cards WHERE step=1")["n"] == 2 and core.life.decks()[0]["due"] == 5


def test_a_quiz_can_be_skipped_stopped_and_does_not_eat_orders(core):
    core.replies = [CARDS]
    core.say("exam mode on adding")
    assert "The answer is" in core.say("skip") and asyncio.run(core.life.answer("open youtube", "telegram")) == "" and asyncio.run(core.life.answer("what time is it?", "telegram")) == ""
    assert "0 of 1 right" in core.say("stop the quiz") and core.life.session is None


def test_a_quiz_on_the_phone_ignores_the_laptop_and_other_notes(core):
    core.life.add_cards("x", [{"q": "Q", "a": "A"}, {"q": "R", "a": "B"}])
    core.say("quiz me on x, 2 questions")
    assert asyncio.run(core.life.answer("some noise", "voice")) == ""
    assert core.say("spent 200 on lunch").startswith("Noted") and core.life.session["i"] == 0
    assert "over" in core.say("stop") and core.life.session is None


def test_a_quiz_goes_on_without_an_ai(core):
    core.replies = [NoProvider("limit", "limit")]
    assert "busy" in core.say("quiz me on history")
    core.life.add_cards("history", [{"q": "Who wrote it?", "a": "Jawaharlal Nehru"}])
    core.replies = [NoProvider("limit", "limit")]
    core.say("quiz me on history, 1 question")
    core.replies = [NoProvider("limit", "limit")]
    assert core.say("it was jawaharlal nehru").startswith("✅")


def test_a_guest_reaches_none_of_it(core):
    core.life.add_cards("x", [{"q": "Q", "a": "A"}])
    core.life.save_date("Ravi", 12, 26)
    before = core.db.one("SELECT count(*) AS n FROM counts")["n"]
    core.replies = ["I can't tell you."] * 3
    for text in ("spent 200 on lunch", "show my birthdays", "quiz me on x"):
        assert "Ravi" not in asyncio.run(core.handle(text, "voice", principal="guest"))
    assert core.db.one("SELECT count(*) AS n FROM counts")["n"] == before and core.life.session is None
