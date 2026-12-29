"""How long a YouTube playlist or video takes at any speed. The sums are done here, never by a model."""
from __future__ import annotations

import asyncio
import itertools
import json
import re
import time
from urllib.parse import parse_qs, urlparse

import aiohttp

from .actions import Tool
from .tools_pc import powershell

S = {"type": "string"}
HEAD = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept-Language": "en", "Cookie": "SOCS=CAI"}  # the cookie declines optional cookies
# The address bar of the browser windows, front one first. Only read when the owner asks about a video.
TAB = """Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$c=[System.Windows.Automation.AutomationElement]; $t=[System.Windows.Automation.TreeScope]
$w=New-Object System.Windows.Automation.PropertyCondition($c::ClassNameProperty,'Chrome_WidgetWin_1')
$e=New-Object System.Windows.Automation.PropertyCondition($c::ControlTypeProperty,[System.Windows.Automation.ControlType]::Edit)
foreach($x in $c::RootElement.FindAll($t::Children,$w)){ if($x.Current.Name -notmatch 'YouTube'){continue}
 $b=$x.FindFirst($t::Descendants,$e); if($b){ try{ $b.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value }catch{} } }"""


def seconds(text: str) -> int:
    total = 0
    for part in text.split(":"):
        total = total * 60 + int(part)
    return total


def spoken(total: float) -> str:
    minutes = int(total / 60 + 0.5)
    hours, rest = divmod(minutes, 60)
    parts = ([f"{hours} hour{'s' * (hours != 1)}"] if hours else []) + ([f"{rest} minute{'s' * (rest != 1)}"] if rest or not hours else [])
    return " ".join(parts)


def walk(node, name: str):
    """Every value stored under this name, in page order."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == name:
                yield value
            else:
                yield from walk(value, name)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value, name)


def lengths(data) -> list[int]:
    """The lengths of the videos on a playlist page, in either of YouTube's two layouts."""
    old = [seconds(v["lengthText"]["simpleText"]) for v in walk(data, "playlistVideoRenderer") if isinstance(v, dict) and v.get("lengthText", {}).get("simpleText")]
    new = []
    for item in walk(data, "lockupViewModel"):
        badge = next((b.get("text", "") for b in walk(item, "thumbnailBadgeViewModel") if re.fullmatch(r"\d+(:\d\d)+", str(b.get("text", "")))), None)
        if badge:
            new.append(seconds(badge))
    return old or new


def token(data) -> str:
    return next((str(c["token"]) for c in walk(data, "continuationCommand") if isinstance(c, dict) and c.get("token")), "")


def ids(url: str) -> tuple[str, str]:
    """(playlist, video) of a YouTube address; anything else is refused."""
    parts = urlparse(url if "://" in url else "https://" + url)
    host = (parts.hostname or "").lower()
    if host not in ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"):
        raise ValueError("that is not a YouTube address")
    query = parse_qs(parts.query)
    video = query.get("v", [""])[0] or (parts.path.strip("/").split("/")[-1] if host == "youtu.be" or parts.path.startswith("/shorts/") else "")
    clean = lambda value: value if re.fullmatch(r"[\w-]{5,80}", value) else ""
    return clean(query.get("list", [""])[0]), clean(video)


async def playlist(pid: str) -> tuple[str, list[int], bool]:
    """(title, lengths, complete)."""
    async with aiohttp.ClientSession(headers=HEAD, timeout=aiohttp.ClientTimeout(total=25)) as web:
        async with web.get("https://www.youtube.com/playlist", params={"list": pid}) as r:
            page = await r.text()
        found = re.search(r"ytInitialData\s*=\s*(\{.*?\});\s*</script>", page, re.S)
        if not found:
            raise RuntimeError("YouTube did not show this playlist; it may be private")
        data = json.loads(found[1])
        title = next((m.get("title", "") for m in walk(data, "playlistMetadataRenderer") if isinstance(m, dict)), "")
        out, more = lengths(data), token(data)
        version = (re.search(r'"INNERTUBE_CLIENT_VERSION":"([\d.]+)"', page) or [0, "2.20260101.00.00"])[1]
        for _ in range(20):
            if not more or len(out) % 100:
                return title, out, True
            async with web.post("https://www.youtube.com/youtubei/v1/browse", json={"context": {"client": {"clientName": "WEB", "clientVersion": version}}, "continuation": more}) as r:
                data = await r.json()
            fresh = lengths(data)
            if not fresh:
                return title, out, True
            out, more = out + fresh, token(data)
        return title, out, False


async def video(vid: str) -> tuple[str, int]:
    async with aiohttp.ClientSession(headers=HEAD, timeout=aiohttp.ClientTimeout(total=20)) as web:
        async with web.get("https://www.youtube.com/watch", params={"v": vid}) as r:
            page = await r.text()
    length, title = re.search(r'"lengthSeconds":"(\d+)"', page), re.search(r'<meta name="title" content="([^"]*)"', page)
    if not length:
        raise RuntimeError("YouTube did not tell the length of this video")
    return title[1] if title else "", int(length[1])


async def songs(words: str, web) -> list[tuple[str, str]]:
    """(id, title) of single songs, not of hour-long mixes."""
    out, videos = [], []
    for only in ("EgQQARgB", "EgQQARgD"):  # YouTube's own filters: under 4 minutes, 4 to 20 minutes
        async with web.get("https://www.youtube.com/results", params={"search_query": words, "sp": only}) as r:
            page = await r.text()
        if found := re.search(r"ytInitialData\s*=\s*(\{.*?\});\s*</script>", page, re.S):
            videos.append(list(walk(json.loads(found[1]), "videoRenderer")))
    for v in (v for pair in itertools.zip_longest(*videos) for v in pair if v):
        length = (v.get("lengthText") or {}).get("simpleText", "")
        if re.fullmatch(r"[\w-]{11}", v.get("videoId", "")) and re.fullmatch(r"\d+:\d\d", length) and 100 <= seconds(length) <= 480:
            out.append((v["videoId"], "".join(run.get("text", "") for run in (v.get("title") or {}).get("runs", []))[:80]))
    return out


