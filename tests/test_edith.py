import asyncio

import pytest

from shadow import edith, tools_pc, vision
from shadow.actions import Context, Risk
from test_core import make  # noqa: F401


@pytest.fixture
def core(make, monkeypatch, tmp_path):  # noqa: F811
    core = make()
    core.told = []

    async def notify(text, *a, **k):
        core.told.append(text)
    core.notify = notify
    monkeypatch.setattr(edith, "downloads", lambda: tmp_path)
    core.folder = tmp_path

    def look():
        rows = core.watcher.all()
        core.db.kv_set("watches", [{**r, "next": 0} for r in rows])
        asyncio.run(core.watcher.check())
    core.look = look
    return core


def test_a_finished_download_is_told_once(core):
    part = core.folder / "film.mkv.crdownload"
    part.write_text("x")
    assert "tell you when 1 download" in asyncio.run(core.handle("tell me when the download is done", "telegram"))
    core.look()
    assert not core.told
    part.unlink()
    core.look()
    core.look()
    assert core.told == ["Your download is finished ✅"] and not core.watcher.all()


@pytest.fixture
def screen(core, monkeypatch):
    """A stand-in screen and a stand-in for the AI that looks at it."""
    from PIL import Image
    core.answers, core.shade = [], [0]

    async def ask(core_, picture, question, agent, **k):
        core.question = question
        return core.answers.pop(0)
    shot = lambda *a: Image.new("RGB", (640, 360), (core.shade[0],) * 3)
    monkeypatch.setattr(vision, "ask", ask)
    monkeypatch.setattr(edith.ImageGrab, "grab", shot)
    monkeypatch.setattr(tools_pc, "window_picture", lambda name: shot())
    monkeypatch.setattr(tools_pc, "_windows", lambda: [])
    core.hands.front, core.hands.name, core.hands.text = lambda: (0, "", ""), lambda handle: "chrome", lambda handle: "Uploading file 4 of 30, please wait"
    return core


START = '{"subject":"the photo upload","window":"","finished_when":"all files show a tick","state":"RUNNING","unclear":""}'


def test_anything_on_the_screen_can_be_waited_for(screen):
    core = screen
    core.answers = [START, "WORKING. 3 of 9 files are up.", "WAITING. It asks whether to replace a file.", "DONE. All files show a tick."]
    assert "watching the photo upload" in asyncio.run(core.handle("Batao khtm hone pe", "telegram")) and "Batao khtm hone pe" in core.question
    core.look()
    assert len(core.answers) == 3  # nothing has come to rest yet, so no AI was asked
    core.look()
    assert not core.told and len(core.answers) == 2
    core.look()
    assert len(core.answers) == 2  # the same picture is not asked about twice
    core.shade[0] = 90
    core.look()
    core.look()
    assert "needs you: It asks whether" in core.told[0] and core.watcher.all()
    core.shade[0] = 200
    core.look()
    core.look()
    assert "All files show a tick" in core.told[1] and not core.watcher.all()


def test_she_asks_back_and_does_not_watch_what_is_done(screen):
    core = screen
    core.answers = ['{"subject":"","unclear":"Which upload do you mean?"}', START.replace("RUNNING", "DONE")]
    assert asyncio.run(core.handle("tell me when it is done", "telegram")) == "Which upload do you mean?"
    assert "already looks finished" in asyncio.run(core.handle("tell me when it is done", "telegram")) and not core.watcher.all()


def test_how_far_it_is_is_looked_at_now(screen):
    core = screen
    core.answers = [START, "WORKING. 5 of 9 files are up.", "DONE. All there."]
    asyncio.run(core.handle("let me know when the upload completes", "telegram"))
    assert "still going. 5 of 9" in asyncio.run(core.handle("Is it completed?", "telegram"))
    assert "Yes, it's finished" in asyncio.run(core.handle("ho gaya kya", "telegram")) and not core.watcher.all()


