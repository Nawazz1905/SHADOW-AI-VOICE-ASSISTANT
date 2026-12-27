"""Web search and page reading. Everything returned is treated as untrusted."""
from __future__ import annotations

import asyncio
import re
import socket
from urllib.parse import urljoin, urlparse

import aiohttp
from aiohttp.abc import AbstractResolver

from .actions import Tool
from .security import redact, resolve_public, scan_injection

S = {"type": "string"}
MAX_BYTES = 2_000_000


class _Pinned(AbstractResolver):
    """Connect only to addresses that already passed the public-address check."""

    def __init__(self, host: str, ips: list[str]) -> None:
        self.host, self.ips = host, ips

    async def resolve(self, host, port=0, family=socket.AF_UNSPEC):
        if host != self.host:
            raise OSError("unexpected host")
        return [{"hostname": host, "host": ip, "port": port, "family": socket.AF_INET6 if ":" in ip else socket.AF_INET, "proto": 0, "flags": 0} for ip in self.ips]

    async def close(self) -> None:
        pass


async def fetch(url: str) -> tuple[str, str]:
    for _ in range(6):
        host, ips = await asyncio.to_thread(resolve_public, url)
        connector = aiohttp.TCPConnector(resolver=_Pinned(host, ips), use_dns_cache=False)
        async with aiohttp.ClientSession(connector=connector, timeout=aiohttp.ClientTimeout(total=25)) as session:
            async with session.get(url, allow_redirects=False, headers={"User-Agent": "Mozilla/5.0 (compatible; personal-assistant)"}) as response:
                if response.status in (301, 302, 303, 307, 308) and "Location" in response.headers:
                    url = urljoin(url, response.headers["Location"])
                    continue
                if response.status != 200:
                    raise RuntimeError(f"the site answered with status {response.status}")
                if not re.match(r"text/|application/(json|xhtml|xml|rss)", response.headers.get("Content-Type", "")):
                    raise RuntimeError("this address is not a readable page")
                raw = await response.content.read(MAX_BYTES)
                while len(raw) < MAX_BYTES and (more := await response.content.read(MAX_BYTES - len(raw))):
                    raw += more
                return url, raw.decode(response.charset or "utf-8", "replace")
    raise RuntimeError("too many redirects")


def page_text(html: str) -> str:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript", "svg", "template", "iframe"]):
        tag.decompose()
    title = soup.title.get_text(strip=True) if soup.title else ""
    text = re.sub(r"\n\s*\n+", "\n\n", (soup.find("main") or soup.body or soup).get_text("\n", strip=True))
    return f"{title}\n\n{text}"


def url_risks(url: str) -> list[str]:
    parsed, risks = urlparse(url if "://" in url else "http://" + url), []
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https":
        risks.append("not encrypted (no https)")
    if "@" in parsed.netloc:
        risks.append("hides the real site behind an @ sign")
    if re.fullmatch(r"[\d.]+|\[.*\]", host):
        risks.append("uses a raw number address instead of a name")
    if "xn--" in host or not host.isascii():
        risks.append("uses look-alike international characters")
    if host.count(".") >= 4 or len(host) > 50:
        risks.append("unusually long or nested site name")
    registered = ".".join(host.split(".")[-2:])
    for brand in ("paypal", "google", "microsoft", "apple", "amazon", "sbi", "hdfc", "icici", "paytm", "netflix", "whatsapp", "instagram", "linkedin"):
        if brand in host and registered.split(".")[0] != brand and not (brand in ("sbi", "hdfc", "icici") and host.endswith((".bank.in", ".co.in", "bank.com"))):
            risks.append(f"mentions {brand} but is registered as {registered}")
    if re.search(r"\.(zip|mov|xyz|top|click|gq|tk|ml|cf)$", host):
        risks.append("uses an ending that is common in scams")
    return risks


ENGINES = ("duckduckgo", "brave", "startpage", "yahoo", "mojeek")


async def search(query: str, limit: float = 12) -> list[dict]:
    """Ask several free search engines at once and take the first good answer; any one of them is often slow or empty."""
    from ddgs import DDGS

    def ask(engine: str) -> list[dict]:
        return DDGS(timeout=8).text(query, max_results=6, backend=engine, region="in-en")
    started, best = asyncio.get_running_loop().time(), []
    waiting = {asyncio.ensure_future(asyncio.to_thread(ask, e)) for e in ENGINES}
    for job in waiting:
        job.add_done_callback(lambda j: j.cancelled() or j.exception())  # a late failure is of no interest
    while waiting:
        left = (2.0 if best else limit) - (asyncio.get_running_loop().time() - started if not best else 0)
        done, waiting = await asyncio.wait(waiting, timeout=max(0.1, left), return_when=asyncio.FIRST_COMPLETED)
        if not done:
            break
        for job in done:
            rows = [] if job.exception() else [{**r, "href": r["href"] if str(r.get("href", "")).startswith("http") else ""} for r in job.result()]
            if sum(bool(r["href"]) for r in rows) >= 3:
                return rows
            best = max(best, rows, key=len)  # useful text without addresses: wait a moment for something better
    return best


