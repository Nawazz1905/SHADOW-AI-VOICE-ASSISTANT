"""Mistakes from the chats of 28 and 29 December: research that was done and denied, orders by voice and phone, and models that never answered."""
import asyncio
import time
from types import SimpleNamespace as NS

import pytest

from shadow import gateway, jobs, orders, tools_pc, watchtime, work
from shadow.core import plain
from shadow.voice import HUM, SHUSH, THANKS, mend
from test_clock_and_handy import core  # noqa: F401
from test_core import make  # noqa: F401

FIRST = "Listen, I need your help kind of a thing. I want like the Roblox videos which are getting famous right now, right? So I want you to do some, a little bit of research where how I can do the videos for free of cost. So while I'll be back, do that research for me, okay?"
SLOWLY = "I'm back to room. So you do like, you don't hurry up the things. Do a proper research. I want it by tomorrow morning. Okay. Does it work?"
EVERY = "Find each and every possible way. Do the every research like really good way. Search reddit, ChatGPT, use Claude, anything you want. I'm giving you complete permissions. But don't just mess up anything. I want the proper plan by tomorrow morning. Is that work?"


def say(core, text, channel="voice"):  # noqa: F811
    return asyncio.run(core.handle(text, channel, "voice" if channel == "voice" else "chat"))


def brain(core, *answers):  # noqa: F811
    asked, left = [], list(answers)

    async def chat(messages, tools=None, **k):
        asked.append(messages)
        return {"role": "assistant", "content": left.pop(0) if left else "Sure thing, friend."}
    core.gateway.chat = chat
    return asked


@pytest.mark.parametrize("text", [FIRST, SLOWLY, EVERY, "research the best laptops under 60000", "can you do some research on solar panels?", "do a deep research about AWS certificates"])
def test_an_order_to_research(text):
    assert work.START.fullmatch(text) and not work.NOT_START.search(text)


@pytest.mark.parametrize("text", ["did you do the research?", "I asked you to do a research work, right?", "What's the update on the research work I gave?", "don't do any research", "why do people do research", "how do I start research", "I didn't do my homework"])
def test_no_order_to_research(text):
    assert not work.START.fullmatch(text) or work.NOT_START.search(text)


@pytest.mark.parametrize("text", ["What's the update on the research work I gave?", "What is the update on the work I assigned you?", "I asked you to do a research work, right?", "Yes, I am in that research.", "Can you show me a quick update about the work I gave?",
                                  "You said like the Roblox videos research thing I asked you to do, right?", "is the research done?", "what did you find in the research"])
def test_questions_about_the_work(text):
    assert work.ABOUT_IT.fullmatch(text)


@pytest.mark.parametrize("text", ["how is work going", "I gave my exam today", "what's the update on my assignment", "show me the time", "my work is done for today", "how was the thing"])
def test_other_talk_is_not_about_the_work(text):
    assert not work.ABOUT_IT.fullmatch(text)


@pytest.mark.parametrize("text", ["Approx time required.", "Approximately how much time do you require to do all these things?", "Now just give me the summary, tell me where you have got it.", "Okay, cool. Show me the work which you are doing. I want to see it too.", "any update?", "Why did you do, I asked you to do it, right?", "is it done?"])
def test_loose_words_count_only_while_it_is_hot(core, text):  # noqa: F811
    assert work.LOOSE.fullmatch(text)
    assert asyncio.run(work.direct(core, text, "voice")) == ""
    core.tasks.create("Roblox videos", "research", "Roblox videos", source="voice")
    assert "ago" in asyncio.run(work.direct(core, text, "voice"))


def test_a_finished_research_is_never_denied(core):  # noqa: F811
    brain(core, "Record with OBS and cut it in CapCut, both are free. The story has seven beats. Post it on three sites.")
    say(core, FIRST)
    row = core.work.tasks()[0]
    assert row["agent"] == "research" and row["source"] == "voice" and "Roblox" in row["detail"] and "really start" not in row["detail"]
    assert "I started 1 minute ago" in say(core, "What's the update on the research work I gave?")
    core.tasks.update(row["id"], status="done", result="# Plan\n\nRecord with OBS Studio and cut it in CapCut, both are free to use for this.", tainted=1)
    for text in ("What is the update on the work I assigned you?", "I asked you to do a research work, right?", "Now just give me the summary, tell me where you have got it."):
        told = say(core, text)
        assert told.startswith("It's done, since") and "CapCut" in told
    assert "# Plan" in say(core, "what is the update on the research?", "telegram")
    about = core._about()
    assert "never deny it" in about and "finished" in about and "Roblox" not in about.split("Work in the background")[1]


def test_research_twice_is_one(core):  # noqa: F811
    say(core, FIRST)
    assert "already on that" in say(core, FIRST) and len(core.work.tasks()) == 1


