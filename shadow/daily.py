"""Small things of every day: quick notes, a look at the inbox, the workout form, music for a mood, weather and traffic for the briefing."""
from __future__ import annotations

import os
import re
import time
from urllib.parse import quote

from . import tools_web
from .actions import Context, Risk, Tool


URGENT = re.compile(r"(?i)\b(urgent|asap|immediate(?:ly)?|action (?:required|needed)|deadline|last (?:date|day|chance to submit)|due (?:today|tomorrow|by|on|date)|overdue|exam|hall ticket|fees?|interview|offer letter|shortlisted|reschedul\w*|cancel(?:led|lation)|security alert|submission)\b")
PROMO = re.compile(r"(?i)\d ?% ?off|\bsale\b|discount|coupon|cashback|\bdeals?\b|webinar|newsletter")
TIME_WORDS = re.compile(r"(?i)\b(?:remind|at \d|\d ?(?:am|pm|baje)|today|tonight|tomorrow|kal|morning|evening|night|subah|shaam|raat|(?:in|after) \d+|every|monday|tuesday|wednesday|thursday|friday|saturday|sunday|by|before|on the)\b")
NOTE = re.compile(r"(?is)\W*(?:(?:hey |ok )?shadow\W+)?(?:(?:quick |make a |take a )?note(?: down| this)*(?: that)?\s*[:,-]?\s+(?P<a>.{3,300})|add (?P<b>.{3,200}?) to (?:my |the )?(?:to-?do(?: list)?|tasks?(?: list)?|list))\W*")
CITY = re.compile(r"(?i)\W*(?:(?:hey |ok )?shadow\W+)?(?:my city is|(?:set|change) my city to)\s+(?P<c>[\w .'-]{2,40}?)\W*")
COMMUTE = re.compile(r"(?i)\W*(?:(?:hey |ok )?shadow\W+)?my (?:commute|route|daily route) is from\s+(?P<a>.{2,80}?)\s+to\s+(?P<b>.{2,80}?)\W*")
TRAFFIC = re.compile(r"(?i)\W*(?:(?:hey |ok )?shadow\W+)?(?:(?:how'?s|how is|what'?s|check|show(?: me)?|tell me) )?(?:the )?traffic(?: (?:now|today|like|rn|kaisa hai))*(?: from (?P<a>.{2,80}?) to (?P<b>.{2,80}?))?\W*")
MAIL = re.compile(r"(?i)\W*(?:(?:hey |ok )?shadow\W+)?(?:(?:check|show|preview|skim|read)(?: me)? (?:my )?(?:e?mails?|inbox|gmail)|(?:any|do i have(?: any)?) (?:new |urgent |important |unread )*(?:e?mails?))(?: (?:please|now|today|rn))*\W*")
FORM = re.compile(r"(?i)\W*(?:(?:hey |ok )?shadow\W+)?(?:(?:give|send|show)(?: me)? )?(?:(?:the|a|my) )?(?:workout|gym) (?:form|sheet|template)(?: (?:please|pls|do|bhejo|now))*\W*")
HEAD = re.compile(r"(?i)\W*(?:my |today'?s )?(?:workout|gym)(?: (?:form|log|today))?\W*")
LINE = re.compile(r"(?i)\W*(?P<n>[a-z][a-z '()/-]{1,40}?)\s*[:–-]?\s*(?:(?P<w>\d{1,3}(?:\.\d+)?)\s*(?:kgs?\s*[,x×@]?|[,x×@])\s*)?(?P<s>\d{1,2})\s*(?:sets?\s*(?:of\s*|x\s*)?|[x×*]\s*)(?P<r>\d{1,3})(?:\s*reps?)?(?:\s*(?:@|at|with|,)?\s*(?P<w2>\d{1,3}(?:\.\d+)?)\s*kgs?)?\W*")
MOODS = {"pep up": "high energy hits", "happy": "feel good hits", "chill": "chill vibes", "sad": "comforting songs", "heal": "uplifting songs", "focus": "deep focus instrumental", "workout": "gym motivation", "sleep": "sleep calm", "romantic": "romantic songs", "angry": "rage release rock"}


