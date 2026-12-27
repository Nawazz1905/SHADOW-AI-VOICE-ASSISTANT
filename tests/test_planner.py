"""The planner: single and repeating things, ticks, clashes, reminders, and the plain questions about it. No AI here."""
import asyncio
import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from shadow import planner
from shadow.actions import Context
from test_core import make  # noqa: F401

NOW = dt.datetime(2026, 12, 23, 17, 0, tzinfo=ZoneInfo("Asia/Kolkata"))  # a Wednesday


@pytest.fixture
def core(make, monkeypatch):  # noqa: F811
    core = make()

    async def chat(*a, **k):
        raise AssertionError("no AI is needed for this")
    monkeypatch.setattr(core.gateway, "chat", chat)
    core.at = NOW
    monkeypatch.setattr(core.planner, "now", lambda: core.at)
    core.say = lambda text, channel="telegram": asyncio.run(core.handle(text, channel))
    core.use = lambda tool, args, **k: asyncio.run(core.engine.request(tool, args, Context("core", said="plan this for me", **k)))
    return core


def names(core, day="today"):
    return [r["title"] for r in core.planner.items(core.planner.date(day))]


def test_a_week_of_workouts_and_single_things(core):
    out = core.use("plan_add", {"items": [{"title": "Push workout", "every": ["wed"], "start": "18:00", "minutes": 90}, {"title": "Arms workout", "every": ["Friday"]},
                                          {"title": "Study maths", "day": "tomorrow", "start": "7 pm", "minutes": 60}, {"title": "Vitamins", "every": ["daily"], "start": "9:00"}]})
    assert out.status == "done" and "every Wed at 18:00" in out.text
    assert names(core) == ["Vitamins", "Push workout"] and names(core, "tomorrow") == ["Vitamins", "Study maths"] and names(core, "fri") == ["Vitamins", "Arms workout"]
    assert names(core, "2026-12-30") == ["Vitamins", "Push workout"] and names(core, "2026-12-22") == []
    assert "Already" in core.use("plan_add", {"items": [{"title": "push workout", "every": ["wed"], "start": "18:00"}]}).text


def test_ticking_moving_and_removing_one_day_leaves_the_others(core):
    p, today = core.planner, core.planner.date()
    p.add("Gym", every=["daily"], start="18:00", minutes=60)
    assert "1 of 1 done" in p.tick("gym", today) and p.items(today)[0]["done"] and not p.items(p.date("tomorrow"))[0]["done"]
    assert "at 19:00" in p.move("gym", p.date("tomorrow"), start="19:00")
    assert [r["start"] for r in p.items(p.date("tomorrow"))] == ["19:00"] and [r["start"] for r in p.items(p.date("fri"))] == ["18:00"]
    assert "only" in p.remove("gym", p.date("fri")) and names(core, "fri") == [] and names(core, "sat") == ["Gym"]
    p.remove("gym", p.date("sat"), True)
    assert names(core, "sun") == [] and names(core, "tomorrow") == ["Gym"]


def test_clashes_are_told_and_open_things_move_on(core):
    p = core.planner
    p.add("Class", start="18:00", minutes=60)
    assert "overlaps with Class" in p.add("Call", start="18:30", minutes=15) and "overlaps" not in p.add("Dinner", start="19:00", minutes=30)
    p.tick("Class", p.date())
    assert "Moved 2" in p.carry(p.date()) and names(core) == ["Class"] and names(core, "tomorrow") == ["Call", "Dinner"]


def test_each_reminder_comes_once_and_not_for_what_is_done(core):
    p = core.planner
    p.add("Gym", start="17:08")
    p.add("Silent", start="17:08", remind=-1)
    p.add("Done already", start="17:05")
    p.tick("Done already", p.date())
    assert [t for t, _ in p.due()] == ["Gym in 8 minutes, at 5:08 PM."] and p.due() == []
    p.add("Night walk", day="tomorrow", start="00:05")
    core.at = NOW.replace(hour=23, minute=58)
    assert [t for t, _ in p.due()] == ["Night walk in 7 minutes, at 12:05 AM."]
    p.add("Old", start="09:00")
    assert p.due() == []


def test_plain_questions_need_no_ai(core):
    core.planner.add("Push workout", every=["wed"], start="18:00", minutes=90)
    assert core.say("what's my plan today?") == "Today, 0 of 1 done:\n- 6:00 PM: Push workout (1 h 30 min)"
    assert core.say("What's on my schedule tomorrow?") == "Tomorrow: nothing planned."
    assert "Push workout" in core.say("show my planner") and "Push workout" in core.say("what is my plan this week") and "Push" in core.say("aaj ka plan kya hai")
    assert core.say("What workout is on Wednesday?") == "Wednesday: Push workout."
    for text in ("plan my day", "what is the plan of attack in this book?", "is there a plan B"):
        assert planner.direct(core, text) == "", text


def test_her_own_reminders_are_on_the_same_page(core):
    tid = core.tasks.create("Call mom", "owner", deadline=NOW.replace(hour=20).timestamp(), status="paused")
    assert core.planner.text(core.planner.date()).endswith("- 8:00 PM: Call mom")
    core.planner.tick("call mom", core.planner.date())
    assert core.tasks.get(tid)["status"] == "done"


def test_wrong_input_is_refused_and_doubt_is_asked(core):
    p = core.planner
    for bad in ({"start": "25:00"}, {"day": "someday"}, {"every": ["blah"]}):
        with pytest.raises(ValueError):
            p.add("X", **bad)
    p.add("Gym morning", start="07:00")
    p.add("Gym evening", start="19:00")
    with pytest.raises(LookupError, match="ask which one"):
        p.tick("gym", p.date())
    with pytest.raises(LookupError, match="planned are"):
        p.tick("swim", p.date())


def test_a_guest_sees_nothing_and_outside_text_stays_marked(core):
    assert core.use("plan_add", {"items": [{"title": "From a page"}]}, tainted=True).status == "done"
    assert "UNTRUSTED" in core.use("plan_show", {}).text
    assert core.use("plan_show", {}, principal="guest").status != "done"
