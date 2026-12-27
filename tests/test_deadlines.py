"""Assignments: Google Classroom with a stand-in answer, hourly nagging on the last day, praise afterwards."""
import asyncio
import datetime as dt
import time

import pytest

from shadow import deadlines
from shadow.actions import Context
from test_core import make  # noqa: F401
from test_life import NOW, core  # noqa: F401

THU = NOW.replace(day=24, hour=10)


@pytest.fixture
def d(core, monkeypatch):  # noqa: F811
    core.at, core.told, core.jobs, core.online = THU, [], [], True

    async def notify(text, *a, **k):
        core.told.append(text)
    monkeypatch.setattr(core, "notify", notify)
    monkeypatch.setattr(core, "spawn", lambda job: asyncio.run(job))
    monkeypatch.setattr(time, "time", lambda: core.at.timestamp())
    return core




@pytest.fixture
def room(d, monkeypatch):
    d.state, d.calls = {"w1": "CREATED", "w2": "TURNED_IN"}, []

    async def api(account, method, url, **kw):
        d.calls.append((account, method))
        if url.endswith("/courses"):
            return {"courses": [{"id": "c1", "name": "DBMS"}]}
        if url.endswith("studentSubmissions"):
            return {"studentSubmissions": [{"courseWorkId": k, "state": v} for k, v in d.state.items()]}
        if "pageToken" not in kw["params"]:
            return {"courseWork": [{"id": "w1", "title": "ER diagram", "dueDate": {"year": 2026, "month": 12, "day": 25}, "dueTime": {"hours": 6, "minutes": 30}}], "nextPageToken": "2"}
        return {"courseWork": [{"id": "w2", "title": "Old quiz", "dueDate": {"year": 2026, "month": 12, "day": 25}}, {"id": "w3", "title": "No date"}]}
    monkeypatch.setattr(d.google, "status", lambda what: "connected" if what == "classroom" else "")
    monkeypatch.setattr(d.google, "api", api)
    return d


def run(d):
    asyncio.run(d.deadlines.round(True))


def test_classroom_work_is_read_and_nagged_until_it_is_turned_in(room):
    told = room.say("what assignments are due?")
    assert "ER diagram (DBMS): due tomorrow at 12:00 PM" in told and "Old quiz" not in told and "No date" not in told  # UTC to India
    assert "Connected to your Classroom" in room.told[0] and {m for _, m in room.calls} == {"GET"}
    assert not room.deadlines.close()  # 26 hours: not the last day yet
    room.at += dt.timedelta(hours=4)
    run(room)
    assert "ER diagram" in room.told[-1] and "22 hours" in room.told[-1]
    assert "Nice try" in room.say("submitted")
    room.state["w1"] = "TURNED_IN"
    run(room)
    assert room.told[-1] in [t.format(t="ER diagram") for t in deadlines.LOVE] and len(room.told) == 3
    run(room)
    assert len(room.told) == 3 and "Nothing due" in room.say("my assignments")


def test_once_an_hour_and_not_while_they_sleep(d, monkeypatch):
    rounds = []
    monkeypatch.setattr(d, "spawn", lambda job: rounds.append(d.at) or job.close())

    def tick(**later):
        d.at += dt.timedelta(**later)
        asyncio.run(d.deadlines.tick())
        n = len(rounds)
        if n:
            d.db.kv_set("due_nagged", rounds[-1].timestamp())
        return n
    assert "Saved: OS report, due tomorrow at 9:00 AM" in d.say("assignment: OS report due tomorrow 9 am")
    assert tick() == 1 and tick(minutes=30) == 1 and tick(minutes=30) == 2
    d.at = THU.replace(day=25, hour=3)
    assert tick() == 2
    d.at = THU.replace(day=25, hour=6, minute=30)
    assert tick() == 3  # less than three hours left


def test_added_by_hand_submitted_late_and_quiet(d):
    assert "Friday" not in d.say("my physics lab is due 28 dec at 5pm") and d.deadlines.rows()[0]["title"] == "physics lab"
    assert "due Monday 28 December at 5:00 PM" in d.deadlines.add("physics lab", "28 dec 5 pm") and len(d.deadlines.rows()) == 1
    d.at = THU.replace(day=28, hour=19)
    run(d)
    assert "physics lab" in d.told[-1].lower() and "2 hours" in d.told[-1]
    assert "quiet about physics lab" in d.say("stop nagging about physics lab") and not d.deadlines.close()
    assert "physics lab" in d.say("i submitted the physics lab") and not d.deadlines.rows()
    with pytest.raises(ValueError):
        d.deadlines.add("x", "2020-01-01")


def test_a_sign_in_that_ran_out_is_told_once(room, monkeypatch):
    async def out(*a, **k):
        raise ConnectionError("Google sign-in needs to be renewed (invalid_grant)")
    monkeypatch.setattr(room.google, "api", out)
    run(room)
    run(room)
    assert room.told == [deadlines.AUTH]


def test_the_ai_can_save_one_from_a_notice_and_it_shows_on_the_calendar(d):
    out = asyncio.run(d.engine.request("deadline_add", {"title": "Mini project", "due": "2026-12-30T17:00"}, Context("core", "owner", "telegram", said="save this deadline", tainted=True)))
    assert out.status == "done" and d.deadlines.rows()[0]["tainted"]
    day = next(x for x in asyncio.run(d.board.month("2026-12"))["days"] if x["day"] == "2026-12-30")
    assert day["events"][0]["kind"] == "due" and day["events"][0]["start"] == "17:00"


def test_other_talk_is_left_alone(d):
    d.deadlines.add("OS report", "friday")
    for text in ("how do I solve this assignment", "I submitted my resume to google", "write my assignment on sorting", "the project is due to bad planning", "rent is due"):
        assert not asyncio.run(deadlines.direct(d, text, "telegram")), text