SKY = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "fog", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
       71: "light snow", 73: "snow", 75: "heavy snow", 80: "light showers", 81: "showers", 82: "heavy showers", 95: "thunderstorms", 96: "thunderstorms with hail", 99: "thunderstorms with hail"}


async def weather(city: str) -> dict:
    """Open-Meteo: free for personal use, without an account. Only the city is sent."""
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as web:
        async with web.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": city, "count": 1}) as r:
            found = (await r.json()).get("results") or []
        if not found:
            raise LookupError(f"no place called {city}")
        place = found[0]
        async with web.get("https://api.open-meteo.com/v1/forecast", params={
                "latitude": place["latitude"], "longitude": place["longitude"], "timezone": "auto", "forecast_days": 4, "current": "temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,weather_code",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"}) as r:
            data = await r.json()
    now, days = data["current"], data["daily"]
    return {"place": f"{place['name']}, {place.get('admin1', '')}, {place.get('country', '')}", "now": {"celsius": now["temperature_2m"], "feels_like": now["apparent_temperature"], "humidity_percent": now["relative_humidity_2m"],
            "wind_kmh": now["wind_speed_10m"], "sky": SKY.get(now["weather_code"], "")},
            "days": [{"date": d, "max": hi, "min": lo, "rain_chance_percent": rain, "sky": SKY.get(code, "")} for d, hi, lo, rain, code in
                     zip(days["time"], days["temperature_2m_max"], days["temperature_2m_min"], days["precipitation_probability_max"], days["weather_code"])]}


def named(url: str, ctx) -> bool:
    """Did the owner name this site themself? Then opening it cannot be a trick to carry something to a stranger."""
    host = (urlparse(url).hostname or "").lower().split(".")
    if url.startswith(("https://www.youtube.com/results?", "https://www.google.com/search?")):
        return True  # no more than a search, and she may always search
    while len(host) > 1 and (len(host[-1]) <= 3 or host[-1] in ("info", "online", "tech", "site", "club", "test")):
        host.pop()
    return url in ctx.urls or len(host[-1]) >= 3 and host[-1] in re.sub(r"[^a-z0-9-]", "", ctx.said.lower())


def build(services) -> list[Tool]:
    async def web_search(a, ctx):
        if redact(a["query"]) != a["query"]:
            raise ValueError("the search contains something that looks like a password or key")
        rows = await search(a["query"])
        ctx.urls.update(r["href"] for r in rows if r["href"])
        return [{"title": r["title"], "url": r["href"], "text": r["body"][:300]} for r in rows] or "The search returned nothing."

    async def forecast(a, ctx):
        if redact(a["city"]) != a["city"] or len(a["city"]) > 60:
            raise ValueError("that is not a city")
        result = await weather(a["city"])
        result["place"] = re.sub(r"[^\w ,.-]", "", result["place"])[:80]
        return result

    async def read_page(a, ctx):
        final, html = await fetch(a["url"])
        return f"Source: {final}\n" + (await asyncio.to_thread(page_text, html))[:15000]

    async def check_link(a, ctx):
        risks, result = url_risks(a["url"]), {"url": a["url"]}
        try:
            final, html = await fetch(a["url"])
            result["leads_to"] = final
            if final != a["url"]:
                risks += [f"after redirect: {r}" for r in url_risks(final)]
            if re.search(r"(?i)type=[\"']?password", html):
                risks.append("the page asks for a password")
            if flags := scan_injection(html):
                risks.append(f"contains text aimed at AI assistants ({', '.join(flags)})")
        except Exception as exc:
            result["could_not_open"] = str(exc)
        return {**result, "warnings": risks or "none found", "note": "No warnings does not prove a link is safe."}

    # A search engine is not under a hostile page's control. An address the owner or the search
    # engine gave cannot have private data hidden in it; one that a model wrote could.
    known = lambda a, ctx: a["url"] in ctx.urls
    return [
        Tool("web_search", "Search the web", web_search, {"query": S}, ("query",), network=True, untrusted=True, safe_target=lambda a, ctx: True, timeout=40),
        Tool("weather", "Current weather and the next days for a city", forecast, {"city": S}, ("city",), network=True, safe_target=lambda a, ctx: True, timeout=25),
        Tool("read_page", "Read a public web page", read_page, {"url": S}, ("url",), network=True, untrusted=True, safe_target=known, timeout=60),
        Tool("check_link", "Look for signs that a link is phishing or fraud", check_link, {"url": S}, ("url",), network=True, untrusted=True, safe_target=known, timeout=60),
    ]
