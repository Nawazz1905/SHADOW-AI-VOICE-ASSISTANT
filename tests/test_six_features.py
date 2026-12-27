"""Whiteboard, showcase, countdown, circle and ask, live subtitles and job radar."""
import asyncio
import datetime as dt
import json
import time
from types import SimpleNamespace as NS

import numpy as np
import pytest

from shadow import jobs, overlay, screen_tools, stage
from shadow.gateway import NoProvider
from test_clock_and_handy import core  # noqa: F401
from test_core import make  # noqa: F401

DFA = {"title": "Ends in 01", "check": {"deterministic": True, "accepts": ["01", "1101", "0001"], "rejects": ["", "10", "0110"]}, "steps": [
    {"say": "We need three states.", "why": "They remember the last two symbols.", "board": {"type": "graph", "nodes": [{"id": "A", "start": True}, {"id": "B"}, {"id": "C", "accept": True}], "edges": []}},
    {"say": "A zero may begin the ending.", "why": "Zero comes first in zero one.", "board": {"type": "graph", "edges": [{"from": "A", "to": "B", "label": "0"}, {"from": "B", "to": "B", "label": "0"}, {"from": "A", "to": "A", "label": "1"}]}, "mark": ["B"]},
    {"say": "Then a one, and we are there.", "why": "That is the ending.", "board": {"type": "graph", "edges": [{"from": "B", "to": "C", "label": "1"}, {"from": "C", "to": "B", "label": "0"}, {"from": "C", "to": "A", "label": "1"}]}}]}


def say(core, text):  # noqa: F811
    return asyncio.run(core.handle(text, "voice", "voice"))


def brain(core, *answers):  # noqa: F811
    asked, left = [], list(answers)

    async def chat(messages, tools=None, **k):
        asked.append((messages, k))
        one = left.pop(0) if left else "{}"
        if isinstance(one, Exception):
            raise one
        return {"content": one if isinstance(one, str) else json.dumps(one)}
    core.gateway.chat = chat
    return asked


def teach(core, *answers, text="teach me the dfa for strings ending in 01"):  # noqa: F811
    asked = brain(core, *answers)
    return say(core, text), asked


# -- whiteboard --------------------------------------------------------------------
@pytest.mark.parametrize("text,topic", [
    ("Shadow, teach me pushdown automata", "pushdown automata"), ("can you teach me how to convert an NFA to a DFA please", "how to convert an NFA to a DFA"), ("teach me this", "this"), ("explain this question on the whiteboard", "this question"),
    ("draw the parse tree of id+id on the board", "the parse tree of id+id"), ("open the whiteboard and explain recursion", "recursion")])
def test_what_should_be_taught(text, topic):
    m = stage.TEACH.fullmatch(text)
    assert m and (m["a"] or m["b"] or m["c"]).lower().removeprefix("how to ").strip() == topic.lower().removeprefix("how to "), m and m.groupdict()


@pytest.mark.parametrize("text", ["my teacher is mean", "did you teach me this before?", "open dashboard", "who will teach us tomorrow", "explain this question"])
def test_other_sentences_open_no_whiteboard(text):
    assert not stage.TEACH.fullmatch(text)


def test_a_lesson_step_by_step(core):  # noqa: F811
    seen = []
    core.watchers.append(lambda kind, data: seen.append((kind, data)))
    told, asked = teach(core, DFA)
    assert told == "We need three states." and "ending in 01" in asked[0][0][1]["content"] and ("stage", "lesson") in seen
    assert say(core, "why?") == "They remember the last two symbols."
    assert say(core, "next") == "A zero may begin the ending." and say(core, "okay next step") == "Then a one, and we are there."
    page = core.stage.page()
    assert page["kind"] == "lesson" and page["n"] == 2 and len(page["board"]["edges"]) == 6 and [n["at"][0] for n in page["board"]["nodes"]] == [0, 1, 2]
    assert say(core, "go back") == "A zero may begin the ending." and core.stage.page()["mark"] == ["B"]
    assert say(core, "start over") == "We need three states." and "last step" in say(core, "next") + say(core, "next") + say(core, "next")
    assert say(core, "close the whiteboard").startswith("Whiteboard closed") and core.stage.page()["kind"] == ""


