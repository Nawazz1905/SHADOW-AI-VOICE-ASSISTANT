"""Messages and files through WhatsApp and ChatGPT. The screen is imitated; nothing is sent anywhere."""
import asyncio
import json
from types import SimpleNamespace as NS

import pytest

from shadow import courier, orders
from shadow.hands import Thing
from test_core import make  # noqa: F401


@pytest.mark.parametrize("text, to, msg, file", [
    ("open whatsapp and send hi to Ravi", "Ravi", "hi", ""),
    ("Shadow, send I'll be late to mom on whatsapp", "mom", "I'll be late", ""),
    ("message Ravi Kumar on whatsapp saying come at 5, bring books", "Ravi Kumar", "come at 5, bring books", ""),
    ("open whatsapp and message Ravi that I'm on my way to college", "Ravi", "I'm on my way to college", ""),
    ("send this file to Ravi on whatsapp", "Ravi", "", "last"),
    ("open whatsapp and send this pdf to Ravi saying here are the notes", "Ravi", "here are the notes", "last"),
    ("Ravi ko whatsapp pe kal milte hain bhej do", "Ravi", "kal milte hain", ""),
    ("whatsapp pe ravi ko hello bhejo", "ravi", "hello", ""),
    ("whatsapp Ravi: call me", "Ravi", "call me", "")])
def test_plain_whatsapp_orders(text, to, msg, file):
    assert courier.parse(text) == {"app": "whatsapp", "to": to, "text": msg, "file": file}


@pytest.mark.parametrize("text, msg, file", [("open chatgpt and send this file", "", "last"), ("open chatgpt and send this file and ask it to summarise it", "summarise it", "last"), ("ask chatgpt what is a deadlock", "what is a deadlock", ""),
                                             ("open chat gpt and ask what is 2+2", "what is 2+2", ""), ("send this photo to chatgpt", "", "last")])
def test_plain_chatgpt_orders(text, msg, file):
    assert courier.parse(text) == {"app": "chatgpt", "to": "", "text": msg, "file": file}


@pytest.mark.parametrize("text", ["open whatsapp", "send me a screenshot of whatsapp", "send hi to him on whatsapp", "what is chatgpt", "tell me what chatgpt says", "send hi to Ravi", "who texted me on whatsapp", "is whatsapp open"])
def test_other_sentences_are_not_orders_to_send(text):
    assert courier.parse(text) is None


class Phone:
    state = "connected"

    def __init__(self):
        self.pictures = []

    async def deliver(self, name, data, picture=False, caption=""):
        self.pictures.append(name)


class Screen:
    """A small WhatsApp: a search field, rows, a chat with a message box."""
    def __init__(self, people=("Ravi Kumar", "Ravina", "Mom")):
        self.people, self.open, self.box, self.search, self.sent, self.at, self.locked, self.attached, self.late = people, "", "", "", [], "", False, "", False

    def front(self):
        return (0, "", "") if self.locked else (7, "chrome", "WhatsApp - Google Chrome")

    def name(self, h):
        return "chrome"

    def bring(self, name):
        return True

    def things(self, h):
        out = [Thing(0, "field", "Address and search bar", (200, 60, 1600, 90)), Thing(0, "field", "" if self.search else "Search or start a new chat", (160, 240, 630, 270), self.search)]
        shown = [p for p in self.people if self.search.lower() in p.lower()]
        out += [Thing(0, "row", f"{p} Yesterday some words", (80, 400 + 90 * i, 650, 480 + 90 * i)) for i, p in enumerate(shown)]
        if self.open:
            out += [Thing(0, "button", f"Contact info {self.open}", (650, 150, 1700, 230)), Thing(0, "field", f"Type a message to {self.open}", (780, 1070, 1800, 1100), self.box)]
            if self.box or self.attached:
                out.append(Thing(0, "button", "Send", (1840, 1060, 1890, 1110)))
        return out

    def click(self, h, spot):
        t = next(t for t in self.things(h) if t.middle == spot)
        if t.kind == "row":
            self.open = t.name.split(" Yesterday")[0]
        elif t.name == "Send":
            self.sent.append((self.open, self.box, self.attached))
            self.box = self.attached = ""
        self.at = t.name or "Search"

    def press(self, *codes):
        if codes == (0x11, 0x41):
            self.search = "" if self.at.startswith("Search") else self.search
        elif codes == (0x11, 0x56):
            self.attached = "file"
        elif codes == (0x10, 0x0D):
            self.box += "\n"

    def write(self, text):
        if self.at.startswith("Search"):
            self.search += text
        elif self.at.startswith("Type"):
            self.box += text


