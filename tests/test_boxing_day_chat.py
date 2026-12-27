"""Bugs from the chats of 25 to 27 December 2026, with the sentences as they were heard."""
import asyncio
import datetime as dt
import time
from types import SimpleNamespace as NS

import pytest

from shadow import orders, watchtime
from shadow.core import DOUBT, HANDS, ROLLING, plain
from shadow.friend import human
from shadow.voice import mend
from test_clock_and_handy import Keys, core  # noqa: F401
from test_core import make  # noqa: F401


def record(core, answer="Opened."):  # noqa: F811
    done = []

    async def request(tool, args, ctx, **k):
        done.append((tool, args))
        return NS(status="done", text=answer, action_id="")
    core.engine.request = request
    return done


@pytest.mark.parametrize("text", ["Yeah, okay, thanks. Do a favor, close yourself and open Chrome for me.", "Yeah, okay. Do me a favor, close yourself and open Chrome."])
def test_a_favour_with_two_parts(core, text):  # noqa: F811
    done, hidden = record(core), []
    core.hide_window = lambda away: hidden.append(away) or True
    told = core.say(text)
    assert hidden == [True] and [t for t, _ in done] == ["open_app"] and "window is closed" in told, (done, told)


def test_close_to_yourself(core):  # noqa: F811
    core.hide_window = lambda away: True
    assert "window is closed" in core.say("Close to yourself.")


@pytest.mark.parametrize("text,meant", [
    ("Almost at gate meanwhile you play my workout playlist on full volume", ("my workout", 100)), ("open YouTube and play some songs in the background.", ("", None)), ("play some hindi songs", ("hindi", None)),
    ("play sad telugu songs at 40%", ("sad telugu", 40)), ("play music", ("", None)), ("play my playlist", ("my", None)), ("play kesariya", None), ("play the song Husn by Anuv Jain", None), ("make a playlist of hindi songs", None),
    ("did you play some songs?", None), ("when i come back play some songs", None), ("don't play songs", None), ("send me my playlist link", None)])
def test_many_songs_are_not_one_song(core, text, meant):  # noqa: F811
    assert core.songs.mix(text) == meant


def test_their_own_playlist_is_played(core, monkeypatch):  # noqa: F811
    ids = ",".join(f"abcdefghij{c}" for c in "abc")
    core.memory.add_message("telegram", "owner", "assistant", f"Here is your workout mix: https://www.youtube.com/watch_videos?video_ids={ids} enjoy")
    core.memory.remember("Workout music preference", "Only Hindi and Telugu songs")
    done, asked = record(core), []

    async def heard(seconds):
        return True

    async def made(searches, count=20):
        asked.append(searches)
        return "https://www.youtube.com/watch_videos?video_ids=zzzzzzzzzzz,yyyyyyyyyyy", ["a", "b"]
    core.songs.heard = heard
    monkeypatch.setattr(watchtime, "make", made)
    monkeypatch.setattr(orders.winaudio, "peak", lambda: 0)
    monkeypatch.setattr(orders.winaudio, "speakers", lambda *a: {"volume": 1})
    ctx = NS(principal="owner", channel="telegram", said="play")
    assert "your workout playlist, 3 songs, at 100%" in asyncio.run(core.songs.play_mix("my workout", 100, ctx)) and ids in done[-1][1]["url"] and not asked
    assert "a mix for you" in asyncio.run(core.songs.play_mix("", None, ctx)) and asked == [["hindi hit songs", "telugu hit songs"]]


def test_what_they_drank_and_took(core):  # noqa: F811
    for name in ("Creatine", "Multivitamins"):
        core.board.add("supplement", name)
    told = core.say("Okay cool, I just took my creatine and completed my medicine and I also drank around 3 litres of water. No, I guess I drank around 5 litres of water.")
    assert "creatine and multivitamins" in told and core.life.total("water") == 5000
    core.db.run("DELETE FROM counts")
    assert "2 of 2.5" in core.say("I already completed 2 litres") and "Already counted" in core.say("I already completed 2 litres") and core.life.total("water") == 2000
    assert not core.life.drank("I finished 5 litres of petrol") and not core.life.drank("should i have finished 3 litres of water?") and not core.life.drank("I completed 2 levels")


