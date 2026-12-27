"""She must not fall over, and must come back when she does."""
import threading
import time
import urllib.error

from shadow import widget
from shadow.voice import Sound


class Lib:
    def __init__(self):
        self.open, self.broken, self.renewed = 0, False, 0

    def _terminate(self):
        self.broken = self.broken or self.open > 0

    def _initialize(self):
        self.renewed += 1


def test_the_sound_system_is_never_restarted_under_a_stream():
    sound, lib, stop = Sound(), Lib(), threading.Event()

    def speak():
        while not stop.is_set():
            with sound.using():
                lib.open += 1
                time.sleep(.002)
                lib.open -= 1
            time.sleep(.004)
    people = [threading.Thread(target=speak) for _ in range(2)]
    [p.start() for p in people]
    for _ in range(40):
        sound.renew(lib, 1)
    stop.set()
    [p.join() for p in people]
    assert not lib.broken and lib.renewed
    with sound.using():
        before = lib.renewed
        assert sound.renew(lib, .05) is False and lib.renewed == before
    assert sound.renew(lib, .05) and not sound.users


def test_a_crash_is_told_from_a_stop_and_not_repeated_for_ever(tmp_path, monkeypatch):
    monkeypatch.setattr(widget, "data_dir", lambda: tmp_path)
    assert not widget.crashed()  # stopped on purpose
    (tmp_path / "ipc.json").write_text("{}")
    assert widget.crashed()
    assert widget.refused(urllib.error.URLError(ConnectionRefusedError())) and not widget.refused(TimeoutError()) and not widget.refused(FileNotFoundError())
    assert [widget.may_restart() for _ in range(4)] == [True, True, True, False]