def test_next_belongs_to_the_music_without_a_lesson(core):  # noqa: F811
    assert asyncio.run(core.stage.first("next", "voice")) == "" and asyncio.run(core.stage.first("close it", "voice")) == ""


def test_a_wrong_automaton_is_sent_back(core):  # noqa: F811
    bad = json.loads(json.dumps(DFA))
    bad["steps"][2]["board"]["edges"][0] = {"from": "B", "to": "A", "label": "1"}
    told, asked = teach(core, bad, DFA)
    note = asked[1][0][-1]["content"]
    assert told == "We need three states." and 'rejects "01"' in note and len(core.stage.lesson["steps"][2]["board"]["edges"]) == 6
    assert "arrows" in " ".join(stage.mistakes(json.loads(json.dumps(DFA | {"steps": DFA["steps"][:2]})), stage.boards(DFA | {"steps": DFA["steps"][:2]})))


def test_a_lesson_that_stays_wrong_says_so(core):  # noqa: F811
    bad = json.loads(json.dumps(DFA))
    bad["steps"][2]["board"]["edges"].pop()
    told, asked = teach(core, bad, bad, bad)
    assert "compare it with your notes" in told
    told, _ = teach(core, "no json", "still none", "sorry")
    assert "couldn't draw" in told and not core.stage.busy and core.stage.page()["kind"] == ""


def test_nfa_with_empty_moves():
    b = stage.boards({"steps": [{"say": "a", "board": {"type": "graph", "nodes": [{"id": "1", "start": True}, {"id": "2"}, {"id": "3", "accept": True}], "edges": [{"from": "1", "to": "2", "label": "ε"}, {"from": "2", "to": "3", "label": "a, b"}]}}, {"say": "b", "board": {}}]})[-1]["board"]
    assert stage.accepts(b, "a") and stage.accepts(b, "b") and not stage.accepts(b, "") and not stage.accepts(b, "ab")


def test_a_parsing_trace_is_followed():
    good = [["$", "id+id$", "Shift"], ["$id", "+id$", "Reduce E → id"], ["$E", "+id$", "Shift"], ["$E+", "id$", "Shift"], ["$E+id", "$", "Reduce E → id"], ["$E+E", "$", "Reduce E → E+E"], ["$E", "$", "Accept"]]
    lesson = lambda rows: {"steps": [{"say": "one", "board": {"type": "table", "head": ["Stack", "Input", "Action"], "rows": rows[:1]}}, {"say": "all", "board": {"type": "table", "rows": rows[1:]}}]}
    check = lambda rows: stage.mistakes(lesson(rows), stage.boards(lesson(rows)))
    assert check(good) == [] and check(good[:2] + good[3:]) and "accept" in check(good[:-1])[0]


def test_boards_take_no_nonsense():
    for bad in ({"steps": []}, {"steps": [{"say": "x", "board": {"type": "video"}}] * 2}, {"steps": [{"say": "", "board": {}}] * 2}, {"steps": [{"say": "x", "board": {"type": "table", "rows": [["a"]]}}] * 2}):
        with pytest.raises(ValueError):
            stage.boards(bad)
    grown = stage.boards({"steps": [{"say": "a", "board": {"type": "lines", "lines": ["one"]}}, {"say": "b", "board": {"type": "lines", "lines": ["one", "two"]}}, {"say": "c", "board": {"type": "tree", "root": {"label": "E", "children": ["id"]}}}]})
    assert grown[1]["board"]["lines"] == ["one", "two"] and grown[2]["board"]["root"]["children"] == [{"label": "id", "children": []}]


def test_the_second_ai_corrects_the_words(core):  # noqa: F811
    async def run():
        brain(core, DFA, {"fixes": [{"step": 2, "why": "A trailing zero is the first half of the ending."}, {"step": 99, "say": "x"}]})
        await core.handle("teach me the dfa for strings ending in 01", "voice", "voice")
        await asyncio.gather(*core._jobs)
    asyncio.run(run())
    assert core.stage.lesson["steps"][1]["why"].startswith("A trailing zero") and core.stage.lesson["steps"][1]["say"] == "A zero may begin the ending."


