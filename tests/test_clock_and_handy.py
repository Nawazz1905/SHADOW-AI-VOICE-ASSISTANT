"""The clock, contacts, voice typing, copied texts, files by their contents, and the mistakes from the evening of 24 December."""
import asyncio
import time
from types import SimpleNamespace as NS

import pytest

from shadow import clock, handy
from shadow.core import CUT, DOING, GOODNIGHT, plain
from shadow.orders import NOT_OPEN, SILENT
from shadow.tools_web import named
from shadow.voice import mend
from test_core import make  # noqa: F401
from test_life import core  # noqa: F401


@pytest.mark.parametrize("text,want", [
    ("put a timer for one hour.", 3600), ("start a one hour timer, right?", 3600), ("set a timer for an hour and a half", 5400), ("timer 10 minutes", 600), ("twenty five minute timer please", 1500), ("can you set a timer for 1 hour and 30 minutes?", 5400),
    ("10 minute ka timer laga do", 600), ("set a timer for half an hour", 1800), ("wake me in 20 minutes", 1200), ("start a 2 and a half hour timer", 9000)])
def test_a_timer_in_everyday_words(text, want):
    assert clock.parse(text)[:2] == ("ring", want)


@pytest.mark.parametrize("text", ["remind me in 10 minutes to check the timer", "set rest timer 90 seconds", "why didn't you set the timer for 5 minutes", "don't set a timer for 10 minutes", "24/7", "i woke up at 7", "bench press 3x8", "focus timer 25 minutes",
                                  "what time is it in the movie", "set an alarm for 7 and remind me to eat", "Okay, we don't have a timer.", "my alarm clock broke in 2020", "time is money", "open the clock app"])
def test_other_sentences_are_not_for_the_clock(text):
    assert clock.parse(text) is None


@pytest.mark.parametrize("text,do", [("Can you show me the timer which I asked you to start?", "see"), ("show my alarms", "see"), ("how much time is left on the timer", "see"), ("any alarms?", "see"), ("cancel the 7 am alarm", "cancel"), ("turn off all alarms", "cancel"),
                                     ("pause the timer", "hold"), ("add 5 minutes to the timer", "more"), ("start stopwatch", "watch"), ("stop the stopwatch", "watch"), ("lap", "watch"), ("what's the time", "time"), ("kitne baje hai", "time"), ("set a timer", "ask"), ("set an alarm", "ask")])
def test_the_rest_of_the_clock(text, do):
    assert clock.parse(text)[0] == do


@pytest.fixture
def ticking(core, monkeypatch):  # noqa: F811
    core.notes = []

    async def notify(text, *a, **k):
        core.notes.append(text)
    monkeypatch.setattr(core, "notify", notify)
    monkeypatch.setattr(clock, "beep", lambda: None)
    return core


def test_a_timer_rings_once_and_can_be_cancelled(ticking):
    c = ticking.clock

    async def go():
        assert c.answer("timer 1 second for noodles").startswith("Timer on: 1 second for noodles") and "noodles" in c.answer("show my timer")
        await asyncio.sleep(1.4)
        assert ticking.notes == ["⏰ Time's up: noodles!"] and c.answer("show timers") == "No timer or alarm is running."
        assert c.answer("stop") == "Okay, it's quiet." and c.answer("snooze for 2 minutes") == "Okay, 2 minutes more." and "noodles" in c.left()
        c.cancel()
        c.answer("set a timer for 1 second")
        assert c.answer("cancel the timer") == "Timer cancelled."
        await asyncio.sleep(1.2)
        assert len(ticking.notes) == 1
    asyncio.run(go())


def test_pausing_adding_and_asking_back(ticking):
    c = ticking.clock

    async def go():
        assert c.answer("set a timer") == "For how long?" and c.answer("10 minutes").startswith("Timer on: 10 minutes")
        assert c.answer("pause the timer") == "Timer paused." and c.rows()[0]["held"] > 598 and "paused" in c.left()
        assert "15 minutes" in c.answer("add 5 minutes to the timer") and "left" in c.answer("resume the timer") and c.rows()[0]["at"] > time.time() + 890
        assert c.answer("set an alarm") == "For what time?" and "7:30 AM" in c.answer("7:30 am")
        c.cancel()
        assert c.answer("how is life") == "" and c.answer("10 minutes") == ""
    asyncio.run(go())


