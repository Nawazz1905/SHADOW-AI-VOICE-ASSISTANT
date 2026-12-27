"""Pop-ups on the phone: what is sent, what is never touched, and that only the tapped button is pressed."""
import asyncio
from types import SimpleNamespace

import pytest

from shadow import popups
from shadow.hands import Thing
from test_core import make  # noqa: F401


@pytest.fixture
def core(make):  # noqa: F811
    core = make()
    core.offers, core.clicks, core.idle = [], [], 600
    core.windows = {7: {"program": "setup", "title": "Save changes?", "things": [("text", "Do you want to save the file?"), ("button", "Save"), ("button", "Don't save"), ("button", "Close")]}}

    async def offer(text, rows, image=None):
        core.offers.append((text, rows, image))
    core.telegram = SimpleNamespace(state="connected", offer=offer)
    core.auth.devices = lambda: [{"id": "tg:1"}]
    core.settings.set("telegram_details", True)

    def click(handle, spot):
        core.clicks.append((handle, spot))
        core.windows.pop(handle)
    core.hands = SimpleNamespace(name=lambda h: core.windows[h]["program"], click=click,
                                 things=lambda h: [Thing(0, k, n, (i * 10, 0, i * 10 + 8, 8), "", k == "secret") for i, (k, n) in enumerate(core.windows[h]["things"])])
    core.popups.screen = SimpleNamespace(idle=lambda: core.idle, dialogs=lambda: list(core.windows), about=lambda h: core.windows[h]["title"], picture=lambda h: b"png", raise_it=lambda h: True)
    core.scan = lambda away=0: asyncio.run(core.popups.scan(away))
    core.tap = lambda n: asyncio.run(core.popups.press(*core.offers[-1][1][n][0]["callback_data"].split(":")[1:]))
    return core


def test_a_popup_is_sent_with_its_buttons_and_only_the_tapped_one_is_pressed(core):
    assert core.scan() == 1
    text, rows, image = core.offers[0]
    assert "Do you want to save" in text and image == b"png" and [r[0]["text"] for r in rows] == ["Save", "Don't save", "Leave it"]
    assert core.tap(1) == 'Pressed "Don\'t save". The pop-up is gone.' and core.clicks == [(7, (24, 4))]
    assert "expired" in core.tap(1) and len(core.clicks) == 1


def test_only_while_away_only_once_and_not_what_flashes_up(core):
    core.idle = 10
    assert core.scan(120) == 0
    core.idle = 600
    assert core.scan(120) == 0  # it has just appeared
    core.popups._first[7] -= 5
    assert core.scan(120) == 1 and core.scan(120) == 0


def test_a_changed_or_closed_popup_is_not_pressed(core):
    core.scan()
    core.windows[7]["things"][0] = ("text", "Delete everything?")
    assert "changed" in core.tap(0)
    core.scan()
    core.windows.clear()
    assert "already gone" in core.tap(0) and core.clicks == []


@pytest.mark.parametrize("program, title, extra", [
    ("claude", "Permission", ("text", "Allow this?")), ("helper", "Claude", ("text", "Allow this?")), ("consent", "User Account Control", ("text", "x")), ("setup", "Windows Security", ("text", "x")),
    ("app", "Hello", ("text", "Do you want to allow this app to make changes to your device?")), ("app", "Sign in", ("secret", "Password")), ("app", "Pay", ("text", "Credit card will be charged")),
    ("powershell", "Run?", ("text", "x")), ("explorer", "Save as", ("field", "File name")), ("app", "Alert", ("text", "Your firewall blocked this"))])
def test_these_are_never_sent_or_pressed(core, program, title, extra):
    core.windows[7] = {"program": program, "title": title, "things": [extra, ("button", "Yes"), ("button", "No")]}
    assert core.scan() == 0 and core.offers == []


def test_leave_it_lock_and_guest(core):
    core.scan()
    assert "leaving" in core.tap(2) and core.clicks == []
    core.principal = "guest"
    assert core.scan() == 0


def test_the_owner_can_ask_and_switch_it_off(core):
    say = lambda t: asyncio.run(core.handle(t, "telegram"))
    assert "Sent it to your phone" in say("any pop-ups?")
    assert "no more" in say("stop sending pop-ups") and core.settings.get("popups_to_phone") is False and "while you're away" in say("turn on pop-ups to my phone")


def test_let_me_know_if_anything_pops_up_really_watches(core, monkeypatch):
    from shadow import tools_pc
    core.windows[9] = {"program": "claude", "title": "Claude", "things": []}
    monkeypatch.setattr(tools_pc, "_windows", lambda: [(9, "Claude")])
    core.settings.set("popups_to_phone", False)
    out = asyncio.run(core.handle("I'm going on a walk lemme know if anything's needed. And I gave a few tasks to claude if anything pops on screen and needs me lemme know I'll approve", "telegram"))
    assert "watching Claude too" in out and "stay yours" in out and core.settings.get("popups_to_phone") and [r["handle"] for r in core.watcher.all()] == [9]
    assert "already watching" in asyncio.run(core.handle("Gave another task lemme know when it needs me", "telegram")) and len(core.watcher.all()) == 1
    core.telegram.state = "off"
    assert "can't promise" in asyncio.run(core.handle("tell me if anything pops up", "desktop"))


@pytest.mark.parametrize("text", ["let me know if you need anything", "what is a pop-up", "tell me when you need my approval", "remind me when it is needed"])
def test_other_sentences_do_not_start_watching(text):
    from shadow.core import NEEDS_ME
    assert not NEEDS_ME.search(text)