def test_a_proper_one_is_a_mission_about_the_same_topic(core, monkeypatch):  # noqa: F811
    begun = []
    monkeypatch.setattr(core.missions, "begin", lambda goal, at_once=False: begun.append((goal, at_once)) or "Mission accepted.")
    assert "What exactly" in say(core, SLOWLY)
    say(core, FIRST)
    assert say(core, SLOWLY) == "Mission accepted." and "Roblox" in begun[-1][0] and begun[-1][1] is False
    assert say(core, EVERY) == "Mission accepted." and "Roblox" in begun[-1][0]
    say(core, "do a deep research about AWS certificates")
    assert "AWS" in begun[-1][0] and begun[-1][1] is True


def test_nothing_running_is_said(core):  # noqa: F811
    assert "Nothing is running" in say(core, "what's the update on the research?")


def test_the_laptop_has_to_stay_on(core):  # noqa: F811
    asked = brain(core)
    say(core, "Okay, so should I just keep my laptop on or should I shut it down?")
    assert asked
    core.tasks.create("x", "research", "x", source="voice")
    for text in ("Okay, so should I just keep my laptop on or should I shut it down?", "So like if I shut down the laptop, how will you get the internet connection and the access?", "Okay cool, I'm turning off the laptop, you just do it okay?"):
        assert say(core, text).startswith("Keep it on")
    assert not work.LAPTOP.search("shut down the laptop")


@pytest.mark.parametrize("claim", ["Still digging through the free tools and clipping tricks. Give me a few more minutes to pull it together.", "I'm digging into all the free editors right now.", "Give me twenty minutes. I'll have the whole thing mapped out.",
                                   "I'll dig into that right now.", "Take my time, got it. Tomorrow morning you'll have the whole breakdown.", "Grab your headphones while I pull the pieces together.", "You can shut it down, I'll handle everything from here."])
def test_progress_is_not_invented(core, claim):  # noqa: F811
    assert work.CLAIMS.search(claim)
    brain(core, claim, claim)
    assert "not working on anything" in say(core, "hmm nice one", "telegram")
    brain(core, claim, "I like that.")
    assert say(core, "hmm nice two", "telegram") == "I like that."


@pytest.mark.parametrize("text", ["I'm good, just hanging out in here.", "Give me your best guess.", "I still think you're wrong.", "Are you digging it?", "That was a deep one."])
def test_plain_talk_is_no_claim(text):
    assert not work.CLAIMS.search(text)


def test_the_same_answer_is_not_sent_twice(core):  # noqa: F811
    line = "Cloud? Big corporate data centers calling your name then, that suits you."
    brain(core, line, line, "Good, I like the plan.")
    assert say(core, "clouds are pretty", "telegram") == line and say(core, "Okii", "telegram") == "Good, I like the plan."


@pytest.mark.parametrize("said,want", [("The fuck is this? Close the tab.", "Close the tab."), ("What the fuck is this? Close the tab", "Close the tab"), ("Good now close claude", "close claude"), ("close the fucking tab", "close the tab"), ("what the hell is this", "what the hell is this")])
def test_orders_with_words_around_them(said, want):
    assert plain(said) == want


def test_two_orders_from_the_phone(core):  # noqa: F811
    assert core._together("Close chrome and then ss") == ["Close chrome", "ss"] and core._together("Close chrome and send ss") == ["Close chrome", "ss"]
    assert core._together("close everything just open yourself") == ["close everything", "open yourself"]
    assert core._together("Close everything tab opened and open yourself") == ["Close everything tab opened", "open yourself"]
    assert core._together("I love music and ss") == [] and core._together("just open yourself") == []


def test_close_everything_leaves_claude_and_terminals(core, monkeypatch):  # noqa: F811
    open_ = {1: ("Inbox - Google Chrome", "chrome.exe"), 2: ("Claude", "claude.exe"), 3: ("SHADOW", "chrome.exe"), 4: ("Windows PowerShell", "powershell.exe"), 5: ("todo - Notepad", "notepad.exe"), 6: ("Program Manager", "explorer.exe")}
    monkeypatch.setattr(tools_pc, "_windows", lambda: [(h, t) for h, (t, _) in open_.items()])
    monkeypatch.setattr(tools_pc, "_program", lambda h: open_[h][1])
    core.engine.tools["close_window"].fn = lambda a, ctx: [open_.pop(h) for h, (t, _) in list(open_.items()) if t == a["name"]] and "Closed 1 window."
    told = say(core, "close everything", "telegram")
    assert told.startswith("Closed 2 windows.") and "Claude" in told and set(open_) == {2, 3, 4, 6}
    assert "Only" in say(core, "close all the windows", "telegram")
    assert not orders.CLOSE_ALL.fullmatch("close everything except chrome") and not orders.CLOSE_ALL.fullmatch("close all the best deals")


def test_claude_is_never_closed(core):  # noqa: F811
    from shadow.actions import Context
    out = asyncio.run(core.engine.request("close_window", {"name": "claude"}, Context("core", "owner", "telegram", said="close claude")))
    assert out.status != "done" and "never closed" in out.text