def test_alarms(ticking):
    c = ticking.clock

    async def go():
        assert "7:00 AM" in c.answer("wake me up at 7 am") and ":30 " in c.answer("set an alarm for half past six")
        assert "for gym" in c.answer("set an alarm for 6 am for gym") and "every day" in c.answer("alarm at 5:45 am every day")
        assert "on weekdays" in c.answer("wake me at 7 every weekday") and c.rows()[-1]["days"] == [0, 1, 2, 3, 4]
        assert "every Monday" in c.answer("set alarm for 8 am every monday") and "Monday" in c.left()
        assert "no alarm at that time" in c.answer("cancel the 11 am alarm") and len(c.rows()) == 6
        assert c.answer("cancel the 5:45 am alarm") == "Alarm cancelled." and c.answer("cancel the gym alarm") == "Alarm cancelled." and len(c.rows()) == 4
        assert "4 alarms" in c.answer("cancel all alarms")
        assert "not a time" in c.answer("set an alarm for 29")
    asyncio.run(go())


def test_a_daily_alarm_comes_back_the_next_day(ticking):
    c = ticking.clock

    async def go():
        c.ring(1, "tablets", True, list(range(7)))
        await asyncio.sleep(1.3)
        assert "Alarm" in ticking.notes[0] and "tablets" in ticking.notes[0] and c.ringing
        assert c.hush() and 86300 < c.rows()[0]["at"] - time.time() < 86401
        c.cancel()
    asyncio.run(go())


def test_stopwatch(ticking):
    c = ticking.clock
    assert "isn't running" in c.answer("show stopwatch") and c.answer("start stopwatch") == "Stopwatch is running."
    c.db.kv_set("stopwatch", {**c._watch(), "began": time.time() - 65})
    assert c.answer("lap") == "Lap 1: 1 minute 5 seconds." and c.answer("stop the stopwatch") == "1 minute 5 seconds." and "Stopped at" in c.answer("show stopwatch") and "zero" in c.answer("reset stopwatch")


def test_the_page_and_its_buttons(ticking):
    c = ticking.clock

    async def go():
        c.do({"do": "alarm", "at": "06:30", "days": [0, 1], "what": "run"})
        c.do({"do": "timer", "seconds": 60, "what": "tea"})
        p = c.page()
        assert {t["what"] for t in p["timers"]} == {"run", "tea"} and p["world"][0]["name"] == "London" and any(z["name"] == "Paris" for z in p["cities"])
        c.do({"do": "city", "id": "Europe/Paris"})
        assert c.page()["world"][-1]["name"] == "Paris"
        with pytest.raises(ValueError):
            c.do({"do": "city", "id": "../x"})
        c.cancel()
    asyncio.run(go())


def test_it_works_in_the_chat_and_opens_only_on_request(core):  # noqa: F811
    async def go():
        assert (await core.handle("put a timer for one hour.", "voice")).startswith("Timer on: 1 hour") and core.panel[1] == ""
        assert "59 minutes" in (told := await core.handle("Can you show me the timer which I asked you to start?", "voice")) or "1 hour" in told
        assert core.panel[1] == "Board:clock"
        assert await core.handle("close it", "telegram") == "Hidden." and core.panel[1] == ""
        assert await core.handle("open clock", "desktop") == "Here you go." and await core.handle("close clock", "desktop") == "Hidden."
        assert (await core.handle("Show", "telegram")).startswith("Show what?")
        core.clock.cancel()
    asyncio.run(go())


# -- the mistakes ------------------------------------------------------------------
@pytest.mark.parametrize("text,want", [
    ("I think open Chrome and play Hangover song from DC movie.", "open Chrome and play Hangover song from DC movie."), ("Okay, that's fine, but... Okay, open, Claude.", "open Claude."), ("Thanks and thanks. Close yourself.", "Close yourself."),
    ("Open, Claude.", "Open Claude."), ("For now, type hey Claude.", "type hey Claude."), ("Good night love ya", "Good night love ya"), ("nice set of songs", "nice set of songs"), ("I think you are cute", "I think you are cute"), ("stop, don't", "stop, don't")])
def test_words_around_an_order(text, want):
    assert plain(text) == want