def test_questions_during_a_lesson(core):  # noqa: F811
    teach(core, DFA)
    brain(core, "Because C remembers both symbols.")
    assert say(core, "but how does it know that both came?") == "Because C remembers both symbols." and core.stage.page()["said"].startswith("Because C")
    brain(core, "OTHER", "Sunny, probably.")
    assert "Sunny" in say(core, "why do cats like boxes?")
    assert "AM" in say(core, "what is the time") or "PM" in say(core, "what is the time")


def test_plain_formulas():
    assert stage.flat(r"**So** $q_0 \rightarrow q_1$, $3 \equiv 0 \pmod 3$ costs $5") == "So q_0 → q_1, 3 ≡ 0 (mod 3) costs $5"


# -- showcase -------------------------------------------------------------------------
def test_showcase_keeps_private_things_out(core):  # noqa: F811
    core.memory.remember("secret crush", "They like somebody called Zoya", "personal")
    core.memory.add_message("voice", "owner", "user", "my locker code word is tulip")
    assert "I'm Shadow" in say(core, "start showcase mode") and core.stage.page()["showcase"]
    asked = brain(core, "That stays between us.", "On this laptop.")
    assert say(core, "who does your owner like?") == "That stays between us."
    sent = json.dumps(asked[0][0]).lower()
    assert "zoya" not in sent and "tulip" not in sent and asked[0][1]["private"] is False and not asked[0][1].get("tools")
    ran = []

    async def request(tool, args, ctx, **k):
        ran.append(tool)
        return NS(status="done", text="ok", action_id="")
    core.engine.request = request
    for text in ("read my latest emails", "show my notes", "what is on my plan today", "send hi to Kabir on WhatsApp"):
        say(core, text)
    assert ran == []
    assert "just us" in say(core, "stop showcase") and core.stage.page()["kind"] == ""


def test_visitors_can_talk_but_not_order(core):  # noqa: F811
    say(core, "introduce yourself")
    brain(core, "I'm made of Python.", "Nice try.")
    visitor = lambda text: asyncio.run(core.handle(text, "voice", "voice", principal="guest"))
    assert visitor("next").startswith("You just talk to me") and visitor("what are you made of?") == "I'm made of Python."
    visitor("stop showcase")
    assert core.stage.show
    core.lockdown("test")
    assert not core.stage.show


def test_showcase_numbers_are_counted(core):  # noqa: F811
    facts = core.stage.facts()
    assert int(facts["lines"].replace(",", "")) > 10000 and int(facts["tests"].replace(",", "")) > 400 and facts["tools"] == len(core.engine.tools)


# -- New Year ----------------------------------------------------------------------------
ZONE = dt.timezone(dt.timedelta(hours=5, minutes=30))


def test_the_countdown_starts_by_itself(core, monkeypatch):  # noqa: F811
    monkeypatch.setattr("shadow.modes.idle", lambda: 5)
    at = lambda *a: dt.datetime(*a, tzinfo=ZONE)

    async def run():
        await core.stage.tick(at(2026, 12, 31, 23, 49))
        assert not core.stage.count
        await core.stage.tick(at(2026, 12, 31, 23, 50))
        assert core.stage.page()["kind"] == "countdown" and len(core.sent) == 1
        core.stage.close()
        await core.stage.tick(at(2026, 12, 31, 23, 51))
        assert not core.stage.count and len(core.sent) == 1  # closed is closed
        await core.stage.tick(at(2027, 1, 1, 0, 1))
        assert len(core.sent) == 1
    asyncio.run(run())


