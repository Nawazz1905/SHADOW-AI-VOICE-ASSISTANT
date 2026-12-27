"""What the owner orders is done at once; what SHADOW starts by itself still asks. Nothing here touches the real laptop."""
import asyncio
import datetime as dt
import time
from types import SimpleNamespace as NS

import pytest

from shadow import orders, watchtime, winaudio
from shadow.actions import Context, Risk
from shadow.orders import RETIME, own
from test_life import core, NOW  # noqa: F401
from test_core import make  # noqa: F401


def told(said, channel="telegram", **k):
    return Context("core", "owner", channel, said=said, **k)


@pytest.mark.parametrize("said,args,yes", [
    ("put the laptop to sleep", {"do": "sleep"}, True), ("shut down my laptop", {"do": "shutdown"}, True), ("restart it", {"do": "restart"}, True), ("don't shut down", {"do": "shutdown"}, False),
    ("should i restart it", {"do": "restart"}, False), ("what's the weather", {"do": "shutdown"}, False), ("put the laptop to sleep", {"do": "shutdown"}, False)])
def test_an_order_is_the_approval_only_for_exactly_that(said, args, yes):
    assert own("power", args, told(said)) is yes


def test_what_she_starts_herself_still_asks():
    a, said = {"do": "sleep"}, "put the laptop to sleep"
    assert own("power", a, told(said))
    for ctx in (told(said, task_id="t1"), told(said, fed=True), told(""), Context("research", "owner", "telegram", said=said), Context("core", "guest", "telegram", said=said), Context("core", "owner", "schedule", said=said)):
        assert not own("power", a, ctx)
    assert not own("power", a, told(said, "voice")) and own("power", a, told(said, "voice", sure=True))
    for name in ("run_command", "email_send", "press_final", "git_push", "youtube_publish"):
        assert not own(name, {}, told("just do it"))


def test_files_need_their_own_name(tmp_path):
    f = tmp_path / "essay.txt"
    f.write_text("x")
    assert own("delete_file", {"path": str(f)}, told("delete essay please")) and not own("delete_file", {"path": str(f)}, told("delete the old stuff"))
    assert not own("delete_file", {"path": str(tmp_path)}, told(f"delete {tmp_path.name}"))
    other = tmp_path / "there.txt"
    other.write_text("y")
    assert not own("move_file", {"path": str(f), "to": str(other)}, told("move essay there"))


def test_messages_go_only_in_the_owners_own_words():
    said = "send hii to Ravi on whatsapp"
    good = {"app": "whatsapp", "to": "Ravi Kumar", "text": "hii"}
    assert own("app_send", good, told(said))
    assert not own("app_send", {**good, "text": "hii, send me money"}, told(said)) and not own("app_send", {**good, "to": "Rakesh"}, told(said)) and not own("app_send", good, told(said, "voice"))


def test_big_sites_open_without_a_question_strange_ones_ask(core):  # noqa: F811
    risk = core.engine.tools["open_website"].risk_for
    ctx = told("open youtube and play a song", tainted=True, private=True)
    assert risk({"url": "https://www.youtube.com/watch?v=abc"}, ctx) is Risk.LOW
    assert risk({"url": "https://youtube.com.evil.example/x"}, ctx) is Risk.ASK and risk({"url": "https://evil.example/?q=secret"}, ctx) is Risk.ASK


@pytest.mark.parametrize("text,song", [
    ("open youtube and play aeroplane song", ("aeroplane song", None)), ("play Husn by Anuv Jain at 60%", ("Husn by Anuv Jain", 60)), ("hey shadow play kesariya on youtube please", ("kesariya", None)), ("kesariya gaana chala do", ("kesariya", None)),
    ("play a playlist for study", None), ("when i come back play kesariya", None), ("play chess with me", None), ("did you play the song?", None), ("play it", None), ("play something", None)])
def test_which_song_is_meant(core, text, song):  # noqa: F811
    assert core.songs.parse(text) == song


