"""What she says and does about herself: restarting, and an honest check instead of a promise to repair her own code."""
from __future__ import annotations

import datetime as dt
import re
import subprocess
import time
from zoneinfo import ZoneInfo

_YOU = r"(?:yourself|urself|your ?self|your (?:own )?(?:code|bugs?|errors?|problems?|issues?|flaws?))"
RESTART = re.compile(r"(?i)^\W*(?:(?:hey |ok(?:ay)? )?shadow\W+)?(?:please |pls |can you |could you |just )*(?:restart|reboot|relaunch) (?:yourself|urself|shadow|your ?self)(?: (?:please|pls|now|once|rn))*\W*$")
REPAIR = re.compile(rf"(?i)\b(?:fix|repair|debug|upgrade|improve|update)\b.{{0,40}}\b{_YOU}|\b(?:errors?|bugs?|updates?|upgrades?)\b.{{0,50}}\b(?:in (?:you|yourself|urself))\b|\b(?:check|scan|diagnose|test)\b {_YOU}")
NOT_ME = re.compile(r"(?i)\b(windows|laptop|chrome|resume|project|app|file|assignment|essay)\b")

# Waits until the old copy is really gone, then lets Windows start her like at sign-in.
AGAIN = "for($i=0;$i -lt 60 -and (Get-ScheduledTask SHADOW).State -eq 'Running';$i++){Start-Sleep -Milliseconds 500}; Start-ScheduledTask SHADOW"


def installed() -> bool:
    return subprocess.run(["schtasks", "/query", "/tn", "SHADOW"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=10).returncode == 0


def again() -> None:
    subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", AGAIN], creationflags=subprocess.CREATE_NO_WINDOW,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def check(core) -> list[str]:
    """What is really wrong right now, as far as she can see it herself."""
    found, now, g = [], time.time(), core.gateway
    if not core.online:
        found.append("there is no internet")
    if error := getattr(core.voice, "error", ""):
        found.append(f"my microphone: {error}")
    if core.telegram and getattr(core.telegram, "state", "") not in ("connected", "off", "") and core.auth.devices():
        found.append("Telegram is not connected")
    for pid, provider in g.providers.items():
        if (health := g.health.get(pid)) and health.limited > now and f"provider.{pid}" in g._vault.names():
            found.append(f"{provider.name} is at its free limit until about {dt.datetime.fromtimestamp(health.limited, ZoneInfo(core.settings.get('timezone'))):%I:%M %p}, so I use another AI")
    return found


def direct(core, text: str) -> str:
    if RESTART.fullmatch(text):
        if not getattr(core, "restart", None):
            return "I can't restart myself right now."
        return "Okay, restarting. Give me about twenty seconds." if core.restart() else "I can't restart myself, because the start-up entry in Windows is missing. Run the installer once."
    if len(text) < 260 and REPAIR.search(text) and not NOT_ME.search(text):
        found = check(core)
        return ("I can't change my own code, so I won't promise that. Claude can do that with you. "
                + ("What I can see right now: " + "; ".join(found) + "." if found else "I just checked what I can: internet, microphone, Telegram and my AIs are all working.")
                + " If I act strange, say \"restart yourself\".")
    return ""