def test_away_at_midnight_only_a_message(core, monkeypatch):  # noqa: F811
    monkeypatch.setattr("shadow.modes.idle", lambda: 9999)
    core.memory.add_message("voice", "owner", "user", "hi")

    async def run():
        for when in ((2026, 12, 31, 23, 55), (2027, 1, 1, 0, 0), (2027, 1, 1, 0, 1)):
            await core.stage.tick(dt.datetime(*when, tzinfo=ZONE))
    asyncio.run(run())
    assert not core.stage.count and len(core.sent) == 1 and "Happy New Year 2027" in core.sent[0][0] and "1 day together" in core.sent[0][0]


def test_midnight_wishes_and_plays_the_playlist(core, monkeypatch):  # noqa: F811
    ran, real = [], asyncio.sleep

    async def request(tool, args, ctx, **k):
        ran.append((tool, args))
        return NS(status="done", text="Playing.", action_id="")

    async def run():
        core.engine.request = request
        monkeypatch.setattr(stage.asyncio, "sleep", lambda s: real(0))
        core.stage.count = {"at": time.time() + .05, "year": 2027, "recap": ["9 days together"], "preview": False}
        core.awake.begin = lambda n: real(0)
        await core.stage._wait()
    asyncio.run(run())
    assert ran == [("play_song", {"playlist": "my"})] and "Happy New Year 2027" in core.sent[0][0]


def test_a_preview_plays_and_sends_nothing(core):  # noqa: F811
    async def run():
        assert "Ten seconds" in await core.handle("test the new year countdown", "voice", "voice")
        assert 10 < core.stage.page()["left"] <= 12 and core.stage.page()["preview"]
        core.stage.count["at"] = time.time() - 1
        core.stage._midnight.cancel()
        await core.stage._wait()
        assert "closed" in await core.handle("close the countdown", "voice", "voice")
    asyncio.run(run())
    assert core.sent == []


# -- circle and ask ------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["Shadow, let me circle something", "circle and ask", "I want to select a part of my screen", "circle this"])
def test_circle_words(text):
    assert screen_tools.CIRCLE.fullmatch(text)


def test_the_box():
    assert overlay.box(300, 200, 100, 50, 1920, 1080) == (100, 50, 300, 200) and overlay.box(5, 5, 9, 9, 1920, 1080) is None and overlay.box(-20, 10, 5000, 90, 1920, 1080) == (0, 10, 1920, 90)
    for part in ((10, 10, 200, 200), (1700, 900, 1910, 1070), (0, 0, 1920, 1080)):
        x, y = overlay.place(part, (460, 250), 1920, 1080)
        assert 0 <= x <= 1460 and 0 <= y <= 830


def circled(core, monkeypatch, seen):  # noqa: F811
    from PIL import Image

    from shadow import vision
    looks = []

    async def ask(c, image, question, agent, **k):
        looks.append((image.size, question))
        return seen
    monkeypatch.setattr(vision, "ask", ask)
    core.gateway.require = lambda *a, **k: None
    core.circle.image, core.circle.used = Image.new("RGB", (40, 30)), time.time()
    return looks


def test_only_the_box_is_looked_at(core, monkeypatch):  # noqa: F811
    looks = circled(core, monkeypatch, "It's a missing semicolon in line **3**.")
    assert say(core, "what does this error mean?") == "It's a missing semicolon in line 3." and looks[0][0] == (40, 30)
    assert core.engine.tools["look_at_circle"].private and core.engine.tools["look_at_circle"].untrusted
    n = len(looks)
    say(core, "play some songs that I like")
    core.circle.used -= 700
    asyncio.run(core.circle.first("what does this mean?", "voice"))
    assert len(looks) == n


def test_a_circled_question_is_solved_by_two(core, monkeypatch):  # noqa: F811
    circled(core, monkeypatch, "STUDY\nHow many states? (a) 2 (b) 3")
    got = []

    async def compare(messages, question, vision=()):
        got.append(messages)
        return "(b) 3\n\nBoth agree."
    core.compare = compare
    assert "Both agree" in asyncio.run(core.circle.ask("Solve", "desktop")) and set(got[0]) == {"groq", "gemini"} and "How many states" in got[0]["groq"][1]["content"]
    asked = brain(core, "One state for each remainder, $r \\leq 2$.")
    assert asyncio.run(core.circle.ask("why is it 3?", "desktop")) == "One state for each remainder, r ≤ 2." and len(asked) == 1