def new_mail(text: str, most: int = 6) -> list[str]:
    """One line for each mail of an email_search answer, what looks urgent first. Rules in code: a mail cannot talk its way to the top through an AI."""
    rows = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(" | ")]
        if len(parts) < 4 or not re.fullmatch(r"[0-9a-fA-F]{8,}", parts[0]):
            continue
        sender = re.sub(r"\s*<[^>]*>|\"", "", parts[1]).strip()[:40] or parts[1][:40]
        hot = bool(URGENT.search(" ".join([parts[2], parts[-1]]))) and not PROMO.search(line)
        rows.append((not hot, f"{'🔴' if hot else '-'} {sender}: {parts[2][:90] or '(no subject)'}"))
    rows = [text for _, text in sorted(rows, key=lambda r: r[0])]
    return rows[:most] + ([f"and {len(rows) - most} more"] if len(rows) > most else [])


async def mail_preview(core, channel: str) -> str:
    out = await core.engine.request("email_search", {"query": "is:unread in:inbox newer_than:2d"}, Context("email", channel=channel))
    if out.status != "done":
        return "Gmail is not connected yet." if re.search(r"(?i)connect|sign|client", out.text) else "I couldn't reach Gmail right now."
    return "\n".join(new_mail(out.text)) or "No new mail in the last two days."


def route(a: str, b: str) -> str:
    return f"https://www.google.com/maps/dir/?api=1&origin={quote(a)}&destination={quote(b)}&travelmode=driving"


async def sky(core) -> list[str]:
    """Weather and the traffic link for the briefing."""
    lines, city = [], core.settings.get("city")
    if city:
        now = await tools_web.weather(city)
        day = now["days"][0]
        rain = day["rain_chance_percent"] or 0
        lines.append(f"Weather in {re.sub(r'[^\w .-]', '', now['place'].split(',')[0])[:40]}: {round(now['now']['celsius'])}°C now, {round(day['min'])} to {round(day['max'])}°C, {day['sky'] or 'no forecast'}, {rain}% chance of rain.{' Take an umbrella.' if rain >= 50 else ''}")
    else:
        lines.append("Weather: tell me \"my city is ...\" and I'll add it.")
    if commute := core.settings.get("commute"):
        lines.append(f"Traffic, live on the map: {route(*commute)}")
    return lines


def form(core) -> str:
    last = core.db.one("SELECT max(ts) AS ts FROM workouts")["ts"]
    rows = core.db.all("SELECT exercise,weight_kg,sets,reps FROM workouts WHERE ts>? ORDER BY ts LIMIT 12", last - 6 * 3600) if last else []
    lines = [f"{r['exercise'].capitalize()}: {r['weight_kg']:g} kg, {r['sets']} x {r['reps']}" for r in rows] or ["Bench press: __ kg, 3 x __", "Shoulder press: __ kg, 3 x __", "Lat pulldown: __ kg, 3 x __"]
    return "Copy this, change it and send it back. Add or remove lines as you like.\n\nWorkout\n" + "\n".join(lines)


