import pytest

from shadow.actions import ActionEngine
from shadow.audit import Audit
from shadow.config import Settings
from shadow.db import Database


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SHADOW_DATA", str(tmp_path / "data"))
    from types import SimpleNamespace
    settings, db = Settings(), Database()
    audit = Audit(db)
    yield SimpleNamespace(settings=settings, db=db, audit=audit, engine=ActionEngine(db, audit, settings), tmp=tmp_path)
    db.close()


@pytest.fixture(autouse=True)
def the_real_sound_stays_as_it_is(monkeypatch):
    from shadow import winaudio
    monkeypatch.setattr(winaudio, "speakers", lambda volume=None, mute=None: {"id": "test", "volume": 0.5 if volume is None else volume, "muted": bool(mute)})


@pytest.fixture(autouse=True)
def no_real_window_is_moved(monkeypatch):
    from shadow import tools_pc
    for name in ("show_new", "show_app", "browser_to_front"):
        monkeypatch.setattr(tools_pc, name, lambda *a, **k: True)


@pytest.fixture(autouse=True)
def no_real_browser_tab_is_opened(monkeypatch):
    """A test once opened Gmail in the owner's own Chrome."""
    import subprocess
    real = subprocess.Popen

    class Popen(real):
        def __init__(self, args, *a, **k):
            if isinstance(args, (list, tuple)) and any(str(x).lower().startswith(("http://", "https://")) for x in args):
                raise OSError("no browser in tests")
            super().__init__(args, *a, **k)
    monkeypatch.setattr(subprocess, "Popen", Popen)


@pytest.fixture(autouse=True)
def no_job_site_is_asked(monkeypatch):
    from shadow import jobs

    async def offline(self, web, url, params):
        raise OSError("no internet in tests")
    monkeypatch.setattr(jobs.Radar, "_json", offline)
    from shadow import boards

    async def none(asked):
        return []

    async def unknown(url):
        return None
    monkeypatch.real_boards = (boards.found, boards.still_open)
    monkeypatch.setattr(boards, "found", none)
    monkeypatch.setattr(boards, "still_open", unknown)


@pytest.fixture(autouse=True)
def tests_do_not_depend_on_free_memory(monkeypatch):
    """With less than 600 MB free she holds background tasks back, which is right in real life and random here."""
    from shadow.core import Core
    monkeypatch.setattr(Core, "capacity", lambda self: (self.settings.get("limits")["max_tasks"], 9))
