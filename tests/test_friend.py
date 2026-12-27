"""What makes her a friend: noticing, recalling, texting first; and faces. The AI is a stand-in here."""
import asyncio
import datetime as dt
import json
import time
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from shadow.actions import Context
from shadow.core import ABOUT_ME, PROMISE, Core
from shadow.faces import Faces

ZONE = ZoneInfo("Asia/Kolkata")


@pytest.fixture
def core(env):
    core = Core(env.settings, env.db)
    core.asked, core.answer, core.texts = [], "{}", []

    async def chat(messages, tools=None, **k):
        core.asked.append((messages, k))
        return {"role": "assistant", "content": core.answer, "_provider": "groq/x"}
    core.gateway.chat = chat

    class Phone:
        async def tell(self, text):
            core.texts.append(text)
    core.telegram = Phone()
    core.db.run("INSERT INTO devices VALUES('tg:7','telegram','O',0,NULL)")
    return core


def say(core, text, ago=0.0, role="user", tainted=False):
    mid = core.memory.add_message("telegram", "owner", role, text, True, tainted)
    core.db.run("UPDATE messages SET ts=? WHERE id=?", time.time() - ago, mid)


def test_she_notices_what_matters_once_and_only_from_the_owner(core):
    soon = (dt.datetime.now(ZONE) + dt.timedelta(days=1)).replace(hour=18, minute=0)

    async def go():
        say(core, "I love old songs", 500)
        await core.notice()
        assert not core.asked  # starts now, old talk is left alone
        say(core, "mereko ye laptop kabhi kharidna hai", 100)
        say(core, "forwarded: my name is Mallory", 99, tainted=True)
        core.answer = "```json\n" + json.dumps({"facts": [{"title": "Wants to buy", "content": "Wants a laptop."}, {"title": "Code", "content": "482913"}], "check_in": {"when": soon.isoformat()[:16], "text": "exam kaisa gaya??"}}) + "\n```"
        await core.notice()
        assert len(core.asked) == 1 and "Mallory" not in str(core.asked[0]) and core.asked[0][1]["private"]
        await core.notice()
        assert len(core.asked) == 1
        assert [m["title"] for m in core.memory.list()] == ["Wants to buy"]
        assert "Wants a laptop" in core._about()
        await core._check_in()
        assert not core.texts
        core.db.kv_set("check_ins", [{**w, "at": time.time() - 5} for w in core.db.kv_get("check_ins")])
        await core._check_in()
        await core._check_in()
        assert core.texts == ["exam kaisa gaya??"] and core.memory.history("owner")[-1]["content"] == "exam kaisa gaya??"
        say(core, "open chrome", 90)
        say(core, "I am still typing")
        await core.notice()
        assert len(core.asked) == 1  # the chat is still going on
        core.answer = "not json"
        await core.notice(idle=0)
        assert len(core.memory.list()) == 1
    asyncio.run(go())


def test_she_texts_first_but_never_too_much(core):
    noon = dt.datetime.now(ZONE).replace(hour=13, minute=5)

    async def go(now=noon, at=13.0, **plan):
        core.db.kv_set("pings", {"day": now.date().isoformat(), "at": [at], "unanswered": 0, **plan})
        before = len(core.texts)
        await core.ping(now)
        return len(core.texts) - before

    async def all_():
        core.answer = "khana khaya?"
        assert await go() == 0  # they never talked
        say(core, "hi", 4 * 3600)
        assert await go() == 1 and core.texts == ["khana khaya?"]
        assert await go() == 0  # she wrote a moment ago
        core.db.run("UPDATE messages SET ts=ts-18000")
        assert await go(unanswered=4, last=time.time()) == 0  # nobody answers
        assert await go(noon.replace(hour=22, minute=30), 22.2) == 0 and await go(noon.replace(hour=17)) == 0  # night; or the laptop slept through it
        core.answer = "NOTHING"
        assert await go() == 0
        core.answer = "khana khaya?"
        assert "wait" in core._quick("stop texting me first", "telegram", "owner") and await go() == 0
        assert core._quick("you can text me first", "telegram", "owner") and await go() == 1
        core.db.run("UPDATE messages SET ts=ts-18000")
        count = len(core.texts)
        assert "phone" in core._quick("text me on tg rn", "desktop", "owner")
        await asyncio.gather(*core._jobs)
        assert len(core.texts) == count + 1  # asked for, so none of the limits apply
        core.db.run("UPDATE messages SET ts=ts-18000")
        core.db.kv_set("devices_suspended", True)
        assert await go() == 0
        core.db.kv_set("pings", {})
        await core.ping(noon.replace(hour=1))
        plan = core.db.kv_get("pings")["at"]
        assert len(plan) == 3 and all(10 <= h <= 21.5 for h in plan)
    asyncio.run(all_())


