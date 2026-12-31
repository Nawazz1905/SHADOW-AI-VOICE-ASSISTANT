"""Mistakes from the chats of 27 and 28 December, and resumes and interviews for the openings she finds."""
import asyncio
import datetime as dt
import json
import time
from types import SimpleNamespace as NS

import pytest

from shadow import jobs, orders, tools_pc, watchtime
from shadow.core import REMIND_WHAT, SAYS_DONE, TO_PHONE
from shadow.voice import mend
from test_clock_and_handy import core  # noqa: F401
from test_core import make  # noqa: F401

RESUME = "Kabir Rao\nkabir@example.com\nEducation: BTech, CGPA 8.1\nProjects: Library manager in Python and SQLite with 12 screens, a weather page in HTML and CSS\nSkills: Python, SQLite, HTML, CSS, Git. Volunteer at the tech club."
JOB = {"title": "Django Trainee", "company": "Example Labs", "url": "https://himalayas.app/x", "text": "Python, Django and PostgreSQL. Git."}


def say(core, text, channel="voice"):  # noqa: F811
    return asyncio.run(core.handle(text, channel, "voice" if channel == "voice" else "chat"))


def brain(core, *answers):  # noqa: F811
    asked, left = [], list(answers)

    async def chat(messages, tools=None, **k):
        asked.append(messages)
        return {"content": left.pop(0) if left else "ok"}
    core.gateway.chat = chat
    return asked


def test_yesterday_is_written_down_for_yesterday(core):  # noqa: F811
    core.board.add("supplement", "Creatine")
    told = say(core, "Yeah, okay. Yesterday I did took creatine and also I drank around 4 litres of water. So, marking yesterdays.")
    assert "yesterday: creatine and 4 litres" in told and core.life.total("water", "yesterday") == 4000 and core.life.total("water") == 0
    assert [r["day"] for r in core.db.all("SELECT day FROM board_marks")] == [(core.board.now() - dt.timedelta(days=1)).date().isoformat()]
    say(core, "yesterday I drank 4 litres of water")
    assert core.life.total("water", "yesterday") == 4000
    for no in ("did I drink 4 litres of water yesterday?", "yesterday I didn't take my creatine", "yesterday I had 4 litres of petrol"):
        assert core.board.yesterday(no) == ""


@pytest.mark.parametrize("text", ["You're practically an aquarium by now. Marked them off.", "Leave it to me, I'll figure something out.", "Logged your water."])
def test_these_words_need_a_deed(text):
    assert SAYS_DONE.search(text)


@pytest.mark.parametrize("text,empty", [("Okay, good. And also, tomorrow remind me that I should, I don't know.", True), ("remind me tomorrow", True), ("tomorrow remind me to call Asha", False), ("remind me that I should study", False)])
def test_a_reminder_of_nothing(core, text, empty):  # noqa: F811
    assert bool(REMIND_WHAT.fullmatch(text)) == empty
    if empty:
        assert "Nothing to remind" in say(core, text)


def test_love_the_pc_is_lock_the_pc():
    assert mend("Love the PC.") == "Lock the PC." and mend("I love the PC") == "I love the PC" and mend("love the laptop bag") == "love the laptop bag"


def test_her_window_gets_time_to_open(monkeypatch):
    looks = []
    monkeypatch.setattr(tools_pc, "_windows", lambda: looks.append(1) or [(1, "SHADOW" if len(looks) > 3 else "127.0.0.1_/open")])
    assert asyncio.run(orders.window_up()) and len(looks) == 4
    monkeypatch.setattr(tools_pc, "_windows", lambda: [])
    assert not asyncio.run(orders.window_up(.4))


def test_stay_awake_that_ran_out_in_sleep_ends_quietly(core, monkeypatch):  # noqa: F811
    off, clock = [], [time.time()]
    monkeypatch.setattr("shadow.modes.laptop.screen_off", lambda: off.append(1))
    monkeypatch.setattr("shadow.modes.hold", lambda on: None)

    async def run():
        core.db.kv_set("awake", time.time() + 60)
        real, first = time.time, [True]

        def now():
            if first[0]:
                first[0] = False
                return real()
            return real() + 40000
        monkeypatch.setattr("shadow.modes.time.time", now)
        await core.awake._loop()
    asyncio.run(run())
    assert core.sent == [] and off == [] and clock


def test_the_radar_also_looks_in_the_evening(core):  # noqa: F811
    core.online, ran = True, []

    async def run(asked=True):
        ran.append(1)
        return ""
    core.radar.run = run

    async def go(hour):
        await core.radar.tick(dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).replace(hour=hour, minute=30))
        if core.radar.job:
            await core.radar.job
    asyncio.run(go(23))
    assert not ran
    asyncio.run(go(20))
    assert ran == [1]


