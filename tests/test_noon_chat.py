"""Bugs from the chats of 25 December 2026 at noon, with the sentences as they were heard."""
import asyncio
import json
import time
from types import SimpleNamespace as NS

import pytest

from shadow import clock, handy
from shadow.core import KNOW_ME, SAVE_IT, SAYS_DONE
from shadow.memory import Memory
from shadow.orders import _send
from shadow.voice import mend
from test_clock_and_handy import Keys, core  # noqa: F401
from test_core import make  # noqa: F401


def said(core, text):  # noqa: F811
    core.memory.add_message("voice", "owner", "user", text, True)


def test_what_lasts_and_what_was_only_that_day():
    lasting = [("Birthday", "Born on 4 March 2001."), ("Favourite food", "Biryani is his favourite food."), ("Religion", "Visits the temple with family on Sundays."),
               ("Workout schedule", "Monday - upper body; Tuesday - lower body"), ("Protein shake", "Kabir does not drink protein shakes."), ("Owner Name", "Owner's name is Kabir."), ("Workout music preference", "Only Hindi and Telugu")]
    passing = [("Planned activity", "Bath on 25 December 2026"), ("Mute", "Sound is muted."), ("Current whereabouts", "On a walk, will be back soon."), ("Breakfast", "Eating five eggs for breakfast."),
               ("Sleep time", "Slept around 3 AM"), ("College mode", "College mode is currently off."), ("Skipped exercise", "Lat pullover was skipped")]
    assert [t for t, c in lasting if not Memory.lasting({"title": t, "content": c})] == []
    assert [t for t, c in passing if Memory.lasting({"title": t, "content": c})] == []


def test_she_knows_who_they_are_and_what_she_did(core):  # noqa: F811
    core.memory.remember("Birthday", "Born on 4 March 2001.")
    core.memory.remember("Mute", "Sound is muted.")
    core.db.run("INSERT INTO actions(id,idem_key,description,agent,tool,args,args_hash,risk,status,created) VALUES('a1','k','d','core','open_website',?,'h','low','done',?)", json.dumps({"url": "https://chatgpt.com/x?q=private"}), time.time())
    about = core._about()
    sure, passing = about.split("Passing things")
    assert "4 March 2001" in sure and "muted" not in sure and "muted" in passing
    assert "open website chatgpt.com" in about and "private" not in about and "chatgpt.com" in core._really_did()
    assert core.say("You did open ChatGPT.").startswith("Yeah, I opened ChatGPT at") and core._truth("Did you open Chrome?") == ""
    core.db.run("UPDATE actions SET status='failed'")
    assert "didn't work" in core._truth("did you open chatgpt")


def test_something_wrong_is_no_longer_known(core):  # noqa: F811
    core.memory.remember("Interest", "Football")
    assert core.memory.outdated("interest") and not core.memory.outdated("interest")
    assert not [m for m in core.memory.list() if m["title"] == "Interest"]


def test_save_it_means_what_was_said_before(core):  # noqa: F811
    done = []

    async def request(tool, args, ctx, **k):
        done.append((tool, args))
        return NS(status="done", text="Opened.", action_id="")
    core.engine.request = request
    said(core, "My birthday is on March 4, 2001.")
    told = core.say("save it. And open Chrome and open ChatGPT.")
    assert "4 March" in told and [r["name"] for r in core.life.dates()] == ["My"] and done
    said(core, "I'm allergic to peanuts")
    assert core.say("save it").startswith("Saved") and any("peanuts" in m["content"] for m in core.memory.list())
    before = core.db.one("SELECT count(*) AS n FROM memories")["n"]
    said(core, "open Chrome")
    assert asyncio.run(core._save_it("voice")) == "" and core.db.one("SELECT count(*) AS n FROM memories")["n"] == before


def test_save_it_logs_nothing_twice(core):  # noqa: F811
    core.say("I smoked one cigarette")
    n = core.db.one("SELECT count(*) AS n FROM counts")["n"]
    asyncio.run(core._save_it("voice"))
    assert core.db.one("SELECT count(*) AS n FROM counts")["n"] == n


@pytest.mark.parametrize("text", ["What details do you know about me?", "what do you know about me", "When is my birthday?", "who am I", "what's my favourite food"])
def test_questions_about_them(text):
    assert KNOW_ME.search(text)