def test_songs_with_a_film_and_a_second_try(core, monkeypatch):  # noqa: F811
    assert core.songs.parse("open Chrome and play Hangover song from DC movie.")[0] == "Hangover song DC" and core.songs.parse("play a movie") is None
    assert SILENT.fullmatch("The song is not being played yet.") and SILENT.fullmatch("it's not playing") and not SILENT.fullmatch("the song is nice")
    played = []

    async def play(words, volume, ctx):
        played.append(words)
        return "Playing."
    monkeypatch.setattr(core.songs, "play", play)
    core.memory.add_message("voice", "owner", "user", "I think open Chrome and play Hangover song from DC movie.")
    assert asyncio.run(core.handle("The song is not being played yet.", "voice")) == "Playing." and played == ["Hangover song DC"]


def test_not_open_yet_means_what_they_asked_for(core, monkeypatch):  # noqa: F811
    opened, real = [], core.engine.request

    async def request(tool, args, ctx, **k):
        if tool != "open_app":
            return await real(tool, args, ctx, **k)
        opened.append(args["name"])
        return NS(status="done", text="Claude is open and in front.")
    monkeypatch.setattr(core.engine, "request", request)
    core.memory.add_message("voice", "owner", "user", "Okay, that's fine, but... Okay, open, Claude.")
    assert "Claude is open" in asyncio.run(core.handle("It's not opened yet.", "voice")) and opened == ["claude"]
    assert mend("Clawde is not open yet.") == "Claude is not open yet." and NOT_OPEN.fullmatch("Claude is not open yet.")


def test_never_a_word_inside_claude(core):  # noqa: F811
    for text in ("Whatever I say, please type in Claude, okay?", "type hello in claude"):
        assert "can't write or press anything inside Claude" in asyncio.run(core.handle(text, "voice"))


def test_taken_is_taken(core):  # noqa: F811
    core.db.kv_set("habits", [{"what": "take your creatine", "moment": "good night", "last": ""}, {"what": "take your multivitamins", "moment": "wake up", "last": ""}])
    core.board.add("supplement", "Creatine")
    assert "creatine and multivitamins" in (told := core.say("Done took creatine and multivitamins")) and "won't remind" in told
    assert all(h["last"] for h in core.db.kv_get("habits")) and core.board.page()["supplements"] and next(s for s in core.board.page()["supplements"] if s["title"] == "Creatine")["today"]
    assert core.board.took("did i take my creatine?") == "" and core.board.took("I took a walk") == "" and core.board.took("I haven't taken my creatine") == ""


def test_the_mood_with_words_around_it(core):  # noqa: F811
    core.evening.save("dull, very quiet")
    assert core.say("3 id say and I'm not going to sleep now") and len(core.evening.rows()) == 1 and core.evening.rows()[0]["value"] == 3
    assert not GOODNIGHT.search("I'm not going to sleep now") and GOODNIGHT.search("going to sleep now")


def test_an_exercise_really_goes_into_the_split(core):  # noqa: F811
    core.gym.save({"monday": {"name": "Upper", "do": [["Hammer Curl", "1 × 10–15"]]}, "thursday": {"name": "Pull", "do": [["Shrugs", "2 × 10–15"], ["Lat-Focused Row", "2 × 8–12"]]}, "friday": {"name": "Arms + Forearms", "do": []}})
    assert core.say("Add shrugs on pull day from next time") == "Shrugs is already on Thursday, Pull: 2 × 10–15."
    assert "Face pulls, 3 × 12–15" in core.say("add face pulls 3x12-15 to pull day") and core.gym.split["thursday"]["do"][-1] == ["Face pulls", "3 × 12–15"]
    assert "Off Thursday" in core.say("remove shrugs from pull day") and "Shrugs" not in str(core.gym.split["thursday"])
    assert "instead of" in core.say("replace lat focused row with cable row on thursday") and "isn't on" in core.say("remove squats from pull day")
    assert core.gym.change("add milk to my shopping list") == "" and core.gym.change("add ravi to the group") == ""


def test_true_answers_instead_of_inventions(core):  # noqa: F811
    assert core.say("Okay what are waiting for me?") == "Nothing is waiting for you, all clear 💜"
    core.planner.add("Call Asha", start="23:25")
    core.reminders.text = lambda: "Your reminders:\n- 11:25 PM: Call Asha\n- 11:40 PM: Tea"
    assert (told := core.say("what is waiting for me?")).count("Call Asha") == 1 and "Tea" in told
    assert "SETUP.md" in core.say("Can you tell me how do I connect my Google Calendar here?") and core._truth("add an event to my calendar") == ""
    assert named("https://www.youtube.com/results?search_query=x", NS(urls=set(), said="")) and not named("https://evil.example/?q=x", NS(urls=set(), said="yes do that"))


