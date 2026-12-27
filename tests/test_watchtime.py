import pytest

from shadow import watchtime as w


def test_only_youtube_addresses_are_opened():
    assert w.ids("https://www.youtube.com/watch?v=aircAruvnKk&list=PLabcdef") == ("PLabcdef", "aircAruvnKk")
    assert w.ids("youtu.be/aircAruvnKk") == ("", "aircAruvnKk")
    for bad in ("https://evil.com/playlist?list=PLabcdef", "https://youtube.com.evil.com/watch?v=aircAruvnKk", "http://127.0.0.1/?v=aircAruvnKk"):
        with pytest.raises(ValueError):
            w.ids(bad)


def test_lengths_are_read_from_both_layouts_and_added_up():
    old = {"a": [{"playlistVideoRenderer": {"lengthText": {"simpleText": "1:02:03"}}}, {"playlistVideoRenderer": {}}]}
    new = {"a": [{"lockupViewModel": {"x": {"thumbnailBadgeViewModel": {"text": "10:30"}}}}]}
    assert w.lengths(old) == [3723] and w.lengths(new) == [630]
    assert w.spoken(3600) == "1 hour" and w.spoken(5400) == "1 hour 30 minutes" and w.spoken(20) == "0 minutes"