def test_other_questions_are_not():
    for text in ("what do you know about cricket", "do you know this song", "what do you want", "do you know me too well lol", "remind me what you know"):
        assert not KNOW_ME.search(text), text
    assert SAVE_IT.fullmatch("Yes, save it.") and not SAVE_IT.fullmatch("save this song to my playlist")


def test_claims_without_a_deed():
    for text in ("Okay, deleted.", "Got it, fixed now.", "Saved.", "Okay, deleted it. What next?"):
        assert SAYS_DONE.search(text), text
    for text in ("I haven't deleted anything.", "That saved my life honestly.", "You fixed it yourself, right?", "It is not saved yet."):
        assert not SAYS_DONE.search(text), text


def test_pages_by_name_and_the_time(core):  # noqa: F811
    assert core._wants_panel("open clock here") and core._wants_panel("okay, event calendar") == core._wants_panel("open event calendar")
    assert core._wants_panel("the calendar was full") is None
    assert clock.TIME.fullmatch("I asked what time is it?")


def test_names_as_they_are_heard(core):  # noqa: F811
    assert mend("open ChildGBT") == "open ChatGPT" and mend("send it to chatgptt.") == "send it to ChatGPT."
    assert mend("Minimize the Cloud tab.") == "Minimize Claude tab." and mend("upload it to the cloud drive") == "upload it to the cloud drive"


def test_typing_into_chatgpt(core):  # noqa: F811
    keys = core.hands = Keys()
    keys.window = (7, "chrome", "ChatGPT - Google Chrome")
    say = lambda text: asyncio.run(core.handle(text, "voice", "voice"))
    core.courier = None
    assert "ChatGPT" in say("type whatever I ask?") or core.dictation.on
    assert core.dictation.on
    say("So I want a brief introduction about Kabeer.")
    assert keys.out[-1] == "So I want a brief introduction about Kabeer. "
    assert say("It's not Ka'Bir, it's Kabir, K-A-B-I-R") == "Fixed, Kabir." and keys.out[-1] == "So I want a brief introduction about Kabir. "
    keys.out.clear()
    assert say("delete this") == "Cleared. Go on." and keys.out == [(0x11, 0x41), (0x08,)]
    say("hello")
    assert say("send it").startswith("Sent") and keys.out[-1] == (0x0D,)


def test_only_an_ai_gets_things_sent_or_cleared_by_voice(core):  # noqa: F811
    keys = core.hands = Keys()
    say = lambda text: asyncio.run(core.handle(text, "voice", "voice"))
    say("start typing")
    keys.out.clear()
    say("send it")
    say("delete this")
    assert keys.out == ["send it ", "delete this "]  # typed like any words: no Enter, nothing cleared


def test_their_own_words_go_to_chatgpt_but_a_models_do_not():
    ctx = NS(said="ask chatgpt who is Kabir", channel="voice")
    assert _send({"app": "chatgpt", "to": "", "text": "who is Kabir"}, ctx)
    assert not _send({"app": "chatgpt", "to": "", "text": "something a model wrote"}, ctx)
    assert not _send({"app": "whatsapp", "to": "Ravi", "text": "hi"}, NS(said="send hi to Ravi on whatsapp", channel="voice"))


def test_full_screen_on_the_bare_desktop_means_her(core):  # noqa: F811
    from shadow import orders
    shown, asked = [], []
    core.hands = NS(front=lambda: (5, "explorer", "Program Manager"))
    core.show_window = lambda: shown.append(1)

    async def request(tool, args, ctx, **k):
        asked.append(args)
        return NS(status="done", text="ok", action_id="")
    core.engine.request = request
    told = asyncio.run(orders.windows(core, "Full screen mode.", "voice"))
    assert shown and asked[0]["title"] == "SHADOW" and "Program Manager" not in told


def test_minimize_a_tab_is_its_window_and_still_open_tries_again(core):  # noqa: F811
    from shadow import orders
    asked = []

    async def request(tool, args, ctx, **k):
        asked.append((tool, args.get("title") or args.get("name")))
        return NS(status="done", text="ok", action_id="")
    core.engine.request = request
    assert asyncio.run(orders.windows(core, "Minimize Claude tab.", "voice")) and asked == [("resize_window", "Claude")]
    said(core, "Minimize Claude tab.")
    assert asyncio.run(orders.windows(core, "It's still open.", "voice")).startswith("Trying again") and len(asked) == 2