def test_circle_needs_the_owner(core):  # noqa: F811
    core.principal = "guest"
    assert "Not while" in asyncio.run(core.circle.begin()) and core.circle.window is None
    core.principal = "owner"
    out = asyncio.run(core.circle.ask("explain", "desktop"))
    assert "nothing is circled" in out


# -- subtitles ---------------------------------------------------------------------------------
@pytest.mark.parametrize("text,on,language", [
    ("turn on subtitles", True, ""), ("Shadow, live subtitles please", True, ""), ("give me english subtitles for this video", True, ""), ("telugu subtitles", True, "telugu"), ("start subtitles for this Telugu movie", True, "telugu"),
    ("subtitles off", False, ""), ("stop the subtitles", False, ""), ("turn off captions", False, "")])
def test_subtitle_words(text, on, language):
    m = screen_tools.SUBS.fullmatch(text)
    assert m and bool(m["off"] or m["off2"]) != on and (m["l1"] or m["l2"] or "").lower() == language


@pytest.mark.parametrize("text", ["what are subtitles?", "the subtitles in that movie were bad", "download the subtitles file"])
def test_talk_about_subtitles_starts_nothing(text):
    assert not screen_tools.SUBS.fullmatch(text)


def test_cut_where_it_is_still():
    sound = np.ones(16000 * 9, dtype=np.float32) * .3
    sound[16000 * 6:16000 * 6 + 1600] = 0
    assert abs(screen_tools.quietest(sound, 16000, 4.5, 8) - 16000 * 6.05) < 1600


def hear(core, *results):  # noqa: F811
    calls, left = [], list(results)

    async def transcribe(wav, seconds=0, **k):
        calls.append(k)
        one = left.pop(0)
        if isinstance(one, Exception):
            raise one
        return one
    core.gateway.transcribe = transcribe
    return calls


def test_lines_of_subtitles(core):  # noqa: F811
    s, sound, line = core.subtitles, np.ones(16000, dtype=np.float32) * .01, lambda: asyncio.run(core.subtitles.line(sound, 16000))
    calls = hear(core, {"text": "नमस्ते दोस्तों", "language": "Hindi"}, {"text": "Hello there.", "language": "English"}, {"text": "...", "language": "", "noise": True}, {"text": "sari", "language": "Tamil"}, {"text": "Come here, son.", "language": "English"}, {"text": "Eat first.", "language": "English"})
    asked = brain(core, '"Hello friends."')
    assert line() == "Hello friends." and calls[0]["light"] and "नमस्ते" in asked[0][0][1]["content"]
    assert line() == "Hello there." and len(asked) == 1 and line() == ""
    assert line() == "Come here, son." and "english" in calls[4]  # Whisper is weak there: another model listens itself
    assert line() == "Eat first." and "english" in calls[5]
    s.language, s.direct = "telugu", 0
    calls = hear(core, {"text": "-", "language": "English"})
    assert line() == "" and "Telugu" in calls[0]["english"]
    for nothing in ("<noise>", "-.", "[Music]", "(music playing) ...", "No speech detected.", "Music"):
        assert s._new(nothing) == ""
    assert s._new("Music is my life.") and s._new("(laughs) Come here.") and s._new("No, don't go.")


class Window:
    def __init__(self, kind):
        self.alive, self.got = True, []

    async def start(self):
        pass

    def send(self, **data):
        self.got.append(data)

    async def stop(self):
        self.alive = False


