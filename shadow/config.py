"""Paths and user settings. Settings are plain JSON and never hold secrets."""
from __future__ import annotations

import copy
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    path = Path(os.environ.get("SHADOW_DATA") or ROOT / "data")
    path.mkdir(parents=True, exist_ok=True)
    return path


DEFAULTS: dict[str, Any] = {
    "port": 8765,
    "browser": "chrome",  # used for everything SHADOW opens; changes only when the owner asks
    "authorised_folders": [],
    "texts_first": True,  # she writes first now and then, at most three times a day
    "check_ins": True,  # she may ask how something went, once a day at most
    "output_folder": "",  # empty: a SHADOW folder in the owner's Documents, or in the home folder if OneDrive copies Documents
    "timezone": "Asia/Kolkata",
    "morning_briefing": "09:30",
    "evening_report": "21:00",
    "quiet_hours": ["23:00", "07:30"],
    "approval_ttl_minutes": 240,
    "approval_reminder_minutes": 17,
    "providers": {},
    "paused_agents": [],
    "voice": {"wake_enabled": False, "muted": True, "danger_mode": False},
    "webcam_enabled": False,
    "popups_to_phone": True,  # dialog windows that appear while the owner is away
    "eyes_enabled": False,  # the camera stays on to notice the owner; needs webcam_enabled
    "eyes_away_minutes": 5,
    "telegram_details": False,  # False: messages there name no private details until you ask for them
    "retention_days": 0,  # 0 keeps conversations until you delete them
    "location_enabled": False,
    "owner_name": "",  # what she calls the owner when they say her name
    "city": "",  # for the weather in the briefing; only the owner sets it
    "commute": [],  # [from, to] for the traffic link in the briefing
    "routines": {
        "career": {"enabled": False, "time": "08:30", "goal": "Find up to five new, realistic internships or jobs that match my stored profile. Save each with save_job, with link and deadline, and explain the fit and missing skills briefly."},
        "youtube": {"enabled": False, "time": "17:00", "goal": "Check channel performance and past lessons in memory, choose one well-sourced topic, produce one original Short, check it, fix any problem, and publish it only if the check passes."},
        "security": {"enabled": False, "time": "13:00", "goal": "Review Defender, firewall and startup entries. Report only real problems and the evidence."},
    },
    "limits": {"max_tasks": 2, "min_free_mb": 600, "resume_free_mb": 900},
}


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


class Settings:
    """Atomic JSON settings with recovery from a corrupted file."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or data_dir() / "settings.json"
        self._lock = threading.RLock()
        self.recovered = False
        self._data = self._load()

    def _load(self) -> dict:
        backup = self.path.with_suffix(".bak")
        for candidate in (self.path, backup):
            if not candidate.exists():
                continue
            try:
                loaded = json.loads(candidate.read_text("utf-8"))
                if not isinstance(loaded, dict):
                    raise ValueError("settings must be an object")
            except (ValueError, OSError):
                self.recovered = True
                if candidate == self.path:
                    # Keep the damaged file so nothing is lost silently.
                    candidate.replace(self.path.with_name(f"settings.corrupt-{int(time.time())}.json"))
                continue
            return _merge(DEFAULTS, loaded)
        return copy.deepcopy(DEFAULTS)

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            node: Any = self._data
            for part in key.split("."):
                if not isinstance(node, dict) or part not in node:
                    return default
                node = node[part]
            return copy.deepcopy(node)

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            node = self._data
            *parents, last = key.split(".")
            for part in parents:
                node = node.setdefault(part, {})
            node[last] = value
            self._save()

    def all(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._data)

    def _save(self) -> None:
        text = json.dumps(self._data, indent=2)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(text, "utf-8")
        if self.path.exists():
            os.replace(self.path, self.path.with_suffix(".bak"))
        os.replace(tmp, self.path)