def test_first_one_is_the_first_result(core, monkeypatch):  # noqa: F811
    opened, asked = [], []

    async def find(words):
        asked.append(words)
        return [("aaaaaaaaaaa", "Mimi | Official Trailer"), ("bbbbbbbbbbb", "Mimi song")]

    async def start(url, title, volume, ctx):
        opened.append(url[-11:])
        return f"Playing {title}."
    monkeypatch.setattr(watchtime, "find", find)
    monkeypatch.setattr(core.songs, "_start", start)
    assert "Which one" in say(core, "play the first one.")
    core.engine.tools["open_website"].fn = lambda a, ctx: "Opened."
    say(core, "search mimi trailer on youtube")
    assert "Official Trailer" in say(core, "play the first one.") and opened == ["aaaaaaaaaaa"] and asked[-1] == "mimi trailer"
    say(core, "open the second video")
    assert opened[-1] == "bbbbbbbbbbb"
    say(core, "play the trailer of Andhadhun")
    assert asked[-1] == "Andhadhun official trailer"
    core.memory.add_message("voice", "owner", "assistant", "How about “Mimi” in Hindi, sweet and quirky.")
    say(core, "Cate, Mimi, right? Play the trailer of that movie.")
    assert asked[-1] == "Mimi official trailer"


def test_the_topic_comes_without_the_chatter(core):  # noqa: F811
    topic = core.work.topic(FIRST)
    assert topic.startswith("I want like the Roblox videos") and "need your help" not in topic and "do that research for me" not in topic


@pytest.mark.parametrize("heard,want", [("Close Crom,", "Close Chrome,"), ("Cluscrum.", "Close Chrome."), ("Codemoning.", "Good morning."), ("close the crumb tray", "close the crumb tray")])
def test_misheard(heard, want):
    assert mend(heard) == want


@pytest.mark.parametrize("text,quiet", [("Can you please shut the fuck up for a while?", True), ("I ask you to shut up, not thank you.", True), ("shut up", True), ("don't shut up", False), ("shut down the laptop", False), ("shut up and play some music", False), ("he told me to shut up", False)])
def test_shut_up_means_silence(text, quiet):
    assert bool(SHUSH.match(text)) == quiet


def test_a_comma_at_the_end_does_not_matter(core):  # noqa: F811
    core.engine.tools["close_window"].fn = lambda a, ctx: "Closed 1 window."
    assert say(core, "Close Chrome,") == "Closed 1 window."


def test_noises_and_thanks():
    assert HUM.match("Ugh! Ugh!") and not HUM.match("ugh, I'm tired") and THANKS.match("Thank you.") and not THANKS.match("thank you for the song")


def test_vitamins_are_the_multivitamins(core):  # noqa: F811
    core.board.add("supplement", "Creatine")
    core.board.add("supplement", "Multivitamins")
    assert "multivitamins" in say(core, "And listen, listen, I completed 3 litres of water and I took my vitamins and I also took creatine. Update this in yesterday's thing.")
    assert not core.board._means("I had vitamin c", "Multivitamins")


def test_show_event_calendar_with_words_before(core):  # noqa: F811
    assert core._wants_panel("okay, now show event calendar") == "Calendar" and core._wants_panel("now open settings") == "System"


def test_a_film_is_no_question_about_the_screen(core):  # noqa: F811
    assert not core._means_screen("Chor Nikal Ke Baag Hai is a movie, it's not a web series that I can watch episodes.")
    assert core._means_screen("what is this error") and core._means_screen("ye error kya hai")


def test_a_made_up_address_is_not_opened(core):  # noqa: F811
    from shadow.actions import Context
    out = asyncio.run(core.engine.request("open_website", {"url": "https://example.com/summary.pdf"}, Context("core", "owner", "voice", said="just give me the summary")))
    assert out.status not in ("done", "waiting") and "made up" in out.text


@pytest.mark.parametrize("text,field", [("I want jobs in the cloud field.", "cloud"), ("find me data science internships", "data science"), ("find cyber security jobs", "cyber security"), ("find me some jobs", ""), ("find jobs for me", ""), ("I want a job", ""), ("find remote jobs", "")])
def test_jobs_in_a_field(core, text, field):  # noqa: F811
    asked = []

    async def run(asked_=True):
        asked.append(core.radar.field)
        return "No new openings."
    core.radar.run = run
    brain(core)
    say(core, text, "telegram")
    assert (asked[0] if asked else "") == field and (core.radar.fields() == [field] if field else not core.radar.fields())


def test_a_model_that_only_says_wait_is_left(monkeypatch):
    class Lines:
        def __init__(self, lines):
            self.lines = lines

        async def __aiter__(self):
            for wait, line in self.lines:
                await asyncio.sleep(wait)
                yield line
    word = b'data: {"choices":[{"delta":{"content":"hi"},"finish_reason":"stop"}]}\n'
    slow = NS(content=Lines([(.1, b": OPENROUTER PROCESSING\n")] * 10 + [(0, word)]))
    begun = time.monotonic()
    with pytest.raises(TimeoutError):
        asyncio.run(gateway.Gateway._stream(slow, None, .2))
    assert time.monotonic() - begun < .8
    assert asyncio.run(gateway.Gateway._stream(NS(content=Lines([(.1, b": x\n"), (0, word)])), None, .2))["choices"][0]["message"]["content"] == "hi"
    assert jobs.FIELD
