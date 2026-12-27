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
