"""Real narration and real encoding."""
import re
from types import SimpleNamespace

import numpy as np
import pytest

from shadow import youtube
from shadow.voice import MODELS, Voice, to_wav

pytestmark = pytest.mark.skipif(not MODELS.exists(), reason="speech models are not installed")


@pytest.fixture(scope="module")
def voice():
    return Voice(SimpleNamespace(settings=None))


def test_video_is_made_and_checked(voice, tmp_path):
    scenes = [{"heading": f"Fact {n}", "narration": "Honey can stay edible for a very long time when it is sealed."} for n in range(3)]
    info = youtube.render(scenes, tmp_path, voice.synthesize_file)
    assert 8 < info["seconds"] < 40 and youtube.inspect_video(tmp_path) == []
    assert re.search(r"00:00:0\d,\d{3} --> ", (tmp_path / "captions.srt").read_text("utf-8"))


def test_silent_video_fails_the_check(tmp_path):
    scenes = [{"heading": "x", "narration": "a b c"}] * 3
    youtube.render(scenes, tmp_path, lambda t, p: p.write_bytes(to_wav(np.zeros(22050 * 4), 22050)))
    assert any("quiet" in p or "silence" in p for p in youtube.inspect_video(tmp_path))
