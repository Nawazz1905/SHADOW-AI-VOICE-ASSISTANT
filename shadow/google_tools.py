"""Gmail, Calendar, Classroom and YouTube access through Google OAuth. No passwords, ever."""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import re
import secrets
import time
from email.message import EmailMessage
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

import aiohttp

from .actions import Risk, Tool

S, I = {"type": "string"}, {"type": "integer"}
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
SCOPES = {
    "gmail": ["https://www.googleapis.com/auth/gmail.modify"],
    "calendar": ["https://www.googleapis.com/auth/calendar.events"],
    "classroom": ["https://www.googleapis.com/auth/classroom.courses.readonly", "https://www.googleapis.com/auth/classroom.coursework.me.readonly"],
    "youtube": ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"],
}


NAMES = {"gmail": "Gmail", "calendar": "Google Calendar", "classroom": "Google Classroom", "youtube": "YouTube"}


class Google:
    """Separate connections: each may be another Google account, and the YouTube agent never holds access to mail."""

    def __init__(self, core) -> None:
        self.core, self.vault = core, core.vault
        self._access: dict[str, tuple[str, float]] = {}
        self._flows: dict[str, tuple[str, str, float]] = {}
        self._era = 0  # goes up when credentials are removed, so that a request still under way cannot bring them back

    def status(self, account: str) -> str:
        names = self.vault.names()
        return "connected" if f"{account}.refresh" in names else "ready to authorise" if "google.client" in names else "needs a Google client file"

    def set_client(self, text: str) -> None:
        data = json.loads(text).get("installed")
        if not data or not data.get("client_id", "").endswith(".apps.googleusercontent.com"):
            raise ValueError("use the JSON file of an OAuth client of type 'Desktop app'")
        self.vault.set("google.client", json.dumps({"id": data["client_id"], "secret": data["client_secret"]}))

    def _client(self) -> dict:
        raw = self.vault.get("google.client")
        if not raw:
            raise ConnectionError("Google is not set up; add the client file in Integrations")
        return json.loads(raw)

    def begin(self, account: str) -> str:
        state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        self._flows[state] = (account, verifier, time.time() + 600)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
            "client_id": self._client()["id"], "redirect_uri": self._redirect(), "response_type": "code", "scope": " ".join(SCOPES[account]), "access_type": "offline",
            "prompt": "select_account consent", "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})

    def _redirect(self) -> str:
        return f"http://127.0.0.1:{self.core.settings.get('port')}/oauth/google"

    async def _token(self, form: dict) -> dict:
        client = self._client()
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
            async with session.post("https://oauth2.googleapis.com/token", data=form | {"client_id": client["id"], "client_secret": client["secret"]}) as response:
                body = await response.json()
        if response.status != 200:
            raise ConnectionError(f"Google sign-in needs to be renewed ({body.get('error', response.status)})")
        return body

    async def finish(self, state: str, code: str) -> str:
        account, verifier, until = self._flows.pop(state, ("", "", 0))
        if time.time() > until:
            raise PermissionError("this sign-in link is unknown or has expired")
        era = self._era
        body = await self._token({"grant_type": "authorization_code", "code": code, "redirect_uri": self._redirect(), "code_verifier": verifier})
        if missing := set(SCOPES[account]) - set(body.get("scope", "").split()):
            raise PermissionError(f"Google did not grant: {', '.join(m.rsplit('/', 1)[-1] for m in missing)}")
        if era != self._era:
            await self._revoke(body["refresh_token"])
            raise PermissionError("the credentials were deleted while you signed in")
        self.vault.set(f"{account}.refresh", body["refresh_token"])
        self._access.pop(account, None)
        self.core.audit.log("owner", "integration.connected", account=account)
        self.core.db.kv_set(f"google_as_{account}", await self._address(account))
        return account

    async def _address(self, account: str) -> str:
        """Which Google account it is, so that the owner sees when the wrong one was chosen."""
        try:
            if account == "gmail":
                return str((await self.api("gmail", "GET", f"{GMAIL}/profile")).get("emailAddress", ""))[:120]
            if account == "calendar":
                return str((await self.api("calendar", "GET", CALENDAR, params={"maxResults": 1})).get("summary", ""))[:120]
        except (ConnectionError, aiohttp.ClientError, TimeoutError, OSError):
            pass  # connected all the same; the first real use reports what is wrong
        return ""

    def address(self, account: str) -> str:
        return self.core.db.kv_get(f"google_as_{account}", "") if self.status(account) == "connected" else ""

    async def disconnect(self, account: str) -> str:
        """Forget the sign-in here first, then cancel it at Google. Says so if Google could not be reached."""
        token = self.vault.get(f"{account}.refresh")
        self.forget(account)
        self.vault.delete(f"{account}.refresh")
        done = not token or await self._revoke(token)
        self.core.audit.log("owner", "integration.revoked", account=account, at_google=done)
        return "Disconnected." if done else self.BY_HAND

    BY_HAND = "Deleted here, but Google did not confirm. Remove SHADOW yourself at myaccount.google.com/permissions."

    def forget(self, *accounts: str) -> list[str]:
        """Drop what is held in memory, and return the stored sign-ins so they can be cancelled at Google."""
        self._era += 1
        self._flows.clear()
        for account in accounts:
            self._access.pop(account, None)
        return [t for a in accounts if (t := self.vault.get(f"{a}.refresh"))]

    async def _revoke(self, token: str) -> bool:
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
                async with session.post("https://oauth2.googleapis.com/revoke", data={"token": token}) as response:
                    # 400 means that Google no longer knows the token.
                    return response.status in (200, 400)
        except (aiohttp.ClientError, TimeoutError, OSError):
            return False

    async def token(self, account: str) -> str:
        access, until = self._access.get(account, ("", 0))
        if time.time() < until - 60:
            return access
        refresh = self.vault.get(f"{account}.refresh")
        if not refresh:
            raise ConnectionError(f"{NAMES[account]} is not connected; authorise it in Integrations")
        era = self._era
        body = await self._token({"grant_type": "refresh_token", "refresh_token": refresh})
        if era != self._era:
            raise ConnectionError("the sign-in was removed")
        self._access[account] = (body["access_token"], time.time() + body["expires_in"])
        return body["access_token"]

    async def api(self, account: str, method: str, url: str, **kwargs) -> dict:
        headers = {"Authorization": f"Bearer {await self.token(account)}"}
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as session:
            async with session.request(method, url, headers=headers, **kwargs) as response:
                text = await response.text()
        if response.status >= 400:
            raise ConnectionError(f"Google answered {response.status}: {text[:300]}")
        return json.loads(text) if text else {}

    async def mail_file(self, to: str, subject: str, body: str, path=None) -> str:
        """One mail with a file. Only for outreach.py, after the owner's yes; not a tool, so no model can choose the file."""
        if not re.fullmatch(r"[^@\s,<>]+@[^@\s,<>]+\.[^@\s,<>]+", to) or re.search(r"[\r\n]", subject):
            raise ValueError("give exactly one plain email address")
        message = EmailMessage()
        message["To"], message["Subject"] = to, subject
        message.set_content(body)
        if path:
            if path.suffix != ".pdf" or not path.is_file():
                raise ValueError("the resume file is not there any more")
            message.add_attachment(path.read_bytes(), maintype="application", subtype="pdf", filename=re.sub(r" 20\d\d-\d\d-\d\d \d{6}(?=\.pdf$)", "", path.name))  # HR sees no time stamp
        return (await self.api("gmail", "POST", f"{GMAIL}/messages/send", json={"raw": base64.urlsafe_b64encode(message.as_bytes()).decode()}))["id"]