def test_subtitles_run_and_stop(core, monkeypatch):  # noqa: F811
    monkeypatch.setattr(screen_tools, "Program", Window)
    core.gateway.require = lambda *a, **k: None
    pieces = [np.ones(16000, dtype=np.float32) * .1, np.ones(16000, dtype=np.float32) * .1]

    def listen(stop, chunks, loop, rate):
        for p in pieces:
            loop.call_soon_threadsafe(core.subtitles._put, chunks, p)
        while not stop.is_set():
            time.sleep(.01)
    core.subtitles._listen = listen

    async def run():
        hear(core, {"text": "First line.", "language": "English"}, NoProvider("daily limit", time.time() + 60, "capped"))
        assert "Subtitles on" in await core.handle("turn on subtitles", "voice", "voice")
        window = core.subtitles.window
        await asyncio.wait_for(asyncio.gather(core.subtitles.job, return_exceptions=True), 5)
        assert {"text": "First line."} in window.got and not window.alive and "speech limit" in core.sent[-1][0]
        hear(core, *[{"text": "x", "language": "English"}] * 5)
        await core.handle("turn on subtitles", "voice", "voice")
        assert await core.handle("stop subtitles", "voice", "voice") == "Subtitles off."
        await asyncio.gather(core.subtitles.job, return_exceptions=True)
        assert not core.subtitles.on and not core.subtitles.window.alive
    asyncio.run(run())


def test_a_limit_for_one_minute_is_only_a_pause(core, monkeypatch):  # noqa: F811
    monkeypatch.setattr(screen_tools, "Program", Window)
    core.gateway.require = lambda *a, **k: None
    core.subtitles.PAUSE = .01

    def listen(stop, chunks, loop, rate):
        for _ in range(3):
            loop.call_soon_threadsafe(core.subtitles._put, chunks, np.ones(16000, dtype=np.float32) * .1)
        while not stop.is_set():
            time.sleep(.01)
    core.subtitles._listen = listen

    async def run():
        hear(core, NoProvider("busy", time.time() + 20, "failed"), {"text": "Back again.", "language": "English"}, NoProvider("daily limit", time.time() + 9999, "capped"))
        await core.handle("telugu subtitles", "voice", "voice")
        window = core.subtitles.window
        await asyncio.wait_for(asyncio.gather(core.subtitles.job, return_exceptions=True), 5)
        assert {"text": "Back again."} in window.got and any("One moment" in g["text"] for g in window.got) and "speech limit" in core.sent[-1][0]
    asyncio.run(run())


def test_telugu_letters_become_english(core):  # noqa: F811
    hear(core, {"text": "చేతులు కడుక్కోవాలి", "language": "English"})
    brain(core, "Wash your hands.")
    core.subtitles.language = "telugu"
    assert asyncio.run(core.subtitles.line(np.ones(16000, dtype=np.float32) * .1, 16000)) == "Wash your hands."


def test_muted_laptop_has_no_sound_to_read(core, monkeypatch):  # noqa: F811
    monkeypatch.setattr("shadow.winaudio.speakers", lambda *a, **k: {"muted": True})
    core.gateway.require = lambda *a, **k: None
    assert "muted" in say(core, "turn on subtitles") and not core.subtitles.on


# -- job radar -----------------------------------------------------------------------------------
def listing(n, title="Python Intern", company="", text="Python and SQL", **more):
    return {"title": title, "company": company or f"Firm {n}", "url": f"https://himalayas.app/jobs/{n}", "where": "India", "kind": "Intern", "pay": "₹10,000 a month", "text": text, "at": int(time.time()), "until": 0, "from": "Himalayas"} | more


def feed(core, *rows):  # noqa: F811
    async def found():
        have = set(core.db.kv_get("jobs_seen", []) or [])
        return [r for r in rows if f"{r['company']}|{r['title']}".lower() not in have]
    core.radar.found = found


@pytest.mark.parametrize("text", ["find jobs for me", "Shadow, any new internships?", "job radar", "find me some internships that match my skills", "are there any jobs for me"])
def test_job_words(text):
    assert jobs.FIND.fullmatch(text)


@pytest.mark.parametrize("text", ["my job is boring", "good job", "nice job shadow", "find my phone", "what is a job queue"])
def test_not_job_words(text):
    assert not jobs.FIND.fullmatch(text)


def test_skills(core):  # noqa: F811
    assert "Python, Java, SQL" in say(core, "my skills are Python, Java and a bit of SQL")
    say(core, "add React to my skills")
    say(core, "remove Java from my skills")
    assert core.radar.skills() == ["Python", "SQL", "React"] and "React" in say(core, "what are my skills")