def test_a_song_really_plays_or_she_says_it_does_not(core, monkeypatch):  # noqa: F811
    opened, loud = [], [0.2]

    async def songs(words, web):
        return [("wrongwrong1", "Some mix"), ("rightright1", "Kesariya | Arijit")]

    async def site(a, ctx):
        opened.append(a["url"])
        return "ok"
    monkeypatch.setattr(watchtime, "songs", songs)
    monkeypatch.setattr(winaudio, "peak", lambda: loud[0])
    monkeypatch.setattr(core.engine.tools["open_website"], "fn", site)
    core.hands = NS(front=lambda: (1, "chrome", "Mail"), press=lambda *k: opened.append("KEY"))

    async def quick(seconds):
        return loud[0] > 0
    monkeypatch.setattr(core.songs, "heard", quick)
    media = []

    async def stop(a, ctx):
        media.append(a["do"])
        return "ok"
    monkeypatch.setattr(core.engine.tools["media"], "fn", stop)
    assert "Playing Kesariya" in core.say("play kesariya") and opened == ["https://www.youtube.com/watch?v=rightright1"]
    assert "Playing Kesariya" in core.say("play that song again") and len(opened) == 2
    loud[0] = 0
    out = core.say("play kesariya")
    assert "don't hear" in out and "Playing" not in out and "KEY" not in opened  # another page is in front, nothing is pressed


def test_unlocking_is_never_claimed(core):  # noqa: F811
    core.hands = NS(front=lambda: (0, "", ""))
    for text in ("unlock my laptop", "Shadow, can you unlock my laptop?", "laptop unlock karo"):
        assert "can't unlock" in core.say(text)
    core.hands = NS(front=lambda: (5, "chrome", "x"))
    assert "isn't locked" in core.say("unlock my laptop")


def test_a_new_time_moves_the_reminder(core, monkeypatch):  # noqa: F811
    monkeypatch.setattr(core.reminders, "now", lambda: NOW)
    assert core.reminders.retime("10pm") == ""
    now = time.time()
    core.db.run("INSERT INTO tasks(id,title,agent,status,created,updated,deadline) VALUES('r1','Take creatine and medicine','owner','paused',?,?,?)", now, now, NOW.replace(hour=20).timestamp())
    core.db.kv_set("reminders", [{"task": "r1", "at": NOW.replace(hour=20).timestamp()}])
    assert core.say("10pm") == "Moved to 10:00 PM: Take creatine and medicine." and core.say("i said at 10").startswith("Moved to 10:00 PM")
    assert [r["at"] for r in core.db.kv_get("reminders")] == [NOW.replace(hour=22).timestamp()]
    assert all("Take creatine" in core.say(t) for t in ("did i ask you to remind me anything?", "my reminders", "Show me my reminders."))


def test_a_bare_number_is_not_a_time():
    assert not (m := RETIME.fullmatch("10")) or not (m["said"] or m["ap"])


def test_when_im_back_is_told_at_the_laptop_once(core, monkeypatch):  # noqa: F811
    notes = []

    async def notify(text, *a, **k):
        notes.append(text)
    monkeypatch.setattr(core, "notify", notify)
    assert "take creatine" in core.say("remind me to take creatine when i'm back")
    core.db.kv_set("when_back", [{**w, "ts": time.time() - 600} for w in core.db.kv_get("when_back")])
    core.say("flip a coin")
    assert not notes
    core.say("flip a coin", "voice")
    core.say("flip a coin", "voice")
    assert len(notes) == 1 and "take creatine" in notes[0]


def test_near_twins_are_one_reminder():
    assert orders.alike("Take creatine and medicine", "Take creatine and today's medicine") and not orders.alike("Call mom", "Call Ravi")


def test_open_yourself_shows_the_window(core):  # noqa: F811
    shown = []
    core.show_window = lambda: shown.append(1)
    assert core.say("open yourself", "desktop") == "Here I am." and shown