def test_an_unwritten_answer_does_not_replace_another(core):  # noqa: F811
    core.memory.add_message("voice", "owner", "assistant", "Hidden.")
    core.cut("owner", "I can't actually peek at your screen")
    assert core.memory.history("owner", 1)[-1]["content"] == "Hidden."
    core.cut("owner", "One second. Hidden")
    assert CUT in core.memory.history("owner", 1)[-1]["content"]


def test_words_that_need_a_deed():
    for text in ("Opening Claude now.", "Let me open Claude for you now.", "Got it, I'll type whatever you say into Claude."):
        assert DOING.match(text)
    for text in ("Playing cricket is fun.", "Opening hours are 9 to 5.", "I'm good, you?"):
        assert not DOING.match(text)


# -- contacts ------------------------------------------------------------------------
def test_contacts(core, monkeypatch):  # noqa: F811
    assert core.say("Ravi's number is 98765 43210") == "Saved: Ravi, +91 9876543210." and "Amma" in core.say("save contact amma 9123456780")
    assert core.say("what's ravi's number?") == "Ravi, +91 9876543210." and core.say("call my amma") == "Tap to call Amma: +919123456780"
    assert "don't have Sana's number" in core.say("call Sana") and "ravi@x.com" in core.say("ravi's email is ravi@x.com") and "9876543210" in core.say("show my contacts")
    sent = []

    async def direct(c, text, channel, file=""):
        sent.append(text)
        return "sent"
    from shadow import courier
    monkeypatch.setattr(courier, "direct", direct)
    assert core.say("message ravi that I'm late") == "sent" and core.say("send happy birthday to amma") == "sent"
    assert sent == ["message Ravi on whatsapp saying I'm late", "message Amma on whatsapp saying happy birthday"]
    assert core.say("delete contact ravi").startswith("Deleted") and len(core.contacts.all()) == 1
    for text in ("call me shadow", "call it a day", "tell me a joke", "what's my number"):
        assert asyncio.run(core.contacts.direct(text, "telegram")) == ""


# -- typing by voice --------------------------------------------------------------------
class Keys:
    def __init__(self):
        self.window, self.out, self.secret = (7, "notepad", "Untitled - Notepad"), [], False

    def front(self):
        return self.window

    def focus(self):
        return NS(secret=self.secret)

    def write(self, text):
        self.out.append(text)

    def press(self, *codes):
        self.out.append(codes)


def test_voice_typing(core):  # noqa: F811
    keys = core.hands = Keys()
    say = lambda text: asyncio.run(core.handle(text, "voice", "voice"))
    assert "Notepad" in say("start typing") and say("Hello there, new line how are you?") == "" and keys.out == ["Hello there", (0x10, 0x0D), "how are you? "]
    keys.out.clear()
    assert say("scratch that") == "" and keys.out == [(0x08,)] * 25
    assert say("open Chrome") == "" and keys.out[-1] == "open Chrome "
    assert say("stop typing") == "Stopped typing." and not core.dictation.on
    say("start typing")
    keys.window = (9, "chrome", "Other")
    keys.out.clear()
    assert "switched" in say("secret words") and not keys.out


@pytest.mark.parametrize("window", [(1, "claude", "Claude"), (1, "powershell", "x"), (1, "chrome", "HDFC NetBanking - Google Chrome"), (1, "chrome", "SHADOW"), (0, "", "")])
def test_voice_typing_stays_out_of_some_windows(core, window):  # noqa: F811
    core.hands = Keys()
    core.hands.window = window
    asyncio.run(core.handle("start typing what I say", "voice", "voice"))
    assert not core.dictation.on
    core.hands.window, core.hands.secret = (7, "chrome", "Login"), True
    assert "password" in asyncio.run(core.dictation.start()) and not core.dictation.on


# -- copied texts ---------------------------------------------------------------------
def test_copied_texts_but_no_passwords(core):  # noqa: F811
    clips, back = core.clips, []
    core.courier = NS(clipboard=NS(put_text=back.append))
    assert clips.add("first text") and clips.add("https://example.com/Page1?x=2") and clips.add("second text")
    for bad in ("Tr0ub4dor&3", "482913", "sk-abcdefghijklmnopqrstuvwxyz0123456789ABCDEF", "4111 1111 1111 1111"):
        assert not clips.add(bad)
    assert core.say("what did i copy").split("\n")[1] == "1. second text" and core.say("copy number 3").startswith("Copied") and back == ["first text"]
    assert "first text" not in str(core.memory.history("owner", 20)) and core.say("clear my clipboard history") and not clips.kept