def test_waiting_ends_by_itself_by_order_and_in_lockdown(core):
    core.watcher.add("screen", "x")
    core.db.kv_set("watches", [{**core.watcher.all()[0], "start": 0, "next": 0}])
    asyncio.run(core.watcher.check())
    assert "stopped waiting" in core.told[0] and not core.watcher.all()
    core.watcher.add("screen", "y")
    assert "Stopped waiting for 1" in core.watcher.stop() and not core.watcher.all()
    core.watcher.add("screen", "z")
    core.db.kv_set("watches", [{**core.watcher.all()[0], "next": 0}])
    core.lockdown("test")
    asyncio.run(core.watcher.check())
    assert core.watcher.all()[0]["next"] == 0


def test_what_runs_freely_and_what_asks(core):
    rule = lambda tool, args, **k: core.engine.decide(core.engine.tools[tool], args, Context(**{"agent": "core", "channel": "telegram", "said": "x", **k}))
    assert rule("power", {"do": "lock"}) is Risk.LOW and all(rule("power", {"do": d}) is Risk.ASK for d in ("sleep", "shutdown", "restart"))
    assert rule("media", {"do": "next"}) is Risk.LOW and rule("theme", {"mode": "dark"}) is Risk.LOW
    assert rule("read_clipboard", {}, said="explain what I copied", tainted=True) is Risk.READ and rule("read_clipboard", {}) is Risk.ASK and rule("read_clipboard", {}, said="what I copied", channel="schedule") is Risk.ASK
    page = {"kind": "page", "what": "in stock", "url": "https://evil.example.com/?q=secret"}
    assert rule("tell_me_when", page, tainted=True) is Risk.ASK and rule("tell_me_when", {"kind": "screen", "what": "x"}, channel="schedule") is Risk.ASK


def test_media_words_press_the_key(core):
    seen = []
    core.engine.tools["media"].fn = lambda a, ctx: seen.append(a["do"]) or "ok"
    for text in ("pause the video", "next song please", "previous track"):
        asyncio.run(core.handle(text, "telegram"))
    assert seen == ["pause", "next", "previous"]


def test_power_and_theme_words_act(core):
    seen = []
    for tool in ("power", "theme", "stop_waiting"):
        core.engine.tools[tool].fn = lambda a, ctx: seen.append(a) or "ok"
    for text in ("lock my laptop", "laptop lock kar do", "put my laptop in dark mode", "stop waiting for claude"):
        assert asyncio.run(core.handle(text, "telegram")) == "ok", text
    assert len(seen) == 4 and "need your yes" in asyncio.run(core.handle("shut down the laptop", "voice")) and len(seen) == 4  # maybe somebody else's voice
    assert asyncio.run(core.handle("shut down the laptop", "telegram")) == "ok" and len(seen) == 5  # an own order needs no second yes


def test_busy_picture_ais_do_not_cancel_the_waiting(screen, monkeypatch):
    from shadow.gateway import NoProvider
    core, replies = screen, [START, "WORKING. File 4 of 30.", "DONE. All 30 files are up."]
    monkeypatch.setattr(tools_pc.ctypes.windll.user32, "IsWindow", lambda handle: 1)

    async def busy(*a, **k):
        raise NoProvider("busy", 0)

    async def chat(messages, tools=None, **k):
        if not replies:
            raise NoProvider("busy", 0)
        assert "file 4 of 30" in messages[1]["content"] and "picture" not in messages[0]["content"]
        return {"content": replies.pop(0)}
    monkeypatch.setattr(vision, "ask", busy)
    monkeypatch.setattr(core.gateway, "chat", chat)
    core.hands.front = lambda: (7, "chrome", "Upload")
    assert "watching the photo upload" in asyncio.run(core.watcher.begin("tell me when it is done"))
    row = {**core.watcher.all()[0], "handle": 7}
    assert asyncio.run(core.watcher._look(row))[0] == "WORKING" and asyncio.run(core.watcher._look(row))[0] == "DONE"
    core.watcher.stop()
    assert "first look comes a bit later" in asyncio.run(core.watcher.begin("tell me when it is done")) and core.watcher.all()[0]["handle"] == 7