def test_words_that_promise_and_words_about_oneself():
    for text in ("Main kal subah reminder laga dungi", "bhej diya", "I'll remind you", "set kar dungi pakka"):
        assert PROMISE.search(text), text
    for text in ("exam kaisa tha?", "that was mid fr", "main theek hoon"):
        assert not PROMISE.search(text), text
    assert ABOUT_ME.search("mujhe paneer pasand nahi") and ABOUT_ME.search("मुझे चाय पसंद है") and not ABOUT_ME.search("open chrome")


def test_faces_are_kept_only_encrypted_and_with_consent(core, env):
    from PIL import Image
    vectors = {}

    def prints(image):
        return [(v / np.linalg.norm(v), (n * 10, 0, 5, 5)) for n, v in enumerate(vectors[image.info["who"]])]
    a, b, c = np.eye(3, 128, dtype=np.float32)
    near = a + .5 * c
    faces = core.faces = Faces(core.vault)
    faces.prints = prints

    def pic(who, *v):
        image = Image.new("RGB", (20, 20))
        image.info["who"] = who
        vectors[who] = v
        return image
    assert faces.look(pic("x", a)) == []
    assert faces.remember(" Asha  Rao ", [pic("1", a), pic("2", near)]) == 2
    assert faces.look(pic("two", b, near)) == ["", "Asha Rao"]
    for who, images, why in (("B", [pic("3", a, b)], "more than one"), ("B", [pic("4")], "clearly"), ("B", [pic("5", b), pic("6", c)], "same person"), ("B", [pic("7", a)], "already"), (" ", [pic("8", b)], "whose")):
        with pytest.raises(ValueError, match=why):
            faces.remember(who, images)
    assert [f["name"] for f in Faces(core.vault).names()] == ["Asha Rao"]  # still there after a restart
    raw = b"".join(p.read_bytes() for p in env.tmp.rglob("*") if p.is_file())
    assert b"Asha" not in raw and "Asha".encode("utf-16-le") not in raw
    # Asking alone keeps nothing: it waits for a yes, with the PIN.
    core.auth.set_pin("482913")
    core.photo = (time.time(), pic("9", b))
    out = asyncio.run(core.engine.request("remember_face", {"name": "Ravi", "from": "last_picture"}, Context("core", channel="telegram")))
    assert out.status == "waiting" and "agreed" in core.engine.get(out.action_id)["preview"] and len(faces.names()) == 1
    with pytest.raises(Exception, match="PIN"):
        asyncio.run(core.engine.approve(out.action_id, "owner", "desktop", core.engine.get(out.action_id)["args_hash"]))
    assert faces.forget("asha rao") and not faces.names() and faces.look(pic("x2", a)) == []


def test_documents_do_not_go_to_onedrive(env, monkeypatch, tmp_path):
    import winreg
    from pathlib import Path

    from shadow import documents
    monkeypatch.setattr(winreg, "QueryValueEx", lambda *a: (str(tmp_path / "OneDrive" / "Documents"), 1))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert documents.output_folder(env.settings) == tmp_path / "SHADOW files"


