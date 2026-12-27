"""The hidden dashboard and its calendar."""
import asyncio
import datetime as dt
from pathlib import Path

import pytest

from test_core import make  # noqa: F401
from test_life import NOW, core  # noqa: F401


@pytest.fixture
def b(core, monkeypatch):  # noqa: F811
    core.sent = []
    monkeypatch.setattr(core, "emit", lambda kind, data=None: core.sent.append((kind, data)))
    return core


def panels(b):
    return [d for k, d in b.sent if k == "panel"]


@pytest.mark.parametrize("text,page", [("open event calender", "Board:calendar"), ("show my calendar", "Board:calendar"), ("open dashboard", "Board:today"), ("show me my dashboard", "Board:today"), ("show my notes", "Board:notes"),
                                       ("open planner", "Planner"), ("show my tracker", "Tracker"), ("hide the calendar", ""), ("close dashboard", "")])
def test_it_opens_only_when_asked_and_the_old_panels_stay(b, text, page):
    b.say(text, "voice")
    assert panels(b) == [page]


def test_from_the_phone_it_opens_on_the_laptop(b):
    assert "on the laptop" in b.say("open event calender") and panels(b) == ["Board:calendar"]


def test_nothing_is_shown_to_a_guest(b):
    b.principal = "guest"
    assert "closed" in b.reveal("Calendar") and not panels(b)


def test_ordinary_talk_does_not_open_it(b):
    for t in ("i have an event tomorrow", "my notes are a mess", "goals are hard"):
        assert b._wants_panel(t) is None


def test_habits_count_in_a_row(b):
    b.board.add("habit", "Read 10 pages")
    item = b.board.rows("habit")[0]["id"]
    for back in (0, 1, 2, 4):
        b.db.run("INSERT INTO board_marks(item,day) VALUES(?,?)", item, (b.board.now().date() - dt.timedelta(days=back)).isoformat())
    h = b.board.page()["habits"][0]
    assert h["streak"] == 3 and h["today"] and h["week"] == [False, False, True, False, True, True, True]


def test_notes_goals_and_counters(b):
    assert "Noted" in b.say("note: call my best friend") and "Call my best friend" in b.say("read my notes")
    assert b.board.done("note", "best friend") and b.board.page()["notes"][0]["done"] and b.say("read my notes") == "No open notes."
    b.board.add("note", "Second")
    assert "Removed" in b.board.drop("note", "second") and len(b.board.page()["notes"]) == 1
    b.board.add("goal", "Internship")
    assert b.board.progress("internship", 100) == "Internship: 100%." and b.board.page()["goals"][0]["done"]
    b.say("count days without sugar")
    assert b.board.page()["without"][0]["days"] == 0
    b.db.run("UPDATE board SET created=? WHERE kind='without'", NOW.timestamp() - 4 * 86400)
    assert b.board.page()["without"][0]["days"] == 4 and "day 0" in b.board.restart("no sugar")
    with pytest.raises(LookupError):
        b.board.drop("note", "nothing like this")


def test_numbers_come_only_from_what_was_logged(b):
    p = b.board.page()
    assert p["form"] is None and p["plan"] is None and p["mood"] == 0
    b.say("mood 4")
    b.say("walked 3000 steps")
    p = b.board.page()
    assert p["form"] == 80 and p["of"] == ["mood"] and p["steps"]["today"] == 3000


def test_a_lighter_day_keeps_what_has_a_time(b):
    for t, s in (("Lecture", "10:00"), ("Buy milk", ""), ("Clean room", ""), ("Sort photos", "")):
        b.planner.add(t, start=s)
    assert "Moved to tomorrow" in b.say("make my day lighter")
    left = [r["title"] for r in b.planner.items(b.planner.date())]
    assert "Lecture" in left and len(left) == 2


def test_the_month_has_plans_and_birthdays(b):
    b.life.save_date("Ravi", 12, 26, 2004)
    asyncio.run(b.board.event("Movie", "2026-12-27", "18:00", 120))
    m = asyncio.run(b.board.month("2026-12"))
    day = {d["day"]: d["events"] for d in m["days"]}
    assert len(m["days"]) == 42 and m["name"] == "December 2026" and day["2026-12-26"][0]["title"] == "Ravi's birthday" and day["2026-12-27"][0]["start"] == "18:00"


def test_google_events_join_in_and_twins_show_once(b, monkeypatch):
    calls, made = [], []
    monkeypatch.setattr(b.google, "status", lambda what: "connected")

    async def api(which, method, url, **k):
        calls.append(method)
        return {"items": [{"summary": "Movie", "start": {"dateTime": "2026-12-27T18:00:00+05:30"}, "end": {"dateTime": "2026-12-27T20:00:00+05:30"}}, {"summary": "Trip", "start": {"date": "2026-12-29"}, "end": {"date": "2026-12-31"}}]}
    monkeypatch.setattr(b.google, "api", api)

    async def create(a, ctx):
        made.append(a)
        return "ok"
    monkeypatch.setattr(b.engine.tools["calendar_create"], "fn", create)
    assert "in Google Calendar too" in asyncio.run(b.board.event("Movie", "2026-12-27", "18:00", 120)) and made[0]["start"] == "2026-12-27T18:00:00+05:30"
    m = asyncio.run(b.board.month("2026-12"))
    day = {d["day"]: [e["title"] for e in d["events"]] for d in m["days"]}
    assert day["2026-12-27"] == ["Movie"] and "Trip" in day["2026-12-29"] and "Trip" in day["2026-12-30"] and "Trip" not in day["2026-12-31"]

    async def broken(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(b.google, "api", broken)
    b.board._google.clear()
    assert "isn't answering" in asyncio.run(b.board.month("2026-12"))["problem"]


def test_shadows_own_screen_is_untouched():
    ui = Path(__file__).parent.parent / "shadow" / "ui"
    hud = (ui / "hud.js").read_text(encoding="utf8")
    assert "Planner: () =>" in hud and "Tracker: () =>" in hud and 'style="' not in (ui / "board.js").read_text(encoding="utf8")