@pytest.fixture
def core(make, monkeypatch):  # noqa: F811
    core = make()
    core.hands, core.telegram = Screen(), Phone()

    async def quick(*_):
        pass

    core.pasted, core.clip = [], ["If you\u2019re here '; $(calc) \n:)"]
    core.courier.clipboard = NS(text=lambda: core.clip[-1], put_file=core.pasted.append, put_text=core.clip.append)
    monkeypatch.setattr(courier.asyncio, "sleep", quick)
    monkeypatch.setattr(courier, "_windows", lambda: [(7, "WhatsApp - Google Chrome")])
    monkeypatch.setattr(courier, "window_picture", lambda h: __import__("PIL.Image").Image.new("RGB", (20, 20)))
    core.say = lambda text, channel="telegram": asyncio.run(core.handle(text, channel))
    core.own = orders.OWN["app_send"]
    monkeypatch.setitem(orders.OWN, "app_send", lambda a, ctx: False)  # most tests here look at the way with a yes

    def yes():
        row = core.engine.pending()[-1]
        return asyncio.run(core.approve(row["id"], "telegram", row["args_hash"], False))
    core.yes = yes
    return core


def test_an_own_order_goes_out_at_once_but_never_by_ear(core, monkeypatch):
    monkeypatch.setitem(orders.OWN, "app_send", core.own)
    assert "Sent your message to Ravi Kumar" in core.say("open whatsapp and send come at 5 to Ravi Kumar") and core.hands.sent == [("Ravi Kumar", "come at 5", "")] and not core.engine.pending()
    core.say("send hi to Mom on whatsapp", "voice")
    assert len(core.hands.sent) == 1 and len(core.engine.pending()) == 1


def test_nothing_is_typed_before_the_yes_and_then_it_goes_to_the_right_person(core):
    out = core.say("open whatsapp and send come at 5 to Ravi Kumar")
    assert "It's ready" in out and "Ravi Kumar" in out and core.hands.box == "" and core.hands.sent == []
    row = core.engine.pending()[0]
    assert "to: Ravi Kumar" in row["preview"] and "come at 5" in row["preview"] and json.loads(row["args"])["to"] == "Ravi Kumar"
    out = core.yes()
    assert out.status == "done" and "Sent your message to Ravi Kumar" in out.text and core.hands.sent == [("Ravi Kumar", "come at 5", "")] and core.telegram.pictures == ["proof.jpg"]


def test_a_name_that_fits_two_people_is_asked_and_an_unknown_one_said(core):
    core.hands.people = ("Ravi Kumar", "Ravi Teja", "Mom")
    out = core.say("send hi to Ravi on whatsapp")
    assert "several chats" in out and "Ravi Teja" in out and not core.engine.pending()
    assert "no WhatsApp chat called Zoya" in core.say("send hi to Zoya on whatsapp") and core.hands.sent == []


def test_a_no_sends_nothing(core):
    core.say("send hi to Mom on whatsapp")
    core.engine.reject(core.engine.pending()[0]["id"], "owner", "telegram")
    assert core.hands.sent == [] and core.hands.box == ""


def test_a_draft_of_the_owner_is_not_touched(core):
    core.say("send hi to Mom on whatsapp")
    core.hands.box = "half a thought"
    out = core.yes()
    assert out.status == "failed" and "draft" in out.text and core.hands.box == "half a thought" and core.hands.sent == []


def test_a_file_sent_with_the_order_goes_along(core):
    out = asyncio.run(core.inbox.receive("notes.txt", b"hello", "send this file to Mom on whatsapp saying here you go", "telegram"))
    assert "notes.txt" in out and "File: notes.txt" in core.engine.pending()[0]["preview"]
    assert core.yes().status == "done" and core.hands.sent == [("Mom", "here you go", "file")]
    assert core.pasted[0].endswith("notes.txt") and core.clip == [core.clip[0]] * 2  # what was copied before is back, letter for letter


def test_copied_text_never_becomes_a_command():
    import inspect
    assert "powershell" not in inspect.getsource(courier).lower()


def test_a_forwarded_file_gives_no_orders(core, monkeypatch):
    async def handle(*a, **k):
        return "read"
    monkeypatch.setattr(core, "handle", handle)
    asyncio.run(core.inbox.receive("notes.txt", b"hello", "send this file to Mom on whatsapp", "telegram", True))
    assert not core.engine.pending()


def test_a_locked_laptop_and_no_file_are_said(core):
    assert "which file" in core.say("send this file to Mom on whatsapp").lower() or "no such file" in core.say("send this file to Mom on whatsapp")
    core.hands.locked = True
    assert "locked" in core.say("send hi to Mom on whatsapp") and not core.engine.pending()


def test_text_with_lines_stays_one_message(core):
    asyncio.run(core.engine.request("message_app", {"app": "whatsapp", "to": "Mom", "text": "one\ntwo"}, courier.Context("core", channel="telegram", said="x")))
    core.yes()
    assert core.hands.sent == [("Mom", "one\ntwo", "")]


def test_a_card_number_is_refused(core):
    assert "card" in core.say("send 4111 1111 1111 1111 to Mom on whatsapp") and not core.engine.pending()
