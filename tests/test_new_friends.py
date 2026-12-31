"""Gym split and sets, the bunny, journal, leaving, missions, interviews, escape text, future self and dares; and the mistakes of 24 December."""
import asyncio
import datetime as dt
import json
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from shadow import gym, missions, spice
from shadow.actions import Context
from shadow.core import CLOSE, plain
from test_core import call, make  # noqa: F401
from test_life import NOW, core  # noqa: F401

THU = NOW.replace(day=24)
SPLIT = """You're right, bro
### 1\\. Current weekly workout split
| Day       | Workout         |
| --------- | --------------- |
| Monday    | Upper           |
| Thursday  | Pull            |
| Friday    | Arms + Forearms |
| Saturday  | Rest            |
### 2\\. Today's workout — Thursday Pull
| Exercise                       | Sets × Reps | Type |
| ------------------------------ | ----------- | ---- |
| Iso-Lateral Lat Pulldown       | 2 × 8–12    | Compound |
| Lat-Focused Row                | 2 × 8–12    | Compound |
| Chest-Supported Upper-Back Row | 2 × 8–12    | Compound |
| Machine Lat Pullover           | 1 × 10–15   | Isolation |
### 3\\. Complete workout plan
### Monday — Upper
| Exercise | Sets × Reps |
| Incline DB Press | 2 × 6–10 |
### Thursday — Pull
As listed in Section 2.
### Friday — Arms + Forearms
| Hammer Curl | 2 × 10–15 |
| Dead Hangs | 2 × 20–40 seconds |
### 4\\. Historical workout performance data
| Hammer Curl | 15 kg × 8 |
"""


@pytest.fixture
def pal(core, monkeypatch):  # noqa: F811
    core.at, core.told, core.jobs = THU, [], []

    async def tell(text):
        core.told.append(text)

    async def notify(text, *a, **k):
        core.told.append(text)
    core.telegram = NS(tell=tell, state="connected", send=tell)
    monkeypatch.setattr(core.auth, "devices", lambda: [{"id": "tg:1"}])
    monkeypatch.setattr(core, "notify", notify)
    monkeypatch.setattr(core, "spawn", lambda job: core.jobs.append(job) or job.close() or NS(done=lambda: False, cancel=lambda: None))
    monkeypatch.setattr(time, "time", lambda: core.at.timestamp())
    return core


def test_a_pasted_split_is_kept_word_for_word_and_sent(pal):
    assert "exactly as you sent it" in pal.say(SPLIT) and pal.gym.split["thursday"]["do"][0] == ["Iso-Lateral Lat Pulldown", "2 × 8–12"]
    assert len(pal.gym.split["thursday"]["do"]) == 4 and pal.gym.split["friday"]["do"][1] == ["Dead Hangs", "2 × 20–40 seconds"] and pal.gym.split["saturday"] == {"name": "Rest", "do": []}
    for said in ("And today's workout plan?", "Don't play anything just send workout plan", "what's my workout today"):
        told = pal.say(said)
        assert "Thursday: Pull" in told and "4. Machine Lat Pullover: 1 × 10–15" in told, said
    said = "I'm going to the gym today, figure it out to yourself, whatever the day is and send me today's workout plan to my telegram, okay? I'm going, bye."
    assert "on your Telegram now" in pal.say(said, "voice") and "Lat-Focused Row" in pal.told[-1]
    assert "on your Telegram" in pal.say("You didn't send me the workout plan yet.", "voice") and "Friday" in pal.say("workout plan for tomorrow") and not pal.asked


def test_an_unreachable_phone_is_admitted(pal, monkeypatch):
    pal.say(SPLIT)
    monkeypatch.setattr(pal.auth, "devices", lambda: [])
    assert "couldn't reach" in pal.say("send today's workout plan to my telegram", "voice")