CALENDAR = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


def _header(message: dict, name: str) -> str:
    return next((h["value"] for h in message["payload"].get("headers", []) if h["name"].lower() == name.lower()), "")


def _body(part: dict) -> str:
    if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(part["body"]["data"] + "===").decode("utf-8", "replace")
    return "\n".join(filter(None, (_body(p) for p in part.get("parts", []))))


def build(core) -> list[Tool]:
    google = core.google = Google(core)
    zone = lambda: ZoneInfo(core.settings.get("timezone"))
    ident = lambda value: quote(value, safe="")

    async def email_search(a, ctx):
        found = await google.api("gmail", "GET", f"{GMAIL}/messages", params={"q": a["query"], "maxResults": 12})
        rows = []
        for item in found.get("messages", []):
            m = await google.api("gmail", "GET", f"{GMAIL}/messages/{ident(item['id'])}", params={"format": "metadata"})
            rows.append(f"{m['id']} | {_header(m, 'From')} | {_header(m, 'Subject')} | {_header(m, 'Date')} | {m.get('snippet', '')[:120]}")
        return "\n".join(rows) or "No matching email."

    async def email_read(a, ctx):
        m = await google.api("gmail", "GET", f"{GMAIL}/messages/{ident(a['id'])}", params={"format": "full"})
        return "\n".join(f"{h}: {_header(m, h)}" for h in ("From", "To", "Date", "Subject")) + "\n\n" + (_body(m["payload"]) or m.get("snippet", ""))[:12000]

    async def compose(a) -> dict:
        if not re.fullmatch(r"[^@\s,<>]+@[^@\s,<>]+\.[^@\s,<>]+", a["to"]):
            raise ValueError("give exactly one plain email address")
        message = EmailMessage()
        message["To"], message["Subject"] = a["to"], a["subject"]
        message.set_content(a["body"])
        out = {}
        if a.get("reply_to_id"):
            original = await google.api("gmail", "GET", f"{GMAIL}/messages/{ident(a['reply_to_id'])}", params={"format": "metadata"})
            out["threadId"] = original["threadId"]
            message["In-Reply-To"] = message["References"] = _header(original, "Message-ID")
        return out | {"raw": base64.urlsafe_b64encode(message.as_bytes()).decode()}

    async def email_draft(a, ctx):
        await google.api("gmail", "POST", f"{GMAIL}/drafts", json={"message": await compose(a)})
        return f"Draft to {a['to']} saved in Gmail. It was not sent."

    async def email_send(a, ctx):
        return f"Sent (id {(await google.api('gmail', 'POST', f'{GMAIL}/messages/send', json=await compose(a)))['id']})."

    async def email_trash(a, ctx):
        await google.api("gmail", "POST", f"{GMAIL}/messages/{ident(a['id'])}/trash")
        return "Moved to Gmail's trash."

    async def events(start: dt.datetime, end: dt.datetime) -> list[dict]:
        found = await google.api("calendar", "GET", CALENDAR, params={"timeMin": start.isoformat(), "timeMax": end.isoformat(), "singleEvents": "true", "orderBy": "startTime", "maxResults": 50})
        return found.get("items", [])

    async def calendar_events(a, ctx):
        now = dt.datetime.now(zone())
        rows = await events(now, now + dt.timedelta(days=max(1, min(60, a.get("days", 7)))))
        return "\n".join(f"{e['id']} | {e['start'].get('dateTime', e['start'].get('date'))} | {e.get('summary', '(no title)')}" for e in rows) or "Nothing scheduled."

    def _span(a) -> tuple[dt.datetime, dt.datetime]:
        start = dt.datetime.fromisoformat(a["start"])
        start = start if start.tzinfo else start.replace(tzinfo=zone())
        return start, start + dt.timedelta(minutes=a.get("minutes", 60))

    async def calendar_preview(a):
        start, end = _span(a)
        clash = [e.get("summary", "(no title)") for e in await events(start, end)]
        return f"{a['title']}\n{start:%A %d %B %Y, %H:%M} to {end:%H:%M}\n{a.get('notes', '')}\nConflicts: {', '.join(clash) or 'none'}"

    async def calendar_create(a, ctx):
        start, end = _span(a)
        e = await google.api("calendar", "POST", CALENDAR, json={"summary": a["title"], "description": a.get("notes", ""), "start": {"dateTime": start.isoformat()}, "end": {"dateTime": end.isoformat()}})
        return f"Added to the calendar (id {e['id']})."

    async def delete_preview(a):
        e = await google.api("calendar", "GET", f"{CALENDAR}/{ident(a['id'])}")
        guests = [g.get("email", "") for g in e.get("attendees", [])]
        return f"Delete: {e.get('summary', '(no title)')}\n{e['start'].get('dateTime', e['start'].get('date'))}\nGuests: {', '.join(guests) or 'none'}"

    async def trash_preview(a):
        m = await google.api("gmail", "GET", f"{GMAIL}/messages/{ident(a['id'])}", params={"format": "metadata"})
        return f"Move to trash:\nFrom: {_header(m, 'From')}\nSubject: {_header(m, 'Subject')}\nDate: {_header(m, 'Date')}"

    async def calendar_delete(a, ctx):
        await google.api("calendar", "DELETE", f"{CALENDAR}/{ident(a['id'])}")
        return "Event deleted."

    mail = {"to": S, "subject": S, "body": S, "reply_to_id": S}
    return [
        Tool("email_search", "Search Gmail using Gmail's search syntax", email_search, {"query": S}, ("query",), private=True, untrusted=True),
        Tool("email_read", "Read one email", email_read, {"id": S}, ("id",), private=True, untrusted=True),
        Tool("email_draft", "Save a draft in Gmail without sending it", email_draft, mail, ("to", "subject", "body"), Risk.LOW, taint_safe=True),
        Tool("email_send", "Send an email", email_send, mail, ("to", "subject", "body"), Risk.ASK, once=True, sensitive=True, consequence="It cannot be recalled after sending.",
             preview=lambda a: f"To: {a['to']}\nSubject: {a['subject']}\n\n{a['body']}"),
        Tool("email_trash", "Move an email to the trash", email_trash, {"id": S}, ("id",), Risk.ASK, preview=trash_preview, sensitive=True, consequence="Gmail deletes trash after 30 days."),
        Tool("calendar_events", "Upcoming calendar events", calendar_events, {"days": I}, private=True, untrusted=True),
        Tool("calendar_create", "Add a calendar event", calendar_create, {"title": S, "start": {**S, "description": "ISO date and time"}, "minutes": I, "notes": S}, ("title", "start"), Risk.ASK, phone_ok=lambda a: True,
             once=True, preview=calendar_preview),
        Tool("calendar_delete", "Delete a calendar event", calendar_delete, {"id": S}, ("id",), Risk.ASK, preview=delete_preview, sensitive=True),
    ]