# -- files by their contents --------------------------------------------------------------
def test_a_file_by_what_is_in_it(core, tmp_path):  # noqa: F811
    assert "may not look in any folder" in core.say("find the file about photosynthesis")
    assert "PIN" in core.say("allow the folder documents") and core.settings.get("authorised_folders") == []
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "bio.txt").write_text("Chapter 2\nPhotosynthesis turns light into sugar in the leaf.", "utf-8")
    (docs / "other.md").write_text("Nothing here", "utf-8")
    (docs / "run.py").write_text("light = 'sugar'", "utf-8")
    core.settings.set("authorised_folders", [str(docs)])
    told = core.say("find the file that mentions photosynthesis")
    assert told.startswith("1. bio.txt") and "turns light" in told and "2. " not in told
    assert "No file mentions" in core.say("which pdf talks about dinosaurs")
    core.say("search inside my files for light sugar")
    n = next(i for i, p in enumerate(core.finder.found[1], 1) if p.endswith("run.py"))
    assert "could run something" in core.say(f"open number {n}")
    assert handy.rate("a b", "quantum physics") == (0, "")


# -- a voice from a video ------------------------------------------------------------------
@pytest.mark.parametrize("likeness,text,heard", [(.09, "ये उसकी आईडी है, मैं उसकी मम्मी चाहे।", False), (.25, "How are you today?", True), (.12, "Open Chrome.", True)])
def test_a_clearly_other_voice_gets_no_answer_without_an_order(monkeypatch, likeness, text, heard):
    import numpy as np

    from shadow import voice as V
    from shadow.core import Core

    class Gateway:
        async def transcribe(self, *_, **__):
            return {"text": text}
    fake = NS(settings=NS(get=lambda k, d=None: d), gateway=Gateway(), emit=lambda *a: None, spawn=lambda c: c.close(), principal="owner", cut=lambda *a: None, is_order=Core.is_order, can_ask_phone=lambda: False)
    v, answered = V.Voice(fake), []

    async def answer(said, principal, *_):
        answered.append(principal)
        return "answered"
    monkeypatch.setattr(type(v), "wanted", property(lambda self: True))
    monkeypatch.setattr(v, "_who", lambda *_: (setattr(v, "likeness", likeness), False)[1])
    v._answer, v._sure = answer, -1e9
    asyncio.run(v.turn(np.full(16000, .2, np.float32)))
    assert bool(answered) == heard


def test_a_doubtful_voice_is_asked_again_and_glued_words_are_an_order(monkeypatch):
    import numpy as np

    from shadow import voice as V
    from shadow.core import Core
    assert mend("OpenClaude.") == "Open Claude." and mend("OpenAI is a company") == "OpenAI is a company"
    said, answered, spoken = [""], [], []

    class Gateway:
        async def transcribe(self, *_, **__):
            return {"text": said[0]}
    fake = NS(settings=NS(get=lambda k, d=None: d), gateway=Gateway(), emit=lambda *a: None, spawn=lambda c: c.close(), principal="owner", cut=lambda *a: None, is_order=Core.is_order, can_ask_phone=lambda: False)
    v = V.Voice(fake)

    async def answer(text, principal, *_):
        answered.append((text, principal))
        return "answered"

    async def speak(text, *_, **__):
        spoken.append(text)
    monkeypatch.setattr(type(v), "wanted", property(lambda self: True))
    v._answer, v.speak = answer, speak

    def hear(text, likeness, later=False):
        said[0] = text
        v._who = lambda *_: (setattr(v, "likeness", likeness), False)[1]
        asyncio.run(v.turn(np.full(16000, .2, np.float32), later=later))
    hear("OpenClaude.", .32)
    assert not answered and "once more" in spoken[0]  # a friend reached 0.36: nothing is done for "a little like them"
    v._unsure = -1e9
    hear("It is not there", .36, True)
    assert not answered and len(spoken) == 2
    hear("Read my messages", .36)
    assert answered == [("Read my messages", "guest")] and len(spoken) == 2  # nothing private, and she does not ask again and again
    v._unsure = -1e9
    hear("How are you today?", .36)
    assert len(spoken) == 3 and len(answered) == 1
    v._unsure = -1e9
    hear("How are you today?", .25)
    assert len(spoken) == 3 and answered[-1][1] == "guest"