def test_sets_are_logged_as_typed_and_the_buddy_says_what_is_next(pal):
    pal.say(SPLIT)
    told = pal.say("Iso lat pulldown - \n25 kgs - 12 reps \n25 kgs - 12 reps")
    assert "25 kg × 12, 25 kg × 12" in told and "Next: Lat-Focused Row, 2 × 8–12" in told and "ping you" in told
    told = pal.say("Chest supported row - \nSet 1: 25 kgs - 9 reps \nSet 2: 25 kgs - 8 reps \nSet 3: 25 kgs - 7 reps")
    assert "25 kg × 9, 25 kg × 8, 25 kg × 7" in told and "Machine Lat Pullover" in told
    rows = pal.db.all("SELECT exercise,sets,reps FROM workouts ORDER BY id")
    assert [r["reps"] for r in rows] == [12, 12, 9, 8, 7] and all(r["sets"] == 1 for r in rows) and "-" not in rows[0]["exercise"]
    assert "skipped" in pal.say("Lat pullover but I'm skipping it") and "Lat-Focused Row" in pal.gym.next_line()
    assert "1 more set of Lat-Focused Row" in pal.say("Lat focused row - \n35 kgs - 8reps")
    done = pal.say("Done wid workout")
    assert "35 kg × 8" in done and "Not logged: Machine Lat Pullover" in done and not pal.asked


def test_the_ai_cannot_log_a_set_twice_or_invent_repetitions(pal):
    log = lambda said, **a: asyncio.run(pal.engine.request("log_workout", a, Context("core", "owner", "telegram", said=said)))
    pal.memory.add_message("telegram", "owner", "user", "25 kgs - 10 reps")
    for t in ("ok", "next", "going"):
        pal.memory.add_message("telegram", "owner", "user", t)
    assert log("12.5 kgs 3 sets hammer curls", exercise="Hammer Curls", weight_kg=12.5, sets=3, reps=10).status == "failed"
    assert log("chest row 25 kg 1 set 9 reps", exercise="Chest-Supported Row", weight_kg=25, sets=1, reps=9).status == "done"
    pal.at += dt.timedelta(minutes=3)
    assert log("another chest row 25 kg 1 set 9 reps", exercise="Chest supported Row", weight_kg=25, sets=1, reps=9).status == "done"
    assert log("pulldown 25 kg 1 set 9 reps", exercise="Chest supported Row", weight_kg=25, sets=1, reps=9).status == "failed"


def test_the_weekly_gym_report(pal):
    for days, kg, reps in ((8, 25, 8), (0, 25, 12)):
        pal.db.run("INSERT INTO workouts(ts,exercise,weight_kg,sets,reps,note) VALUES(?,?,?,1,?,'')", (THU - dt.timedelta(days=days)).timestamp(), "lat focused row", kg, reps)
    pal.say(SPLIT)
    told = pal.say("gym report")
    assert "25 kg × 8 → 25 kg × 12" in told and "Skipped exercises" in told and "Monday" not in told and "27.5 kg" in told


def test_songs_plans_and_actions_nobody_asked_for(core):  # noqa: F811
    why = lambda said, tool, **a: asyncio.run(core.engine.request(tool, a, Context("core", "owner", "telegram", said=said)))
    core.songs.play = lambda *a: pytest.fail("no song was asked for")
    gone = "I'm going to the gym today, send me today's workout plan to my telegram, okay? I'm going, bye."
    assert why(gone, "play_song", song="Aeroplane", volume=100).status == "denied" and why("Don't play anything just send workout plan", "play_song", song="x").status == "denied"
    said = "When I'll come back I'll ask for song then play now don't do anything just monitor everything"
    assert why(said, "plan_add", items=[{"title": "Upper body workout", "start": "6:30"}]).status == "denied" and not core.db.all("SELECT 1 FROM plan")
    assert why("lecture at 10 tomorrow", "plan_add", items=[{"title": "Lecture", "start": "10:00"}]).status == "done"
    assert "text_me" in why("send it", "delegate", agent="email", goal="Send the plan to the owner's Telegram").text


def test_sent_to_your_telegram_is_only_said_when_it_is_true(make):  # noqa: F811
    core = make("On it! I'll pull it up and get it over to your Telegram right away.", "Sent it to your Telegram.")
    assert "nothing was sent" in asyncio.run(core.handle("Yeah, the summary, quick. Bye.", "desktop"))