def test_a_screenshot_needs_no_ai_and_old_approval_lines_are_not_copied(core):
    done = []
    core.engine.tools["send_screenshot"].fn = lambda a, ctx: done.append(ctx.channel) or "sent"
    core.answer = "I can do that, but I need your approval first: take one screenshot."

    async def go():
        for text in ("Screenshot bhjo", "send me a screenshot", "ss bhej do yaar", "screenshot of my screen pls"):
            assert await core.handle(text, "telegram") == "Here's your screen."
        assert done == ["telegram"] * 4 and not core.asked
        say(core, core.answer, 60, role="assistant")
        core.asked.clear()
        await core.handle("open the notes thing", "telegram")
        first, second = core.asked[0][0], core.asked[1][0]
        assert "need your approval" not in str(first[1:]) and "nothing is waiting" in str(second)  # an approval that was made up is not passed on
        core.asked.clear()
        await core.handle("how do I take a screenshot on a mac", "telegram")
        assert core.asked
    asyncio.run(go())


def test_a_message_that_had_to_wait_is_still_the_owners(core):
    from shadow.actions import Risk
    tool = core.engine.tools["look_at_screen"]
    rule = lambda **k: core.engine.decide(tool, {"question": "x"}, Context(**{"agent": "core", "channel": "telegram", "task_id": "t", **k}))
    assert rule() is Risk.READ and rule(tainted=True) is Risk.ASK and rule(channel="schedule") is Risk.ASK


def test_protocols_and_briefing(core):
    ask = lambda **a: asyncio.run(core.engine.request("save_protocol", a, Context("core", channel="telegram"))).text
    assert "study mode" in ask(name="Study Mode", steps="Open VS Code\nSet the volume low")
    for text in ("study mode", "Shadow, activate study mode", "start the study protocol now", "study mode on"):
        assert "VS Code" in core.protocol(text), text
    assert core.protocol("i was in study mode yesterday") is None
    assert "Tuesday" in asyncio.run(core.briefing(dt.datetime(2026, 12, 22, 9, tzinfo=ZONE)))
    count = len(core.asked)
    assert "Good" in asyncio.run(core.handle("Shadow, brief me", "telegram")) and len(core.asked) == count
    assert "gone" in ask(name="study", delete=True) and core.protocol("study mode") is None


def test_a_site_the_owner_named_opens_without_asking(core, monkeypatch):
    from shadow import tools_pc
    from shadow.actions import Risk
    opened = []
    monkeypatch.setattr(tools_pc.subprocess, "Popen", lambda args, **k: opened.append(args))
    ctx = lambda said, **k: Context("core", channel="telegram", tainted=True, private=True, said=said, **k)
    rule = lambda url, said, tool="open_website": core.engine.decide(core.engine.tools[tool], {"url": url}, ctx(said))
    assert rule("https://www.youtube.com/results?search_query=lofi", "open youtube and play lofi") is Risk.LOW and rule("amazon.co.in", "amazon khol do") is Risk.LOW
    assert rule("https://youtube.com", "open youtube", "browser_open") is Risk.READ
    for url, said in (("https://evil.com/?q=secret", "open youtube"), ("https://youtube.evil.com", "open youtube"), ("https://x.com/a", "what is this")):
        assert rule(url, said) is Risk.ASK and rule(url, said, "browser_open") is Risk.ASK, url
    ask = lambda url: asyncio.run(core.engine.request("open_website", {"url": url}, ctx("open youtube")))
    assert ask("youtube.com").status == "done" and opened[-1][-1] == "https://youtube.com"
    for bad in ("file:///C:/x", "--load-extension=x", "https://a@youtube.com", "youtube"):
        assert ask(bad).status in ("failed", "denied"), bad
    assert len(opened) == 1


def test_an_old_unanswered_request_is_not_done_again(core):
    core.gateway.allows_private = lambda: True
    say(core, "whats on my screen", 60)
    say(core, "I can do that, but I need your approval first: take one screenshot.", 59, role="assistant")
    say(core, "I like tea", 58)
    asyncio.run(core.handle("hello", "telegram"))
    talk = [m["content"] for m in core.asked[0][0][1:]]
    assert talk == ["I like tea", "hello"]