async def find(words: str) -> list[tuple[str, str]]:
    """(id, title) of any videos for these words, in YouTube's own order."""
    async with aiohttp.ClientSession(headers=HEAD, timeout=aiohttp.ClientTimeout(total=20)) as web:
        async with web.get("https://www.youtube.com/results", params={"search_query": words}) as r:
            page = await r.text()
    found = re.search(r"ytInitialData\s*=\s*(\{.*?\});\s*</script>", page, re.S)
    rows = [(v.get("videoId", ""), "".join(run.get("text", "") for run in (v.get("title") or {}).get("runs", []))[:80]) for v in walk(json.loads(found[1]), "videoRenderer")] if found else []
    return [r for r in dict.fromkeys(rows) if re.fullmatch(r"[\w-]{11}", r[0])]


async def make(searches: list[str], count: int = 20) -> tuple[str, list[str]]:
    """(link, titles). YouTube turns the link into a playlist by itself; nobody has to sign in."""
    async with aiohttp.ClientSession(headers=HEAD, timeout=aiohttp.ClientTimeout(total=25)) as web:
        lists = await asyncio.gather(*(songs(s, web) for s in searches))
    chosen: dict[str, str] = {}
    for place in range(max(map(len, lists), default=0)):  # in turn from every search, so the languages are mixed
        for one in lists:
            if place < len(one) and len(chosen) < count and one[place][1] not in chosen.values():
                chosen.setdefault(*one[place])
    if not chosen:
        raise RuntimeError("YouTube gave no songs for that")
    return "https://www.youtube.com/watch_videos?video_ids=" + ",".join(chosen), list(chosen.values())


def build(core) -> list[Tool]:
    async def make_playlist(a, ctx):
        searches = [str(s)[:100] for s in a["searches"] if str(s).strip()][:6]
        link, titles = await make(searches, max(3, min(40, int(a.get("count") or 20))))
        sent = ""
        core.db.kv_set("playlist_last", {"link": link, "n": len(titles), "ts": time.time()})
        if ctx.channel == "voice" and core.telegram and core.auth.devices() or ctx.channel != "telegram" and re.search(r"(?i)telegram|\btg\b|phone|mobile|\b(?:send|text|share) (?:it|me|that|this)\b|bhej", ctx.said or "") and core.telegram:
            try:
                await core.telegram.tell(f"Your playlist, {len(titles)} songs:\n{link}")
                sent = " The link is already on their Telegram."
            except Exception as exc:
                sent = f" Sending it to Telegram failed: {exc}."
        return f"Playlist link with {len(titles)} songs: {link}\nSongs: " + "; ".join(titles) + f"\nIt was chosen by search words; nobody listened to it, and it is a link, not saved in their YouTube account.{sent}"

    async def watch_time(a, ctx):
        speed = float(a.get("speed") or 1)
        if not 0.25 <= speed <= 4:
            raise ValueError("the speed must be between 0.25 and 4")
        url = (a.get("url") or "").strip()
        if not url:
            tabs = [u.strip() for u in (await powershell(TAB, timeout=20)).splitlines() if re.search(r"youtube\.com/(playlist|watch|shorts)|youtu\.be/", u)]
            url = next((u for u in tabs if "list=" in u), tabs[0] if tabs else "")
            if not url:
                raise LookupError("no YouTube playlist or video is open in the browser's front tab; open it there or give me its link")
        pid, vid = ids(url)
        if pid and not pid.startswith("RD"):  # RD is an endless mix
            title, all_, complete = await playlist(pid)
            start = max(0, int(a.get("from_video") or 1) - 1)
            todo = all_[start:]
            if not todo:
                raise RuntimeError("no video lengths were found; the playlist may be private or empty")
            what, total = f"{len(todo)} videos{f' from number {start + 1} on' if start else ''}{f' in {chr(34)}{title}{chr(34)}' if title else ''}{'' if complete else ' (only the first part of a very long playlist)'}", sum(todo)
        elif vid:
            title, total = await video(vid)
            what = f'"{title}"'
        else:
            raise ValueError("that address is neither a playlist nor a video")
        return f"{what}: {spoken(total)} at normal speed" + (f", {spoken(total / speed)} at {speed:g}x, which saves {spoken(total - total / speed)}." if speed > 1 else f", {spoken(total / speed)} at {speed:g}x." if speed < 1 else f". At 1.5x it is {spoken(total / 1.5)}, at 2x {spoken(total / 2)}.")

    core.watch_time = watch_time
    return [Tool("make_playlist", "Make a YouTube playlist of songs and get its link, sent to the owner's Telegram too if they asked. searches: one per language or mood, e.g. [\"hindi gym songs\", \"telugu gym songs\"]", make_playlist,
                 {"searches": {"type": "array", "items": S}, "count": {"type": "integer"}}, ("searches",), network=True, untrusted=True, safe_target=lambda a, ctx: all(len(str(s)) <= 60 and not re.search(r"\d{5}|@", str(s)) for s in a["searches"]), timeout=60),
            Tool("watch_time", "How long a YouTube playlist or video takes at a speed such as 1.5. Without url it takes the YouTube page that is open on the laptop", watch_time,
                 {"url": S, "speed": {"type": "number"}, "from_video": {"type": "integer", "description": "count from this video number on"}}, (), network=True, private=True, safe_target=lambda a, ctx: True, timeout=60)]