def test_study_every_day_until_a_date(core):  # noqa: F811
    core.planner.now = lambda: dt.datetime(2026, 12, 26, 11, 36, tzinfo=dt.timezone.utc)
    told = core.say("Okay, do like from today onwards till January 8th. Everyday, one and a half hour, automata I have to study.")
    assert told == "Planned: Study automata, 1 h 30 min each, on 14 days from 26 December to 8 January."
    assert [r["minutes"] for r in core.planner.items(dt.date(2027, 1, 8))] == [90] and not core.planner.items(dt.date(2027, 1, 9))
    assert "already" in core.planner.course("study automata every day till 8 January for 90 minutes")
    assert "Revise dbms, 45 min each" in core.planner.course("revise dbms daily for 45 minutes from tomorrow till 30 december") and len(core.planner.items(dt.date(2026, 12, 26))) == 1
    for other in ("remind me every day till january 8 to study", "how long till january 8", "I study every day"):
        assert core.planner.course(other) == ""


def test_the_question_on_the_screen_is_explained(core):  # noqa: F811
    done = record(core, "Row one.")
    asks = "So here you gave the step by step solution, right? The method I learned is stack, input string and action. So can you explain me in that method?"
    assert core._teach(asks) == ""  # nobody spoke of the screen
    core.memory.add_message("voice", "owner", "user", "Can you see my screen?", True)
    assert core.say(asks) == "Row one." and done[-1][1]["teach"] is True
    assert "stack, input string" in core._teach("I just asked you to explain me that question")
    assert core._teach("open Chrome and explain this") == "" and core._teach("I'm going for a bath") == ""


def test_keys_for_tabs(core, monkeypatch):  # noqa: F811
    from shadow import tools_pc
    keys = core.hands = Keys()
    keys.window = (5, "chrome", "News - Google Chrome")
    monkeypatch.setattr(tools_pc, "browser_to_front", lambda c: True)
    assert "tab before" in core.say("open Chrome and click on control shift tab.") and keys.out == [(0x11, 0x10, 0x09)]
    assert core.say("next tab") == "Next tab." and "back" in core.say("reopen the closed tab") and keys.out[-1] == (0x11, 0x10, 0x54)
    keys.window = (5, "claude", "Claude")
    assert "pressed nothing" in core.say("next tab") and len(keys.out) == 3


def test_links_on_the_page():
    assert HANDS.fullmatch(mend("open that first bookmess your link?")) and "BookMyShow" in mend("I'm talking about the book my show link, the first one.")
    assert HANDS.fullmatch(mend("I'm talking about the book my show link, the first one.")) and not HANDS.fullmatch("I'm talking about books")


def test_missing_them_is_no_complaint_and_no_lecture():
    assert not DOUBT.search("I meant like when I'll be not there in the room") and DOUBT.search("it's not there")
    assert human("I’m just a program, so I don’t feel anything—no worries. Enjoy your bath!") == "Enjoy your bath!"
    assert ROLLING.search("YouTube’s up and the music’s rolling. Enjoy.") and not ROLLING.search("I love music")


def test_the_evening_list_is_not_full_of_old_things(core):  # noqa: F811
    old = core.tasks.create("Go for walk", "owner", "", priority=2, source="voice")
    core.db.run("UPDATE tasks SET created=? WHERE id=?", time.time() - 9 * 86400, old)
    core.tasks.create("Buy a pen", "owner", "", priority=2, source="voice")
    text = asyncio.run(core.report(dt.datetime.now(dt.timezone.utc)))
    assert "Buy a pen" in text and "Go for walk" not in text


def test_plain_keeps_ordinary_talk():
    assert plain("do me a favor and be nice") == "do me a favor and be nice"
