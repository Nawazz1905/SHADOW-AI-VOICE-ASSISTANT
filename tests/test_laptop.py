"""The laptop's own switches. Nothing here touches the real screen, sound, radios or power: stand-ins note what would happen."""
import asyncio
import time

import pytest

from shadow import laptop, tools_pc, winaudio
from shadow.actions import Context, Risk
from test_core import make  # noqa: F401


@pytest.fixture
def core(make, monkeypatch):  # noqa: F811
    core = make()
    core.did, core.sound, core.light, core.radio = [], {"id": "x", "volume": 0.5, "muted": False}, [30], {"Bluetooth": "Off", "WiFi": "On"}

    def speakers(volume=None, mute=None):
        if volume is not None:
            core.sound["volume"] = min(1, max(0, volume))
        if mute is not None:
            core.sound["muted"] = mute
        return dict(core.sound)

    async def powershell(script, timeout=30, env_args=None):
        if env_args and "level" in env_args:
            core.light[0] = int(env_args["level"])
        return str(core.light[0])

    async def radios(kinds="", to=""):
        core.radio.update({k: to for k in kinds.split(",") if to})
        return dict(core.radio)

    async def run_process(args, **k):
        core.did.append(args)
        return 0, ""
    async def chat(messages, *a, **k):
        raise AssertionError("no AI is needed for this")
    monkeypatch.setattr(core.gateway, "chat", chat)
    monkeypatch.setattr(winaudio, "speakers", speakers)
    monkeypatch.setattr(tools_pc, "powershell", powershell)
    monkeypatch.setattr(tools_pc, "run_process", run_process)
    monkeypatch.setattr(laptop, "radios", radios)
    monkeypatch.setattr(laptop, "power_mode", lambda new="": core.did.append(new) or new or "balanced")
    monkeypatch.setattr(laptop, "screen_off", lambda *a: core.did.append("screen off"))
    monkeypatch.setattr(laptop, "screen_on", lambda: core.did.append("screen on"))
    monkeypatch.setattr(laptop, "suspend", lambda: core.did.append("sleep"))
    return core


def say(core, text, channel="telegram"):
    return asyncio.run(core.handle(text, channel))


@pytest.mark.parametrize("text", ["turn off the screen", "screen off kar do", "shut down screen", "Shadow, screen band karo please", "switch the display off"])
def test_the_screen_goes_off_and_never_the_laptop(core, text):
    assert "only the screen" in say(core, text)
    time.sleep(0.05)
    assert core.did == ["screen off"]


@pytest.mark.parametrize("text", ["don't turn off the screen", "why is my screen off", "what does airplane mode do", "is wifi on", "I want to shut down my old account", "gaming mode", "performance"])
def test_talk_about_a_switch_is_not_an_order(text):
    assert laptop.order(text) is None


def test_levels_are_exact_and_reported_as_they_are(core):
    assert say(core, "volume 30") == "Volume is at 30%" and say(core, "volume up by 5") == "Volume is at 35%"
    assert say(core, "mute") == "Sound is off." and core.sound["muted"]
    assert say(core, "mute") == "Sound is off." and core.sound["muted"]  # saying it twice does not switch it on again
    assert say(core, "unmute") == "Sound is on." and not core.sound["muted"]
    assert say(core, "brightness 60%") == "Brightness is at 60%" and say(core, "brightness kam karo") == "Brightness is at 40%"
    say(core, "set brightness to 0")
    assert core.light[0] == 5  # never black


def test_modes_and_radios(core):
    assert "best performance" in say(core, "switch to performance mode") and "efficiency" in say(core, "battery saver mode") and core.did == ["performance", "efficiency"]
    assert say(core, "bluetooth on karo") == "Bluetooth is on." and core.radio["Bluetooth"] == "On"
    assert "Battery" in say(core, "battery kitni hai")


def test_wifi_comes_back_after_an_order_from_the_phone(core, monkeypatch):
    monkeypatch.setattr(core, "_reachable", lambda: asyncio.sleep(0, True))
    assert "back on after 10 minutes" in say(core, "turn off wifi")
    assert core.db.kv_get("wifi_back") > time.time() + 500
    core.radio["WiFi"] = "Off"
    asyncio.run(laptop.bring_wifi_back(core))
    assert core.radio["WiFi"] == "Off"
    core.db.kv_set("wifi_back", time.time() - 1)
    asyncio.run(laptop.bring_wifi_back(core))
    assert core.radio["WiFi"] == "On" and not core.db.kv_get("wifi_back")
    say(core, "turn off wifi", "desktop")
    assert not core.db.kv_get("wifi_back")  # at the laptop it stays off as ordered


def test_what_asks_first(core):
    rule = lambda tool, args, **k: core.engine.decide(core.engine.tools[tool], args, Context(**{"agent": "core", "channel": "desktop", "said": "x", **k}))
    assert rule("laptop_setting", {"what": "wifi", "to": "off"}, said="summarise this page", tainted=True) is Risk.ASK
    assert rule("laptop_setting", {"what": "wifi", "to": "off"}, said="turn off wifi") is Risk.LOW and rule("laptop_setting", {"what": "screen", "to": "off"}) is Risk.LOW
    assert all(rule("power", {"do": d}) is Risk.ASK for d in ("sleep", "hibernate", "signout", "shutdown", "restart"))


def test_shutdown_can_wait_and_timeouts_are_set(core):
    async def go(tool, args):
        return await core.engine.tools[tool].fn(args, Context("core", "owner", "desktop"))
    assert "in 30 minutes" in asyncio.run(go("power", {"do": "shutdown", "minutes": 30})) and core.did[-1] == ["shutdown", "/s", "/t", "1800"]
    assert asyncio.run(go("power", {"do": "sleep"})) == "Sleeping" and core.did[-1] == "sleep"
    assert "after 10 minutes" in asyncio.run(go("laptop_setting", {"what": "screen_timeout", "to": "10"})) and "monitor-timeout-dc" in core.did[-1][2]
    assert "never goes to sleep" in asyncio.run(go("laptop_setting", {"what": "sleep_timeout", "to": "never"}))
    assert laptop.order("shut down my laptop in 2 hours") == ("power", {"do": "shutdown", "minutes": 120})