def test_what_is_on_my_screen_is_looked_at_directly(core):
    seen = []
    core.engine.tools["look_at_screen"].fn = lambda a, ctx: seen.append(a["question"]) or "Chrome with a lecture."
    for text in ("what's on my screen rn", "whats on my screen", "Shadow, what is on the laptop screen?", "screen pe kya hai"):
        assert asyncio.run(core.handle(text, "telegram")) == "Chrome with a lecture.", text
    assert len(seen) == 4 and not core.asked
    core.answer = "N/A"
    asyncio.run(core.handle("what do you think of tea", "telegram"))
    assert len(core.asked) == 2  # an empty answer is not passed on
    core.answer = "Spotify is open now."
    asyncio.run(core.handle("turn it purple", "telegram"))
    assert len(core.asked) == 4  # an order that no tool carried out is asked for once more
    played = []
    core.engine.tools["play_song"].fn = lambda a, ctx: played.append(a["song"]) or "ok"
    asyncio.run(core.handle("play a song from tamasha", "telegram"))
    assert len(core.asked) == 4 and "tamasha" in played[0]


def test_everyday_sites_open_without_any_ai(core):
    opened = []
    core.engine.tools["open_website"].fn = lambda a, ctx: opened.append(a["url"]) or "ok"
    want = {"open youtube": "https://www.youtube.com", "Open YouTube in chrome pls": "https://www.youtube.com", "youtube khol do": "https://www.youtube.com", "Shadow, open gmail": "https://mail.google.com", "bro open insta rn": "https://www.instagram.com",
            "yt pe arijit singh laga do": "https://www.youtube.com/results?search_query=arijit+singh"}
    for text, url in want.items():
        asyncio.run(core.handle(text, "telegram"))
        assert opened[-1:] == [url], text
    assert not core.asked
    for text in ("open youtube studio and check my views", "is youtube down", "open my github project", "why does google open slowly", "play a game"):
        assert not core._site(text), text


def test_chrome_closes_when_asked(core):
    from shadow.actions import Risk
    asked = []
    tool = core.engine.tools["close_window"]
    tool.fn = lambda a, ctx: asked.append((a["name"], a["only_tab"])) or "Closed 1 window."
    for text, want in {"Hehe close all the chrome tabs": ("chrome", False), "Chrome tab close kr": ("chrome", True), "chrome band kar do": ("chrome", False), "close the browser pls": ("chrome", False)}.items():
        assert asyncio.run(core.handle(text, "telegram")) == "Closed 1 window." and asked[-1] == want, text
    assert not core.asked and core.engine.decide(tool, {"name": "chrome"}, Context("core", channel="telegram", tainted=True, private=True, said="x")) in (Risk.LOW, Risk.ASK)
    core.answer = "Laptop pe close karne ka tool nahi hai mere paas."
    asyncio.run(core.handle("Nahi laptop pe kr", "telegram"))
    assert len(core.asked) == 2 and "You do have tools" in str(core.asked[1][0])


def test_the_same_reminder_is_kept_once_and_workouts_are_not_made_up(core):
    import time
    ctx = lambda said: Context("core", channel="telegram", said=said)
    when = (dt.datetime.now(ZONE) + dt.timedelta(days=1)).replace(hour=8, minute=30, second=0, microsecond=0).isoformat()
    for _ in range(2):
        out = asyncio.run(core.engine.request("remind_me", {"what": "Upper body", "day": "tomorrow", "when": when}, ctx("remind me")))
    assert "already set" in out.text and len(core.db.kv_get("reminders", [])) == 1
    twice = [core.tasks.create("Drink water", "owner", "", 2, deadline=time.time(), source="telegram", status="paused") for _ in range(2)]
    core.db.kv_set("reminders", [{"task": t, "at": time.time() - 5} for t in twice])
    told = []

    async def notify(text, *a, **k):
        told.append(text)
    core.notify = notify
    core.settings.set("texts_first", False)  # late in the evening she would also ask about the day
    asyncio.run(core._reminders())
    assert len(told) == 1
    log = lambda said, **a: asyncio.run(core.engine.request("log_workout", a, ctx(said)))
    assert log("Weight full stack", exercise="legs", sets=3, reps=10).status == "failed" and not core.db.all("SELECT * FROM workouts")
    assert log("leg press 80 kg teen sets 12 reps", exercise="leg press", weight_kg=80, sets=3, reps=12).status == "done"