def test_adding_the_voice_again_opens_its_page(core):  # noqa: F811
    for text in ("let me re add my voice to her", "add my voice again", "can you learn my voice again", "Re-add my voice", "enroll my voice"):
        core.panel = (0, "")
        assert "ten short sentences" in core.say(text) and core.panel[1] == "Voice", text
    from shadow.core import VOICE_ADD
    for text in ("add my voice note to the journal", "record my workout", "is my voice saved?", "delete my voice"):
        assert not VOICE_ADD.fullmatch(text)


def test_two_spoiled_phrases_do_not_cost_the_enrolment():
    import numpy as np

    from shadow.owner import PHRASES, Owner
    kept, rng = {}, np.random.default_rng(3)
    base = rng.normal(size=64)
    vec = lambda noise: (v := base + rng.normal(size=64) * noise) / np.linalg.norm(v)
    o = Owner(NS(set=kept.__setitem__, get=kept.get), __import__("pathlib").Path("."))
    o.embed = lambda v, rate=16000: v
    assert len(PHRASES) == 10
    strange = [(-1) ** n * np.roll(base, 7 + n) / np.linalg.norm(base) for n in range(3)]
    assert o.enrol([vec(.4) for _ in range(8)] + strange[:2])["agreement"] > .7
    with pytest.raises(ValueError):
        o.enrol([vec(.4) for _ in range(7)] + strange)


# -- the talk at 23:12 ----------------------------------------------------------------------
STAGE = "*The neon ring behind her dims from a sharp, aggressive purple to a calm, soft glow.*\n\nGood. I'm back to normal."


def test_stage_directions_are_neither_said_nor_shown():
    from shadow.security import Unmark, unmark
    assert unmark(STAGE) == "Good. I'm back to normal." and unmark("*smiles* Hey you.") == "Hey you."
    for keep in ("**Bold** words for her", "* a point for her\n* another", "2 * 3 * 4 = 24", "That is *really* good."):
        out = []
        feed = Unmark(out.append)
        for c in keep:
            feed(c)
        feed.flush()
        assert unmark(keep) == keep == "".join(out)
    for size in (1, 7, 400):
        out = []
        feed = Unmark(out.append)
        for i in range(0, len(STAGE), size):
            feed(STAGE[i:i + size])
        feed.flush()
        assert "".join(out).strip() == "Good. I'm back to normal."


def test_no_human_day_and_what_boredom_sounds_like():
    from shadow.core import BORED, HUMAN
    assert HUMAN.search("I was at the gym today, but it closed early, so I just finished my lat focused rows and am ready to head home.")
    for text in ("You finished your rows today, nice.", "I was thinking about the gym plan.", "Are you heading home?"):
        assert not HUMAN.search(text)
    for text in ("Bored.", "Okay, I'm bored.", "Tell something, I'm bored.", "I mean, you tell something, I'll listen.", "Talk with me, no?"):
        assert BORED.search(text)
    for text in ("tell me something about black holes", "that film was boring", "the board meeting"):
        assert not BORED.search(text)


def test_noise_is_not_an_answer():
    from shadow.voice import HUM, NOISE
    for text in ("Grazie a tutti.", "C-C-C-C-F-I-N-G-A-L-U-T-E.", "Gracias.", "Subtitles by the Amara.org community"):
        assert NOISE.match(text)
    for text in ("K-A-B-I-R", "Thank you.", "Merci means thanks", "open Chrome", "x-ray", "Danke is German"):
        assert not NOISE.match(text)
    assert HUM.match("Mm-hmm.") and not HUM.match("Hmm, okay open it")


def test_when_bored_she_is_told_to_tell_something(core):  # noqa: F811
    core.replies = ["Octopuses have three hearts. Which one would you break?"]
    core.say("Okay, I'm bored.")
    assert "they want YOU to carry this" in core.asked[0]