def test_a_playlist_really_reaches_the_phone(core, monkeypatch):  # noqa: F811
    got = []

    async def make_it(searches, count):
        return "https://www.youtube.com/watch_videos?video_ids=a", ["A", "B"]

    async def tell(text):
        got.append(text)
    monkeypatch.setattr(watchtime, "make", make_it)
    monkeypatch.setattr("shadow.gym.to_phone", lambda c, text: tell(text))
    core.telegram, core.auth.devices = NS(tell=tell), lambda: [1]
    from shadow.actions import Context
    said = "Use my mobile phone, okay? So, I'll not be hearing songs on laptop. So, send it. Bye!"
    assert asyncio.run(orders.send_list(core, said, "voice")) == ""  # none was made yet
    out = asyncio.run(core.engine.request("make_playlist", {"searches": ["feel good songs"]}, Context("core", "owner", "voice", said="something like aeroplane")))
    assert out.status == "done" and "video_ids=a" in got[0]
    assert "on your phone" in asyncio.run(orders.send_list(core, said, "voice")) and len(got) == 2
    moods = []
    real = core.engine.request

    async def request(tool, args, ctx, **k):
        moods.append(args)
        return await real(tool, args, ctx, **k)
    core.engine.request = request
    assert "on your phone" in asyncio.run(orders.make_list(core, "Can you send me a funny playlist or like just normal playlist which I can listen while I'm bathing?", "voice"))
    assert "feel good playlist is on your phone" in asyncio.run(orders.make_list(core, "Yeah, it should be like feel good songs, something like that", "voice")) and moods[-1] == {"searches": ["feel good songs"]}
    for no in ("send a chill playlist to Asha on whatsapp", "play my chill playlist", "did you like the songs?", "I like coffee"):
        assert asyncio.run(orders.make_list(core, no, "voice")) == "", no
    got[:] = got[:2]
    for no in ("send it to mom on whatsapp", "did you send the playlist?", "don't send me the playlist"):
        assert asyncio.run(orders.send_list(core, no, "voice")) == ""
    out = asyncio.run(core.engine.request("text_me", {"text": "Here's a feel-good playlist: Happy, Good Days."}, Context("core", "owner", "voice", said="x")))
    fake = asyncio.run(core.engine.request("text_me", {"text": "Here’s your playlist: https://t.me/yourplaylistlink"}, Context("core", "owner", "voice", said="y")))
    assert out.status != "done" and fake.status != "done" and len(got) == 2 and TO_PHONE.search("I'll push the playlist straight to your phone")


def test_a_resume_invents_nothing(core, monkeypatch, tmp_path):  # noqa: F811
    core.db.kv_set("jobs_last", [JOB])
    assert "need your resume" in say(core, "tailor my resume for job one")
    item = core.inbox._add("Kabir resume.txt", RESUME.encode())
    core.inbox._done(item, RESUME, "text")
    made = []

    async def create(settings, name, kind, content, cover=None):
        made.append((name, {"content": content}))
        (tmp_path / f"r.{kind}").write_bytes(b"x")
        return tmp_path / f"r.{kind}"
    monkeypatch.setattr("shadow.documents.create", create)
    honest = json.dumps({"resume": f"# Kabir Rao\n{RESUME}", "changes": ["Python first"], "missing": ["Django", "PostgreSQL"]})
    lie = json.dumps({"resume": f"# Kabir Rao\n{RESUME}\n- Built 40 sites with Django", "changes": [], "missing": []})
    asked = brain(core, lie, honest)
    told = say(core, "tailor my resume for job one")
    assert "doesn't show: Django; PostgreSQL" in told and "40, Django" in asked[1][-1]["content"] and "40 sites" not in made[0][1]["content"]
    made.clear()
    brain(core, lie, lie, lie)
    assert "making something up" in say(core, "tailor my resume for the first job") and not made
    assert "no job with that number" in say(core, "tailor my resume for job 4")


def test_an_interview_for_a_found_job(core):  # noqa: F811
    core.db.kv_set("jobs_last", [JOB])
    brain(core, "What is a view in Django?")
    assert "Django Trainee at Example Labs" in say(core, "interview me for job one") and jobs.PRACTISE.fullmatch("interview me for job one")
    assert "ran away" in say(core, "stop the interview") or "no fight" in core.memory.history("owner", 1)[-1]["content"]