def test_opening_from_the_chats(core, monkeypatch):  # noqa: F811
    did = []
    monkeypatch.setattr(core.engine.tools["open_website"], "fn", lambda a, ctx: did.append(a["url"]) or "ok")

    async def missing(a, ctx):
        raise LookupError("no installed application matches")
    monkeypatch.setattr(core.engine.tools["open_app"], "fn", missing)
    assert "opened it in the browser" in core.say("open whatsapp", "voice") and "browser" in core.say("open whatsapp, I mean like from chrome.", "voice") and did == ["https://web.whatsapp.com"] * 2
    assert core._together("Open WhatsApp and also open Claudet.") == ["Open WhatsApp", "open Claudet"]
    assert CLOSE.fullmatch("close the class chrome") and not CLOSE.fullmatch("close everything except chrome")


def test_bunny_name_and_outfits(pal):
    assert "Mochi" in pal.say("name the bunny Mochi") and pal.say("Mochi!").startswith("Mochi heard you")
    assert "opens with a 3-day streak" in pal.bunny.wear("flowers")
    pal.board.add("habit", "Read")
    item = pal.board.rows("habit")[0]["id"]
    for d in ("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-05"):
        pal.db.run("INSERT INTO board_marks VALUES(?,?)", item, d)
    assert pal.bunny.best() == 3 and "on" in pal.say("put the bunny in the flower crown") and asyncio.run(pal.board.month("2026-12"))["bunny"]["wear"] == "flowers"


def test_the_evening_line(pal):
    pal.at = THU.replace(hour=22, minute=40)
    assert pal.evening.ask() and not pal.evening.ask()
    pal.replies = ["Rude of them, right when it got good."]
    assert "Rude" in pal.say("Gym was good but they closed early") and "good" in pal.say("4").lower()
    assert "Gym was good but they closed early (good)" in pal.say("my journal")
    pal.db.kv_set("journal", {"day": "x", "at": pal.at.timestamp()})
    pal.replies = ["ok"] * 3
    pal.say("open youtube please")
    assert len(pal.evening.rows()) == 1 and "Saved" in pal.say("journal: proud of today") and pal.board.page()["journal"][0]["title"] == "proud of today"


def test_leaving_and_coming_back(pal, monkeypatch):
    did = []

    async def begin(minutes):
        did.append("on")
        return ""

    async def end():
        did.append("off")
        return True
    pal.awake.begin, pal.awake.end = begin, end
    assert "Telegram orders" in pal.say("I'm leaving, bye", "voice") and did == ["on"]
    pal.replies = ["hi"] * 3
    pal.say("status", "telegram")
    pal.at += dt.timedelta(minutes=30)
    assert did == ["on"]
    pal.say("status", "voice")
    assert did == ["on", "off"]
    assert not any(__import__("shadow.evening", fromlist=["x"]).LEAVING.fullmatch(t) for t in ("I'm leaving the job", "I'm leaving whatsapp", "I'm off sugar"))


def test_a_mission_from_goal_to_report(pal, monkeypatch, tmp_path):
    asked = []

    async def ask(app, text):
        asked.append(app)
        if app == "gemini":
            raise RuntimeError("Gemini isn't signed in")
        return "Internships open in January. " * 8

    async def gather(searches, seen, most=4):
        return [seen.setdefault("https://x.example/a", {"title": "Internships 2027", "url": "https://x.example/a", "text": "Applications open in January and cost 500 rupees. " * 4})]

    async def create(settings, name, kind, content, cover=None):
        (tmp_path / f"m.{kind}").write_text(content, "utf8")
        return tmp_path / f"m.{kind}"
    pal.courier.ask = ask
    monkeypatch.setattr(missions.report, "gather", gather)
    real = asyncio.sleep
    monkeypatch.setattr(missions.asyncio, "sleep", lambda s: real(0))
    monkeypatch.setattr(pal.missions, "_taken", lambda: False)
    monkeypatch.setattr(missions.report.documents, "create", create)

    async def yes(*a):
        return True
    pal.awake.begin = pal.awake.end = yes
    pal.say("mission mode")
    assert "11:30 PM" in pal.say("find the best summer internships and prepare my application")
    part = "Applications open in January [1]. The fee is 500 rupees [1], and a coach costs 98765 rupees [7]. " + "They want a resume and a short letter from every student [2]. " * 9
    pal.replies = [json.dumps({"title": "Summer internships", "sections": [{"heading": f"Part {n}", "question": f"What about {n}?", "search": ["x"]} for n in "ABC"]}),
                   *[r for _ in "ABC" for r in (part, part, json.dumps({"search": []}))],
                   json.dumps({"subtitle": "For students", "summary": "Apply in January [1].", "findings": ["The fee is 500 rupees [1]."], "recommendations": ["Apply early, places go fast."], "plan": [{"when": "This week", "what": "Write the letter"}], "limits": "Dates may move."})]
    asyncio.run(pal.missions.run())
    s = pal.missions.state
    assert s["status"] == "done" and [p["from"] for p in s["parts"]] == ["chatgpt"] * 3 and asked.count("gemini") == 1 and s["by"] == ["ChatGPT"] and len(s["paths"]) == 2
    text = (tmp_path / "m.docx").read_text("utf8")
    assert "with ChatGPT, web search" in text and "Apply in January" in pal.say("mission report") and "98765" not in text and "[7]" not in text
    assert "## 1. Part A" in text and "| This week | Write the letter |" in text and "[1] Internships 2027. x.example. https://x.example/a" in text
    pal.at = THU + dt.timedelta(days=1)
    pal.missions.tick()
    assert pal.missions.state["told"]


