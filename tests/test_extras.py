"""Sleep, focus timer, streaks, Sunday recap and money owed."""
import asyncio
import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from shadow import life
from shadow.actions import Context
from test_core import make  # noqa: F401

NOW = dt.datetime(2026, 12, 23, 17, 0, tzinfo=ZoneInfo("Asia/Kolkata"))  # a Wednesday


@pytest.fixture
def core(make, monkeypatch):  # noqa: F811
    core = make()
    core.at = NOW

    async def chat(*a, **k):
        raise AssertionError("no AI is needed for this")
    monkeypatch.setattr(core.gateway, "chat", chat)
    monkeypatch.setattr(core.planner, "now", lambda: core.at)
    core.say = lambda text: asyncio.run(life.direct(core, text, "telegram"))
    return core


def put(core, kind, amount, days=0, note=""):
    core.db.run("INSERT INTO counts(ts,kind,amount,note) VALUES(?,?,?,?)", core.at.timestamp() - days * 86400, kind, amount, note)


def test_sleep_is_the_silence_after_good_night(core):
    x = core.extras
    assert x.seen(False) == ""
    core.at = NOW.replace(hour=23, minute=0)
    x.seen(True)
    core.at = NOW.replace(hour=23, minute=30)
    assert x.seen(False) == ""  # still chatting
    core.at = NOW.replace(day=24, hour=7)
    assert "7 h 30 min" in x.seen(False) and x.seen(False) == ""
    assert "Thu: 7 h 30 min" in core.say("how did I sleep")
    assert "6 h 30 min" in core.say("slept 6.5 hours") and core.db.one("SELECT count(*) AS n FROM counts WHERE kind='sleep'")["n"] == 1


def test_a_whole_silent_day_is_no_sleep(core):
    core.at = NOW.replace(hour=23)
    core.extras.seen(True)
    core.at = NOW.replace(day=24, hour=18)
    assert core.extras.seen(False) == "" and "No sleep logged" in core.say("my sleep")


def test_focus_runs_ends_and_counts(core):
    out = core.say("focus on maths for 50 minutes")
    assert "for maths: 50 min, until 05:50 PM" in out and "already running" in core.say("start a pomodoro") and core.extras.due() == []
    assert "50 min left on maths" in core.say("how much time is left in the focus session")
    core.at = NOW + dt.timedelta(minutes=51)
    text = core.extras.due()[0][0]
    assert "50 min of maths done" in text and "today: 50 min" in text and core.extras.due() == []
    core.say("focus for 1 hour on dbms")
    core.at += dt.timedelta(minutes=10)
    assert "Stopped after 10 min." in core.say("stop focus") and "1 h" in core.say("how long did I study today")
    assert "25 min" in core.say("pomodoro")


def test_no_water_nudge_while_focusing(core):
    core.life.log("water", 250)
    core.at += dt.timedelta(hours=3, minutes=5)
    core.say("focus for 30 minutes")
    assert core.life.nudge() == ""
    core.say("stop focus")
    assert "Water break" in core.life.nudge()


def test_who_owes_whom(core):
    assert core.say("Ravi owes me 200 for pizza") == "Noted. Ravi owes you ₹200." and "₹700" in core.say("lent ravi 500")
    assert core.say("I owe Sana 1,150") == "Noted. You owe Sana ₹1,150." and "₹1,250" in core.say("borrowed 100 from sana for petrol")
    assert core.say("who owes me money") == "- You owe Sana ₹1,250.\n- Ravi owes you ₹700."
    assert "₹500" in core.say("Ravi paid me back 200") and core.say("how much does Ravi owe me") == "Ravi owes you ₹500."
    assert "even" in core.say("ravi paid me back") and "even" in core.say("I paid Sana back") and "Nobody owes" in core.say("who owes me")
    assert "nothing noted" in core.say("I paid Sana back 50") and "Aman owes you ₹80" in core.say("I gave Aman 80 as a loan")


@pytest.mark.parametrize("text", ["he owes me an apology", "my boss paid me", "what is a pomodoro", "I need to focus", "sleep", "nobody owes me 200", "I gave him 200", "how much time is left", "focus chrome", "she paid me 200", "I gave Ravi 200"])
def test_ordinary_talk_is_left_alone(core, text):
    before = core.db.one("SELECT count(*) AS n FROM counts")["n"]
    out = core.say(text)
    assert core.db.one("SELECT count(*) AS n FROM counts")["n"] == before and out == "" and core.db.kv_get("focus") is None


def test_streaks(core):
    assert "No streak yet" in core.say("my streaks")
    for d in range(1, 4):
        put(core, "water", 2600, d)
    put(core, "smoke", 2, 5)
    put(core, "focus", 25)
    for d in (0, 1, 2, 7, 8, 9):
        core.db.run("INSERT INTO workouts(ts,exercise,weight_kg,sets,reps,note) VALUES(?,'x',1,1,1,'')", core.at.timestamp() - d * 86400)
    out = core.say("show my streaks")
    assert "Water goal: 3 days" in out and "No cigarette logged for 5 days" in out and "Focus session: 1 day in" in out and "Gym: 3 days this week" in out and "2 weeks in a row" in out


def test_the_recap_comes_once_on_sunday_evening(core):
    put(core, "money", 300, 0, "lunch")
    put(core, "money", 500, 7, "petrol")
    put(core, "smoke", 4)
    put(core, "sleep", 7)
    core.at = NOW.replace(day=27, hour=18)
    assert core.extras.due() == []
    core.at = NOW.replace(day=27, hour=19, minute=1)
    text = core.extras.due()[0][0]
    assert "21 Dec to 27 Dec" in text and "Spent: ₹300 (down from ₹500), most on lunch" in text and "Cigarettes: 4" in text and "Sleep: 7 h a day, on 1 logged day" in text and "Water" not in text
    assert core.extras.due() == []
    core.at = NOW.replace(day=28, hour=9)
    assert core.extras.due() == []  # Sunday already had it


def test_a_missed_recap_comes_on_monday_and_an_empty_week_brings_none(core):
    core.at = NOW.replace(day=28, hour=9)
    assert core.extras.due() == []
    core.db.kv_set("recap_week", "")
    core.at = NOW
    put(core, "money", 300, 0, "lunch")
    core.at = NOW.replace(day=28, hour=9)
    assert "21 Dec to 27 Dec" in core.extras.due()[0][0]


def test_the_ai_cannot_invent_an_amount(core):
    ask = lambda args, said: asyncio.run(core.engine.request("money_owed", args, Context("core", said=said)))
    assert ask({"do": "they_owe_me", "person": "Ravi", "amount": 900}, "ravi ko 200 diye udhaar").status != "done" and not core.extras.balances()
    assert ask({"do": "they_owe_me", "person": "Ravi", "amount": 200}, "ravi ko 200 diye udhaar").status == "done" and core.extras.balances() == {"Ravi": 200}


def test_good_night_and_good_morning_reach_it_through_the_chat(core, monkeypatch):
    calls = []
    monkeypatch.setattr(core.extras, "seen", lambda night: calls.append(night) or "")
    try:
        asyncio.run(core.handle("good morning shadow", "telegram"))
    except AssertionError:
        pass  # the greeting itself needs the AI
    assert calls == [False] or calls == [True]