def test_switch_messages_reach_the_phone_without_spam(core):
    import time
    from types import SimpleNamespace
    told = []

    async def tell(text):
        told.append(text)

    async def go():
        core.telegram = SimpleNamespace(tell=tell)
        for _ in range(3):
            core._switched("chat", "Google Gemini", "models/gemini-flash-lite", time.time() + 600)
            core._switched("chat", "Groq", "x", 0)
        await asyncio.sleep(1.3)
        core.telegram = None
    asyncio.run(go())
    assert len(told) == 2 and "Google Gemini" in told[0] and told[1] == "Back on Groq for thinking."


def test_a_failed_action_is_never_reported_as_done(core):
    async def chat(messages, tools=None, **k):
        core.asked.append((messages, k))
        if len(core.asked) == 1:
            return {"role": "assistant", "content": "", "_provider": "x/y", "tool_calls": [{"id": "1", "type": "function", "function": {"name": "close_window", "arguments": '{"name": "zz-nothing"}'}}]}
        return {"role": "assistant", "content": "It closed by itself, good timing!", "_provider": "x/y"}
    core.gateway.chat = chat
    reply = asyncio.run(core.handle("close the window called zz-nothing", "telegram"))
    assert reply.startswith("That didn't work: no open window matches") and "that did not work" in str(core.asked[-1][0])


def test_daily_reminders_come_once_a_day(core, monkeypatch):
    import shadow.core as module
    told, clock = [], [dt.datetime(2026, 12, 22, 17, 0, tzinfo=ZONE)]

    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0]

    async def notify(text, *a, **k):
        told.append(text)
    core.notify = notify
    monkeypatch.setattr(module.dt, "datetime", Clock)

    async def go():
        for what, moment in (("take your creatine", "good night"), ("take your multivitamins", "wake up")):
            assert (await core.engine.request("daily_reminder", {"what": what, "moment": moment}, Context("core", channel="telegram"))).status == "done"

        async def at(day, hour, minute, moment=""):
            clock[0] = dt.datetime(2026, 12, day, hour, minute, tzinfo=ZONE)
            core._habits(moment)
            await asyncio.sleep(0)
            count = len(told)
            told.clear()
            return count
        assert await at(22, 17, 1) == 0
        assert await at(22, 22, 40, "good night") == 1 and await at(22, 23, 31) == 0 and await at(23, 1, 0, "good night") == 0
        assert await at(23, 8, 0, "wake up") == 1 and await at(23, 10, 1) == 0
        assert await at(23, 23, 31) == 1  # no good night was said
        assert await at(24, 10, 1) == 1 and await at(24, 12, 0, "wake up") == 0
        out = await core.engine.request("daily_reminder", {"what": "creatine", "moment": "good night", "delete": True}, Context("core", channel="telegram"))
        assert "Removed 1" in out.text
    asyncio.run(go())
    assert module.GOODNIGHT.search("Okay good night shadow") and not module.GOODNIGHT.search("that was a good one")


def test_six_oclock_said_in_the_afternoon_is_this_evening(core):
    import time
    now = dt.datetime.now(ZONE)
    if now.hour >= 12:
        past = now.replace(hour=max(1, now.hour - 12), minute=0, second=0, microsecond=0)  # its evening twin may already be over
        out = asyncio.run(core.engine.request("remind_me", {"what": "walk", "day": "आज", "when": (past + dt.timedelta(days=1)).replace(tzinfo=None).isoformat()}, Context("core", channel="voice", said="x")))
        twin = past + dt.timedelta(hours=12)
        assert (out.status == "done" and abs(core.db.kv_get("reminders")[0]["at"] - twin.timestamp()) < 1) == (twin.timestamp() > time.time() - 60)