def test_a_mission_never_uses_a_locked_or_busy_laptop(pal, monkeypatch):
    monkeypatch.setattr("shadow.modes.idle", lambda: 5)
    assert pal.missions._taken()
    monkeypatch.setattr("shadow.modes.idle", lambda: 500)
    assert not pal.missions._taken()
    with pytest.raises(ValueError):
        asyncio.run(pal.courier.ask("whatsapp", "x"))


def test_boss_fight(pal):
    judge = lambda n, q: json.dumps({"score": n, "good": "clear", "fix": "give a number", "next": q})
    pal.replies = ["Tell me about yourself.", judge(7, "Why us?"), judge(3, "Explain a deadlock.")]
    assert "Round 1" in pal.say("interview me for a google internship", "voice")
    told = pal.say("Create value is what I do, and then I open new doors for the whole team every single day.", "voice")
    assert "7 of 10" in told and "Round 2, Junior. Why us?" in told
    assert pal.say("can you repeat that", "voice") == "Why us?" and "0 of 10" in pal.say("I don't know", "voice")
    assert "You ran away: 3.5 of 10" in pal.say("stop", "voice") and pal.interview.session("voice") is None


def test_escape_future_and_dares(pal, monkeypatch):
    assert pal.say("pineapple").startswith("🚨") and pal.say("Pineapple 10") == "👍" and pal.say("change my escape word to mango") and pal.say("mango!").startswith("🚨")
    assert "24 March 2027" in pal.say("message to future me in 3 months: did you get the internship?") and "1 sealed" in pal.say("my future messages") and "internship" not in pal.say("my future messages")
    asyncio.run(pal.spice.tick())
    assert not pal.told
    pal.at = THU.replace(year=2027, month=3)
    asyncio.run(pal.spice.tick())
    asyncio.run(pal.spice.tick())
    assert len(pal.told) == 1 and "did you get the internship?" in pal.told[0]
    assert "Secret dare" in pal.say("dare me") and "1 point" in pal.say("done") and "1 dare points" in pal.say("my dare score")
    pal.say("start daily dares")
    pal.at = pal.at.replace(day=25, hour=19)
    asyncio.run(pal.spice.tick())
    asyncio.run(pal.spice.tick())
    assert len(pal.told) == 2 and "Secret dare" in pal.told[1]


def test_ordinary_talk_starts_nothing(pal):
    for text in ("the mission impossible movie was good", "my interview is tomorrow at 10", "I like pineapple on pizza", "in the future I want a car", "I skipped gym yesterday", "rate my today's workout", "how was my workout"):
        got = [asyncio.run(f(pal, text, "telegram")) for f in (gym.direct, missions.direct, spice.direct, __import__("shadow.interview", fromlist=["x"]).direct, __import__("shadow.evening", fromlist=["x"]).direct)]
        assert not any(got), (text, got)
    assert plain("I said at 10") == "I said at 10"


def test_the_scene_keeps_to_the_page_rules():
    ui = Path(__file__).parent.parent / "shadow" / "ui"
    js, css = (ui / "scene.js").read_text("utf8"), (ui / "scene.css").read_text("utf8")
    assert 'style="' not in js and "document.hidden" in js and "scene.js" in (ui / "index.html").read_text("utf8") and "animation-play-state:paused" in css