def test_links_come_from_the_listing_not_from_the_ai(core):  # noqa: F811
    core.radar.set_skills(["Python"])
    feed(core, listing(1), listing(2, "Data Intern"))
    asked = brain(core, {"picks": [{"id": 2, "why": "Python fits. See https://evil.example/x"}, {"id": 7, "why": "invented"}]})
    told = asyncio.run(core.handle("find jobs for me", "telegram"))
    assert "Data Intern, Firm 2" in told and "himalayas.app/jobs/2" in told and "evil.example" not in told and "UNTRUSTED" in asked[0][0][1]["content"] and "invented" not in told
    row = core.db.one("SELECT * FROM jobs")
    assert row["status"] == "found" and row["role"] == "Data Intern" and row["tainted"] == 1
    opened = []

    async def request(tool, args, ctx, **k):
        opened.append((tool, args))
        return NS(status="done", text="ok", action_id="")
    core.engine.request = request
    assert "apply button is yours" in say(core, "open job one") and opened == [("open_website", {"url": "https://himalayas.app/jobs/2"})]


def test_an_opening_comes_once(core):  # noqa: F811
    feed(core, listing(1))
    brain(core, {"picks": [{"id": 1, "why": "Fits."}]})
    assert "1 new one" in asyncio.run(core.radar.run()) and "No new openings" in asyncio.run(core.radar.run()) and asyncio.run(core.radar.run(False)) == ""


def test_without_skills_she_asks_once(core):  # noqa: F811
    feed(core)
    first, second = asyncio.run(core.radar.run(False)), asyncio.run(core.radar.run(False))
    assert "What are your skills" in first and second == ""


def test_every_morning_once(core):  # noqa: F811
    core.online = True
    feed(core, listing(1), listing(2))
    brain(core, {"picks": [{"id": 1, "why": "Fits."}]}, {"picks": [{"id": 1, "why": "Fits."}]})
    hour, minute = map(int, core.settings.get("morning_briefing").split(":"))
    due = dt.datetime.now(ZONE).replace(hour=hour, minute=minute) + dt.timedelta(minutes=6)

    async def tick(when):
        await core.radar.tick(when)
        if core.radar.job:
            await core.radar.job

    async def run():
        await tick(due - dt.timedelta(minutes=10))
        assert core.sent == []
        await tick(due)
        await tick(due + dt.timedelta(minutes=1))
        assert len(core.sent) == 1 and "Job radar" in core.sent[0][0]
        assert "off" in await core.handle("turn off job radar", "telegram")
        await tick(due + dt.timedelta(days=1))
        assert len(core.sent) == 1
    asyncio.run(run())


def test_what_is_left_out(core, monkeypatch):  # noqa: F811
    now = int(time.time())
    raw = lambda title, n, **more: {"title": title, "companyName": f"C{n}", "applicationLink": f"https://himalayas.app/x/{n}?utm=1", "locationRestrictions": ["India"], "employmentType": "Intern", "minSalary": 800000, "maxSalary": 1000000, "currency": "INR", "salaryPeriod": "annual", "description": "<p>Python</p>", "pubDate": now - n} | more
    rows = [raw("Python Intern", 1), raw("Senior Python Developer", 2), raw("Java Intern", 3, description="Pay a registration fee of 500"), raw("Old Intern", 4, pubDate=now - 90 * 86400), raw("Closed Intern", 5, expiryDate=now - 5), raw("Odd Intern", 6, applicationLink="https://elsewhere.example/1"), {"title": None}]

    async def answer(web, url, params):
        if "remotive" in url:
            raise OSError("down")
        return {"jobs": rows}
    core.radar._json = answer
    found = asyncio.run(core.radar.found())
    assert [f["title"] for f in found] == ["Python Intern"] and found[0]["pay"] == "₹8,00,000 to 10,00,000 a year" and found[0]["url"] == "https://himalayas.app/x/1" and found[0]["text"] == "Python"

    async def down(web, url, params):
        raise OSError("down")
    core.radar._json = down
    assert "aren't answering" in say(core, "find jobs for me")