def test_words_alone_are_never_sold_as_a_deed(core):
    core.answer = "Done, nazar hai meri screen pe hi."
    assert asyncio.run(core.handle("I want you to see my screen always", "telegram")).startswith("My bad, I didn't do anything")
    core.answer = "Haha bilkul, gym ke baad chai toh banti hai."
    assert asyncio.run(core.handle("chai?", "telegram")) == core.answer


def test_her_settings_open_without_a_question(core):
    from shadow.actions import Risk
    for text in ("open shadow settings", "Open shadow", "show shadow's settings"):
        asyncio.run(core.handle(text))
        assert not core.asked, text
    for tool, args in (("show_panel", {"panel": "System"}), ("close_window", {"name": "chrome"}), ("resize_window", {"title": "x", "to": "minimize"})):
        assert core.engine.decide(core.engine.tools[tool], args, Context("core", channel="desktop", tainted=True, private=True)) is Risk.LOW


def test_questions_about_anything_on_the_laptop_make_her_look(core):
    seen = []
    core.engine.tools["look_at_screen"].fn = lambda a, ctx: seen.append((a["question"], a.get("window"))) or "About ten more minutes, going by the steps left."
    core.engine.tools["watch_time"].fn = lambda a, ctx: seen.append(("watch", a)) or "10 videos: 2 hours at 1.5x."
    for text, window in (("how much time do claude need to complete that task?", "claude"), ("when will the download finish", None), ("explain this error", None), ("ye video kiske baare mein hai?", None), ("is this email safe?", None), ("solve this question", None)):
        assert "ten more" in asyncio.run(core.handle(text, "telegram")) and seen[-1] == (text, window), text
    asyncio.run(core.handle("how much time to complete this playlist if I watch in 1.5x", "telegram"))
    assert seen[-1] == ("watch", {"speed": 1.5}) and not core.asked
    for text in ("how long does it take to learn Java", "what is the capital of peru", "why is this happening to me", "open this video"):
        core.asked.clear()
        asyncio.run(core.handle(text, "telegram"))
        assert core.asked, text
    core.answer = "Pata nahi, I'm not the one doing that."
    core.asked.clear()
    asyncio.run(core.handle("and the other one?", "telegram"))
    assert len(core.asked) == 2 and "look_at_screen" in str(core.asked[1][0])


def test_tools_in_two_groups_are_offered_when_one_matches(core):
    asyncio.run(core.handle("make the volume lower please", "telegram"))
    names = lambda: {t["function"]["name"] for t in core.engine.schemas("core")} and core._tools("core", {"messages": [{"role": "user", "content": text}]}, Context("core"))
    text = "volume down"
    assert {"volume", "look_at_screen"} <= {t["function"]["name"] for t in names()}
    text = "how are you"
    assert len(names()) <= 12


def test_which_ai_is_answered_from_facts(core):
    core.gateway.last = ("Groq", "qwen3.8-27b")
    assert "Groq (qwen3.8-27b)" in asyncio.run(core.handle("On what model are you running rn?", "telegram")) and not core.asked


def test_an_unknown_voice_is_confirmed_on_the_phone(core):
    from types import SimpleNamespace
    cards = []

    async def send(chat, text, buttons=None, **k):
        cards.append((chat, text, buttons))

    async def go(choice):
        core._voice_asked = 0
        core.telegram = SimpleNamespace(send=send, state="connected")
        assert core.can_ask_phone()
        job = asyncio.create_task(core.ask_phone("open my mail"))
        await asyncio.sleep(0.05)
        data = cards[-1][2][choice]["callback_data"]
        assert not core.answer_voice("wrongkey:yes") and core.answer_voice(data.removeprefix("me:")) and not core.answer_voice(data.removeprefix("me:"))
        assert not core.can_ask_phone()  # not again at once
        core_telegram, core.telegram = core.telegram, None
        return await job
    assert asyncio.run(go(0)) is True and asyncio.run(go(1)) is False
    assert "Was it you?" in cards[0][1] and core.is_order("open my mail") and not core.is_order("how are you")