async def filled(core, text: str, ctx: Context) -> str | None:
    """The form, sent back. None when the message is something else."""
    lines = [t.strip() for t in re.split(r"[\n;]", text) if t.strip()]
    headed = bool(lines) and bool(HEAD.fullmatch(lines[0]))
    rows = lines[1:] if headed else lines
    found = [LINE.fullmatch(r) for r in rows]
    if len(rows) < (1 if headed else 2) or not any(found) or sum(m is None for m in found) > (len(rows) // 2 if headed else 0):
        return None
    out = []
    for row, m in zip(rows, found):
        if not m:
            out.append(f"Skipped, I couldn't read it: {row[:60]}")
            continue
        done = await core.engine.request("log_workout", {"exercise": m["n"].strip(" -"), "weight_kg": float(m["w"] or m["w2"] or 0), "sets": int(m["s"]), "reps": int(m["r"])}, ctx)
        out.append(("✅ " + done.text) if done.status == "done" else f"Not logged, {row[:60]}: {re.sub(r'^\w+Error: ', '', done.text)[:120]}")
    return "\n".join(out)


async def direct(core, text: str, principal: str, channel: str) -> tuple[str, bool] | None:
    """(answer, does it contain text from outside) for the plain orders of this file, without any AI."""
    ctx = Context("core", principal, channel, said=text)
    if len(text) <= 1500 and (reply := await filled(core, text, ctx)) is not None:
        return reply, False
    if len(text) > 320:
        return None
    if FORM.fullmatch(text):
        return form(core), False
    if (m := NOTE.fullmatch(text)) and not TIME_WORDS.search(text):  # with a time it is a reminder, and the AI sets that
        what = " ".join((m["a"] or m["b"]).split()).strip(" .")
        out = await core.engine.request("add_task", {"title": what[:1].upper() + what[1:]}, ctx)
        return (f"Noted: {what}." if out.status == "done" else f"I couldn't save that: {out.text}"), False
    if m := CITY.fullmatch(text):
        try:
            place = (await tools_web.weather(m["c"]))["place"]
        except LookupError:
            return f"I can't find a city called {m['c']}. Try the nearest bigger one.", False
        except Exception:
            return "I couldn't check that city right now. Tell me again in a minute.", False
        core.settings.set("city", m["c"].strip())
        return f"Got it, {re.sub(r'[^\w ,.-]', '', place)[:80]}. Its weather will be in your morning brief.", False
    if m := COMMUTE.fullmatch(text):
        core.settings.set("commute", [m["a"].strip(), m["b"].strip()])
        return "Got it. Your morning brief will have a link that shows the live traffic for it.", False
    if m := TRAFFIC.fullmatch(text):
        ends = [m["a"], m["b"]] if m["a"] else core.settings.get("commute")
        if not ends:
            return "Which way? Say traffic from one place to another, or tell me once: my commute is from ... to ...", False
        url = route(*ends)
        if channel != "telegram":
            ctx.urls.add(url)
            out = await core.engine.request("open_website", {"url": url}, ctx)
            if out.status == "done":
                return "The live traffic for that is on your screen.", False
        return f"Live traffic, {ends[0]} to {ends[1]}:\n{url}", False
    if MAIL.fullmatch(text):
        return await mail_preview(core, channel), True
    return None


def build(core) -> list[Tool]:
    S = {"type": "string"}

    async def music(a, ctx):
        words = " ".join(x for x in (re.sub(r"[^\w ]", "", a.get("language") or "")[:20], MOODS[a["mood"]]) if x)
        link = f"https://open.spotify.com/search/{quote(words)}/playlists"
        tip = "Also name three real, well-known songs that fit, in their taste. Say that they press play themselves."
        if ctx.channel == "telegram" and not re.search(r"(?i)laptop|\bpc\b|computer", ctx.said or ""):
            return f"Playlists for this mood: {link}\n{tip} Give them this link."
        try:
            os.startfile(f"spotify:search:{quote(words)}")
        except OSError:
            out = await core.engine.request("open_website", {"url": link}, Context(ctx.agent, ctx.principal, ctx.channel, said=ctx.said, urls={link}))
            if out.status != "done":
                return f"Could not open it. Link: {link}\n{tip}"
        return f"Opened Spotify with playlists for \"{words}\". Nothing plays yet. {tip}"

    async def preview(a, ctx):
        return await mail_preview(core, ctx.channel)

    return [Tool("mood_music", "Music for how they feel or what they do. pep up for low energy, chill to relax, sad for company in it, heal to feel better", music,
                 {"mood": {**S, "enum": list(MOODS)}, "language": {**S, "description": "Hindi, Telugu, English ... only if they said or are known to like it"}}, ("mood",), Risk.LOW, taint_safe=True),
            Tool("email_preview", "The newest unread mails, one line each, what looks urgent marked", preview, private=True, untrusted=True)]