# -- a friend, not a help desk --------------------------------------------------------------
def test_help_desk_sentences_are_taken_out():
    from shadow.friend import Plainly, human
    pairs = {"Welcome back! Let me know when you're ready.": "Welcome back!", "Got you, no shake. Anything else you need?": "Got you, no shake.", "Tough day. Want me to run anything for you? You were quiet.": "Tough day.You were quiet.",
             "Logged it 💪 Let me know if you want to add more. 🚀": "Logged it 💪", "I'm right here. What's on your mind?": "I'm right here.", "What's on your mind?": "What's on your mind?", "Let me know the weight.": "Let me know the weight.", "I'm here in the kitchen.": "I'm here in the kitchen."}
    squeeze = lambda t: "".join(t.split())
    for text, want in pairs.items():
        assert squeeze(human(text)) == squeeze(want), text
        for size in (1, 5, 200):  # the words arrive in pieces
            out = []
            feed = Plainly(out.append)
            for i in range(0, len(text), size):
                feed(text[i:i + size])
            feed.flush()
            assert squeeze("".join(out)).rstrip("🚀") == squeeze(want), (text, size)
    assert human("What's on your mind?", False) == ""


def test_small_talk_gets_the_friend_and_work_the_rules(core):  # noqa: F811
    seen = []

    async def chat(messages, *a, **k):
        seen.append(messages)
        return {"role": "assistant", "content": "Okay that one hurt. Anything else you need?"}
    core.gateway.chat = chat
    core.memory.add_message("telegram", "owner", "user", "hey")
    core.memory.add_message("telegram", "owner", "assistant", "What's on your mind?")
    assert core.say("I'm so worn out, that was really good though") == "Okay that one hurt."
    system, said = seen[0][0]["content"], " ".join(str(m["content"]) for m in seen[0][1:])
    assert "best friend" in system and "SHADOW Core" not in system and "What's on your mind" not in said
    core.say("yaar neend nahi aa rahi")
    assert "Hinglish" in seen[-1][-1]["content"]
    seen.clear()
    core.say("rename the file report to final")
    assert "SHADOW Core" in seen[0][0]["content"]


def test_a_day_alone_is_answered_not_scored(core):  # noqa: F811
    core.db.kv_set("journal", {"day": core.evening.day(), "at": time.time()})
    core.replies = ["Boring and alone, that's a rough combo. Come, sit with me."]
    assert "sit with me" in core.say("Umm day was dull ig cause it was very quiet") and "very quiet" in core.evening.rows()[0]["title"]
    assert "close friend" in core.asked[0] and core.aside == ""


def test_misses_at_the_end_of_the_talk(core):  # noqa: F811
    from shadow.interview import START
    from shadow.orders import CLOSE_SELF
    from shadow.voice import QUIET
    assert core.songs.parse("let's play Truth or Dare") is None and core.songs.parse("Okay, come on, let's play Truth or Dare, okay?") is None and core.songs.parse("play a game with me") is None
    assert core.songs.parse("play the truth or dare song") and core.songs.parse("play kesariya")
    assert QUIET.match("stop stop stop.") and CLOSE_SELF.fullmatch("Close yourself. Close.") and START.fullmatch("take an interview for me") and not START.fullmatch("take notes for my interview")


def test_casual_talk_asks_the_warm_model_first(core, monkeypatch):  # noqa: F811
    import inspect

    from shadow.core import CASUAL
    from shadow.gateway import Gateway
    seen = []

    async def chat(messages, *a, **k):
        seen.append(k.get("prefer"))
        return {"role": "assistant", "content": "Ha, no way."}
    core.gateway.chat = chat
    core.say("my cat stole a sock")
    core.say("rename the file report to final")
    assert seen[0] == CASUAL and not seen[1] and "prefer" in inspect.signature(Gateway.chat).parameters


def test_two_alarms_of_the_same_moment_are_two(ticking, monkeypatch):
    c = ticking.clock

    async def go():
        with monkeypatch.context() as m:
            m.setattr(clock.time, "time", lambda now=time.time(): now)
            c.answer("wake me up at 7 am")
            c.answer("set an alarm for 6 am for gym")
        assert c.answer("cancel the gym alarm") == "Alarm cancelled." and len(c.rows()) == 1
        c.cancel()
    asyncio.run(go())


def test_a_remark_after_an_order(core):  # noqa: F811
    assert plain("Close Chrome. I didn't get anything.") == "Close Chrome" and plain("Open Chrome. It is late.") == "Open Chrome"
    for text in ("Close Chrome. Open Notepad.", "I like it. It is nice.", "Close call today. I nearly fell?"):
        assert plain(text) == text
    from shadow.orders import _site
    assert _site("YouTube") and not _site("notepad")