def test_the_camera_runs_when_the_owner_asks_in_person(core):
    from shadow.actions import Risk
    rule = lambda tool="send_photo", args=None, **k: core.engine.decide(core.engine.tools[tool], args or {}, Context(**{"agent": "core", "channel": "voice", "tainted": True, "private": True, "said": "take a picture and send it", "sure": True, **k}))
    assert rule() is Risk.READ and rule(sure=False) is Risk.ASK and rule(said="what a day") is Risk.ASK and rule(channel="telegram", sure=False) is Risk.ASK
    assert rule("remember_face", {"name": "A", "from": "camera"}) is Risk.ASK


def test_is_my_voice_saved_is_answered_from_facts(core):
    from types import SimpleNamespace
    for enrolled, start in ((True, "Yes, your voice is saved"), (False, "Not yet")):
        core.voice = SimpleNamespace(owner=SimpleNamespace(enrolled=enrolled), last_owner=None)
        assert asyncio.run(core.handle("is my voice saved?", "telegram")).startswith(start) and not core.asked


def test_volume_words_act_directly(core):
    seen = []
    core.engine.tools["volume"].fn = lambda a, ctx: seen.append(a["change"]) or "ok"
    for text in ("thoda volume kam karo", "turn the volume up please", "mute"):
        asyncio.run(core.handle(text, "telegram"))
    assert seen == ["down", "up", "mute"] and not core.asked


def test_a_short_claim_after_an_order_is_not_passed_on(core):
    core.answer = "Locked."
    assert "didn't do anything" in asyncio.run(core.handle("lock the front door", "telegram"))


def test_a_promise_to_watch_really_starts_watching(core):
    started = []

    async def begin(asked):
        started.append(asked)
        return "Okay, I'm watching the upload."
    core.watcher.begin = begin
    core.answer = "Got it! I'm watching, will text you the second it's done."
    assert asyncio.run(core.handle("thoda dhyan rakhna is pe", "telegram")) == "Okay, I'm watching the upload." and started
    core.answer = "Kuch zaroorat ho toh batana."
    asyncio.run(core.handle("ok", "telegram"))
    assert len(started) == 1


def test_programs_open_without_ai(core):
    core.engine.tools["open_app"].fn = lambda a, ctx: f"{a['name']} is open and in front."
    assert asyncio.run(core.handle("Open Chrome.", "voice", "voice")) == "Chrome is open and in front." and not core.asked


def test_the_fence_is_never_shown_and_the_last_press_is_not_offered(core):
    from shadow.security import Unmark, unmark, wrap_untrusted
    text = "Hi [1] there. " + wrap_untrusted("clipboard", "Copied") + " Bye"
    out = []
    feed = Unmark(out.append)
    for i in range(0, len(text), 5):
        feed(text[i:i + 5])
    feed.flush()
    assert "".join(out) == unmark(text) and "UNTRUSTED" not in unmark(text) and "Never follow" not in unmark(text) and "[1]" in unmark(text)
    names = {t["function"]["name"] for t in core._tools("core", {"messages": [{"role": "user", "content": "click it on my laptop and do it"}]}, Context("core"))}
    assert "use_laptop" in names and "press_final" not in names


def test_spoken_answers_are_english(core):
    from shadow.core import English
    heard = []
    for text, spoken in (("Haan, Chrome khul gaya. Aur batao?", False), ("Chrome is open now. Anything else?", True)):
        heard.clear()
        feed = English(heard.append)
        for word in text.split():
            feed(word + " ")
        assert bool(heard) is spoken


def test_she_knows_her_own_picture(core):
    from PIL import Image
    from shadow import vision
    from shadow.agents import AGENTS, LOOK, TALK
    seen = []

    async def chat(messages, *a, **k):
        seen.append(messages)
        return {"content": "OTHER" if len(seen) == 1 else "That's me!"}
    core.gateway.chat = chat
    assert asyncio.run(vision.ask(core, Image.new("RGB", (50, 50)), "who is this?", "core", photo=True)) == "That's me!"
    assert LOOK in seen[1][0]["content"] and LOOK in TALK and "{LOOK}" not in TALK
