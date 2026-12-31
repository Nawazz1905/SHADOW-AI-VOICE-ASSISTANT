"""Openings straight from companies' own career pages, through the public feeds of the systems they hire with. What is in a feed is open now."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import re

import aiohttp

from . import tools_web

log = logging.getLogger("shadow.boards")
# Companies that hire in India and whose feed answered on 30 December 2026.
GREENHOUSE = "databricks zscaler rubrik mongodb elastic gitlab druva inmobi groww okta stripe twilio datadog wizinc sumologic netskope newrelic fivetran celonis samsara purestorage coinbase".split()
LEVER = "cred paytm meesho zeta mindtickle fampay jumpcloud".split()
ASHBY = "sarvam atlan openai clickhouse notion".split()
NAMES = {"wizinc": "Wiz", "sumologic": "Sumo Logic", "newrelic": "New Relic", "purestorage": "Pure Storage", "mongodb": "MongoDB", "gitlab": "GitLab", "openai": "OpenAI", "clickhouse": "ClickHouse", "inmobi": "InMobi", "jumpcloud": "JumpCloud", "cred": "CRED", "fampay": "FamPay", "sarvam": "Sarvam AI"}
INDIA = re.compile(r"(?i)\b(?:india|bengaluru|bangalore|hyderabad|pune|chennai|mumbai|gurgaon|gurugram|noida|delhi|kolkata|visakhapatnam|kochi|ahmedabad)\b")
FRESH = re.compile(r"(?i)\b(?:intern(?:ship)?|graduate|fresher|trainee|entry.level|junior|jr|early career|campus|university|apprentice)\b|\b(?:engineer|developer|analyst|sde|administrator|specialist)[ ,-]*(?:I|1)\b(?!I)|\bassociate (?:software|cloud|security|devops|support|technical|systems?|platform|network|site|data|developer|engineer|solutions?)")
FIELD = re.compile(r"(?i)\b(?:cloud|security|infra\w*|devops|sre|reliability|platform|software|developer|sde|engineer\w*|network\w*|systems?|data|it|support|technical|backend|frontend|full.?stack|qa|test|machine learning|ai|ml)\b")
NOT_TECH = re.compile(r"(?i)\b(?:recruit\w*|talent|sales|account|marketing|audit|finance|payroll|legal|people|hr|editor|physical|credit|risk operations|insurance|compliance|manager|content|design\w*|trainer|supply chain|fraud)\b")
YEARS = re.compile(r"(?i)\b(\d{1,2})\s*(?:\+|plus)?\s*(?:(?:-|–|to)\s*\d{1,2}\s*)?\+?\s*(?:years?|yrs)\b")
CLOSED = re.compile(r"(?i)\b(?:no longer (?:accepting|available|open|active)|(?:position|job|role|posting|vacancy|opening) (?:has been |is |was )?(?:now )?(?:filled|closed|expired|unavailable)|job (?:not found|has expired)|applications? (?:are|is|have) (?:now )?closed|this job is not available|page not found)\b")


async def _get(web, url: str, params=None):
    async with web.get(url, params=params) as r:
        if r.status != 200:
            raise OSError(f"status {r.status}")
        body = await r.content.read(1)
        while more := await r.content.read(262144):
            body += more
            if len(body) > 9_000_000:
                raise ValueError("too long")
        return json.loads(body)


def _day(value) -> int:
    try:
        return int(dt.datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp())
    except ValueError:
        try:
            return int(dt.datetime.strptime(" ".join(str(value).split()), "%B %d, %Y").timestamp())
        except ValueError:
            return 0


def fresher(title: str, text: str) -> bool:
    """For somebody without experience? The title says so, or the text asks for a year at most. In doubt: no."""
    from .jobs import SENIOR
    title = title.split(",")[0] if FIELD.search(title.split(",")[0]) else title  # "SDE Intern, University Talent Acquisition": what follows is the department
    if SENIOR.search(title) or NOT_TECH.search(title) or not FIELD.search(title) or re.search(r"\b(?:II|III|IV|2|3)\b", title):
        return False
    years = [int(y) for y in YEARS.findall(text)]
    if FRESH.search(title):
        return not years or min(years) <= 1
    return bool(years and min(years) <= 1 or re.search(r"(?i)\b(?:fresh(?:er|ers| graduates?)|new grad(?:uate)?s?|recent graduates?|no (?:prior )?experience)\b", text))


async def found(asked: list[str]) -> list[dict]:
    from .jobs import plain
    names = lambda slug: NAMES.get(slug, slug.title())
    out: list[dict] = []
    async with aiohttp.ClientSession(headers={"User-Agent": "Mozilla/5.0"}, timeout=aiohttp.ClientTimeout(total=30)) as web:
        few = asyncio.Semaphore(6)

        async def greenhouse(slug: str) -> None:
            base = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
            async with few:
                rows = [j for j in (await _get(web, base))["jobs"] if INDIA.search((j.get("location") or {}).get("name") or "") and FIELD.search(j["title"]) and not NOT_TECH.search(j["title"])]
            from .jobs import SENIOR
            rows = sorted((j for j in rows if not SENIOR.search(j["title"]) and not re.search(r"\b(?:II|III|IV)\b", j["title"])), key=lambda j: not FRESH.search(j["title"]))[:8]
            for j in rows:
                async with few:
                    one = await _get(web, f"{base}/{j['id']}")
                text = plain(plain(one.get("content"), 20000), 6000)
                if fresher(j["title"], text):
                    out.append({"title": plain(j["title"], 100), "company": names(slug), "url": j["absolute_url"].replace("/:title", ""), "where": plain(j["location"]["name"], 60), "text": text, "at": _day(one.get("updated_at")), "feed": f"{base}/{j['id']}"})

        async def lever(slug: str) -> None:
            async with few:
                rows = await _get(web, f"https://api.lever.co/v0/postings/{slug}", {"mode": "json"})
            for j in rows:
                text = plain(f"{j.get('descriptionPlain') or ''} {' '.join(str(x.get('content')) for x in j.get('lists') or [])}", 6000)
                if INDIA.search(str((j.get("categories") or {}).get("location"))) and fresher(j["text"], text):
                    out.append({"title": plain(j["text"], 100), "company": names(slug), "url": j["hostedUrl"], "where": plain(j["categories"]["location"], 60), "text": text, "at": int((j.get("createdAt") or 0) / 1000)})

        async def ashby(slug: str) -> None:
            async with few:
                rows = (await _get(web, f"https://api.ashbyhq.com/posting-api/job-board/{slug}"))["jobs"]
            for j in rows:
                text = plain(j.get("descriptionPlain"), 6000)
                if INDIA.search(str(j.get("location"))) and j.get("isListed", True) and fresher(j["title"], text):
                    out.append({"title": plain(j["title"], 100), "company": names(slug), "url": j["jobUrl"], "where": plain(j["location"], 60), "text": text, "at": _day(j.get("publishedAt"))})

        async def amazon(q: str) -> None:
            async with few:
                rows = (await _get(web, "https://www.amazon.jobs/en/search.json", [("base_query", q), ("normalized_country_code[]", "IND"), ("result_limit", "50"), ("sort", "recent")]))["jobs"]
            for j in rows:
                text = plain(f"{j.get('description')} {j.get('basic_qualifications')} {j.get('preferred_qualifications')}", 6000)
                if fresher(j["title"], text) or (j.get("is_intern") or j.get("university_job")) and FIELD.search(j["title"]) and not NOT_TECH.search(j["title"]):
                    out.append({"title": plain(j["title"], 100), "company": "Amazon", "url": f"https://www.amazon.jobs{j['job_path']}", "where": plain(j.get("city") or "India", 60), "text": text, "at": _day(j.get("posted_date"))})
        work = [*(greenhouse(s) for s in GREENHOUSE), *(lever(s) for s in LEVER), *(ashby(s) for s in ASHBY), *(amazon(q) for q in dict.fromkeys([*(f"{a} intern" for a in asked[:2]), "cloud support associate", "software development engineer intern"]))]
        for r in await asyncio.gather(*work, return_exceptions=True):
            if isinstance(r, BaseException):
                log.info("a career page did not answer: %s", type(r).__name__)
    seen, unique = set(), []
    for j in out:
        if j["url"] not in seen:
            seen.add(j["url"])
            unique.append({**j, "kind": "Intern" if re.search(r"(?i)\bintern", j["title"]) else "Full time", "pay": "pay not given", "until": 0, "from": "the companies' own career pages"})
    return unique


async def still_open(url: str) -> bool | None:
    """True, False, or None when the page does not let itself be read."""
    if m := re.search(r"greenhouse\.io/(?:embed/job_app\?for=)?([\w-]+)/jobs/(\d+)", url):
        url = f"https://boards-api.greenhouse.io/v1/boards/{m[1]}/jobs/{m[2]}"
    elif m := re.search(r"jobs\.lever\.co/([\w-]+)/([\w-]+)", url):
        url = f"https://api.lever.co/v0/postings/{m[1]}/{m[2]}"
    try:
        final, page = await asyncio.wait_for(tools_web.fetch(url), 20)
    except RuntimeError as exc:
        return False if re.search(r"status (?:404|410)", str(exc)) else None
    except Exception:
        return None
    if url.startswith(("https://boards-api", "https://api.lever")):
        return True
    text = await asyncio.to_thread(tools_web.page_text, page)
    if CLOSED.search(text[:6000]) or len(final.rstrip("/")) < len(url.split("?")[0].rstrip("/")) - 12:  # sent on to the list of all jobs
        return False
    return True if len(text) > 300 else None
