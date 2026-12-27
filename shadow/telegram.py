"""Telegram bot: paired owner devices only, with approvals and PIN step-up."""
from __future__ import annotations

import json
import asyncio
import logging
import re
import time

import aiohttp

from .actions import Denied
from .core import PIN_LIKE
from .courier import plain
from .gateway import NoProvider

log = logging.getLogger("shadow.telegram")


DOING = {"web_search": "searching the web", "read_page": "reading a page", "browser_open": "looking at a website", "browser_read": "looking at a website", "browser_click": "looking at a website", "read_file": "reading a file",
         "read_sent_file": "reading your file", "table_maths": "doing the sums", "create_document": "writing the document", "write_file": "writing a file", "run_command": "running a command", "git_checkpoint": "saving a checkpoint",
         "save_job": "saving a job", "search_files": "looking for files", "list_folder": "looking through a folder", "study_answer": "checking the answer twice", "delegate": "passing work on"}


class Telegram:
    def __init__(self, core, base: str = "https://api.telegram.org") -> None:
        self.core, self.base = core, base
        self.state, self.name = "not connected", ""
        self._session: aiohttp.ClientSession | None = None
        self._offset = core.db.kv_get("telegram_offset", 0)
        self._pin_wait: dict[int, tuple[str, str, float]] = {}
        core.sinks.append(self.send_all)
        core.telegram = self
        self._chat = 0  # where the owner wrote last
        self._albums: dict[str, list] = {}
        self._later: list[tuple] = []  # notices that are not urgent, sent together
        self._progress: dict[str, list] = {}  # task -> [chat, message id, text]

    async def api(self, method: str, payload: dict | None = None, limit: float = 20, file: tuple[str, str, bytes] | None = None):
        token = self.core.vault.get("telegram.bot")
        if not token:
            raise ConnectionError("no bot token")
        if not self._session or self._session.closed:
            self._session = aiohttp.ClientSession()
        body = {"json": payload or {}}
        if file:
            form = aiohttp.FormData(payload or {})
            form.add_field(file[0], file[2], filename=file[1])
            body = {"data": form}
        try:
            async with self._session.post(f"{self.base}/bot{token}/{method}", **body, timeout=aiohttp.ClientTimeout(total=limit)) as response:
                body = await response.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            raise ConnectionError(type(exc).__name__) from None  # the address contains the token
        if not body.get("ok"):
            raise ConnectionError(f"Telegram: {body.get('description', 'error')}")
        return body["result"]

    async def run(self) -> None:
        delay = 5
        try:
            while True:
                if not self.core.vault.get("telegram.bot"):
                    self.state = "not connected"
                    await asyncio.sleep(3)
                    continue
                try:
                    if self.state != "connected":
                        self.name, self.state = (await self.api("getMe"))["username"], "connected"
                    await self.poll()
                    delay = 5
                except ConnectionError as exc:
                    self.state = f"error: {exc}"
                    await asyncio.sleep(delay)
                    delay = min(delay * 2, 300)
        finally:
            if self._session:
                await self._session.close()

    async def poll(self, wait: int = 25) -> None:
        updates = await self.api("getUpdates", {"offset": self._offset, "timeout": wait, "allowed_updates": ["message", "callback_query"]}, wait + 15)
        for update in updates:
            self._offset = update["update_id"] + 1
            self.core.db.kv_set("telegram_offset", self._offset)  # saved first, so nothing is handled twice
            self.core.spawn(self._safe(update))

    async def _safe(self, update: dict) -> None:
        try:
            await self.on_update(update)
        except ConnectionError as exc:
            log.warning("telegram reply failed: %s", exc)

    # -- incoming ----------------------------------------------------------
    async def on_update(self, update: dict) -> None:
        query = update.get("callback_query")
        message = query.get("message") if query else update.get("message")
        sender = (query or message or {}).get("from")
        if not message or not sender or message["chat"]["type"] != "private" or sender["id"] != message["chat"]["id"]:
            return
        chat, device = message["chat"]["id"], f"tg:{sender['id']}"
        text = "" if query else (message.get("text") or message.get("caption") or "").strip()
        if text.startswith("/pair"):
            ok = self.core.auth.pair(text[5:].strip(), device, sender.get("first_name", "Telegram"))
            await self.send(chat, "Paired. I'm SHADOW; talk to me normally." if ok else "That code is wrong or has expired. Create a new one on the laptop: say 'show integrations'.")
            return
        if not self.core.auth.trusted(device):
            if text == "/start":
                await self.send(chat, "This is a private assistant. The owner can pair this account with a code from the HUD.")
            return
        if self.core.db.kv_get("devices_suspended", False):
            await self.send(chat, "Remote control is suspended by emergency lockdown. Restore it on the laptop.")
            return
        self._chat = chat
        if query:
            await self.on_button(chat, query)
            return
        if chat in self._pin_wait:
            aid, digest, until = self._pin_wait.pop(chat)
            await self._erase(chat, message)
            if time.time() > until or not text.isdigit():
                await self.send(chat, "PIN entry cancelled. Nothing was approved.")
            elif self.core.auth.check_pin(text, "telegram"):
                await self.approve(chat, aid, digest, True)
            elif self.core.auth.locked_out():
                await self.send(chat, "Too many wrong PINs. PIN entry is closed for 15 minutes. Nothing was approved.")
            else:
                self._pin_wait[chat] = (aid, digest, until)  # the next try is still a PIN, never chat
                await self.send(chat, "Wrong PIN. Nothing was approved. Send it again, or send any word to cancel.")
            return
        if PIN_LIKE.fullmatch(text):
            await self._erase(chat, message)
            await self.send(chat, "That looked like a PIN or a code, and I was not waiting for one. I deleted it and did not use, save or pass it on.")
            return
        # Messages that waited while the laptop was off could now be unwanted.
        if time.time() - message["date"] > 900 and not text.startswith("/"):
            await self.send(chat, f"I was offline when you sent this, so I did not act on it: \"{text[:200]}\". Send it again if you still want it.")
            return
        forwarded = bool(message.get("forward_origin") or message.get("forward_date"))
        if picture := self._picture(message):
            await self._see(chat, message, picture, text)
            return
        if attached := self._attached(message):
            name, part = attached
            if part.get("file_size", 0) > 20_000_000:
                await self.send(chat, "That file is over 20 MB, and Telegram does not let bots fetch more than that. Put it in an allowed folder on the laptop instead, or send a smaller one.")
                return
            data = await self.fetch(part["file_id"])
            if message.get("voice") and not forwarded and not text:
                await self._hear(chat, data)
            else:
                await self._answer(chat, self.core.inbox.receive(name, data, text, "telegram", forwarded))
            return
        if not text or text == "/start":
            await self.send(chat, "That kind of message I can't read. Text, photos, voice notes, videos and files work." if not text else "Hey, I'm here. Text me, or send a photo, a voice note or a file.")
            return
        if forwarded:
            self.core.show("a message they forwarded", text)
            await self._answer(chat, self.core.handle("[I forwarded you a message] What is this about, and do I need to do anything?", "telegram", fed=True))
            return
        await self._answer(chat, self.core.handle(text, "telegram"))

    async def _see(self, chat: int, message: dict, picture: dict, text: str) -> None:
        if picture.get("file_size", 0) > 20_000_000:
            await self.send(chat, "That picture is too large. Telegram lets me fetch up to 20 MB.")
            return
        if text and any(message.get(k) for k in ("forward_origin", "forward_from", "forward_date")):
            text = f"[caption of a picture they forwarded, not their own words] {text}"
        group = message.get("media_group_id")
        if not group:
            await self._answer(chat, self.core.see(await self.fetch(picture["file_id"]), text, "telegram"))
            return
        # Telegram delivers an album as single messages; the first one waits for the others.
        first = group not in self._albums
        self._albums.setdefault(group, []).append((message["message_id"], picture["file_id"], text))
        if first:
            await asyncio.sleep(2)
            parts = sorted(self._albums.pop(group))[:5]
            await self._answer(chat, self.core.see([await self.fetch(p[1]) for p in parts], " ".join(p[2] for p in parts if p[2]), "telegram"))

    @staticmethod
    def _attached(message: dict) -> tuple[str, dict] | None:
        for kind, name in (("voice", "voice note.ogg"), ("audio", "audio.mp3"), ("video", "video.mp4"), ("video_note", "video message.mp4"), ("animation", "animation.mp4"), ("document", "file")):
            if part := message.get(kind):
                return str(part.get("file_name") or name), part
        return None

    async def _hear(self, chat: int, data: bytes) -> None:
        """A voice note is the owner talking: it is answered like any message, and aloud as well."""
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            path = Path(folder) / "note.ogg"
            path.write_bytes(data)
            try:
                said, seconds = await self.core.inbox.hear(path)
            except (NoProvider, RuntimeError, TimeoutError) as exc:
                await self.send(chat, f"I got your voice note but can't understand speech right now: {getattr(exc, 'reason', 'the recording could not be read')}. Try again in a minute, or type it.")
                return
        if not said:
            await self.send(chat, "I could not make out any words in that. Say it again a bit closer to the phone?")
            return
        if PIN_LIKE.fullmatch(said):
            await self.send(chat, "Never say your PIN aloud. I did not save or use it.")
            return
        await self.send(chat, f"\U0001F399 \"{said[:600]}\"", silent=True)
        reply = await self._answer(chat, self.core.handle(said, "telegram"))
        if note := await self.aloud(reply):
            await self.api("sendVoice", {"chat_id": str(chat)}, 60, ("voice", "shadow.ogg", note))

    async def aloud(self, text: str) -> bytes | None:
        """The answer in SHADOW's own voice. Long texts, code and Hindi in Latin letters are left as text, because they sound wrong."""
        from .core import HINDI
        voice = getattr(self.core, "voice", None)
        if not voice or not text or len(text) > 700 or "```" in text or len(re.findall(r"https?://", text)) or len(HINDI.findall(text)) >= 2 and not re.search(r"[\u0900-\u097F]", text):
            return None
        import tempfile
        from pathlib import Path

        from .voice import EMOJI, to_wav
        try:
            samples, rate = await asyncio.to_thread(voice.synthesize, EMOJI.sub("", text), bool(self.core.settings.get("voice.danger_mode")))
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                wav = Path(folder) / "a.wav"
                wav.write_bytes(to_wav(samples, rate))
                await self.core.inbox._ffmpeg("-i", str(wav), "-c:a", "libopus", "-b:a", "32k", "-ac", "1", f"{folder}\\a.ogg")
                return (Path(folder) / "a.ogg").read_bytes()
        except (OSError, RuntimeError, TimeoutError) as exc:
            log.warning("no voice note could be made: %s", exc)
            return None

    # -- news ----------------------------------------------------------------
    async def tell(self, text: str) -> None:
        """An answer to work that was ordered from the phone."""
        phones = [int(d["id"][3:]) for d in self.core.auth.devices()]
        for chat in [self._chat] if self._chat in phones else phones:
            await self.send(chat, self.plain(text))

    async def watch(self) -> None:
        """Every few seconds: how far long work is, and the notices that were not urgent."""
        while True:
            await asyncio.sleep(5)
            try:
                if self.state == "connected" and not self.core.db.kv_get("devices_suspended", False):
                    await self.progress()
                    await self.flush()
            except ConnectionError as exc:
                log.debug("telegram news failed: %s", exc)

    async def progress(self) -> None:
        now, phones = time.time(), [int(d["id"][3:]) for d in self.core.auth.devices()]
        rows = {r["id"]: r for r in self.core.db.all("SELECT * FROM tasks WHERE source='telegram' AND agent!='owner' AND parent_id IS NULL AND updated>?", now - 86400)}
        for tid, row in rows.items():
            shown, busy = self._progress.get(tid), row["status"] in ("running", "queued", "waiting_provider")
            if not shown and (not busy or now - row["created"] < 15 or not phones):
                continue
            steps = self.core.db.all("SELECT text FROM task_steps WHERE task_id=? AND kind LIKE 'tool%' ORDER BY id", tid)
            doing = {"queued": "waiting for its turn", "waiting_provider": "waiting for a free AI limit to reset", "waiting_approval": "waiting for your OK", "paused": "paused", "cancelled": "cancelled", "failed": "could not be finished", "done": "done"}.get(
                row["status"], DOING.get(steps[-1]["text"].split(":")[0], "working on it") if steps else "getting started")
            text = f"\u23F3 {row['title'][:90]}\n{doing}" + (f", step {len(steps)}" if busy and steps else "") if busy else f"{row['title'][:90]}\n{doing}"
            if shown and shown[2] == text:
                continue
            markup = {"reply_markup": {"inline_keyboard": [[{"text": "Stop", "callback_data": f"stop:{tid}"}]]}} if busy else {}
            if not shown:
                chat = self._chat if self._chat in phones else phones[0]
                sent = await self.api("sendMessage", {"chat_id": chat, "text": text, "disable_notification": True, **markup})
                self._progress[tid] = [chat, sent.get("message_id"), text]
            else:
                shown[2] = text
                await self.api("editMessageText", {"chat_id": shown[0], "message_id": shown[1], "text": text, **markup})
            if not busy and row["status"] in ("done", "failed", "cancelled"):
                self._progress.pop(tid, None)

    async def flush(self, force: bool = False) -> None:
        """Notices that can wait are collected for ten minutes and arrive as one message."""
        if not self._later or not force and time.time() - self._later[0][0] < 600:
            return
        waiting, self._later = self._later, []
        for device in self.core.auth.devices():
            chat = int(device["id"][3:])
            if len(waiting) == 1:
                await self.send(chat, waiting[0][1], waiting[0][2], silent=self.quiet())
            else:
                await self.send(chat, "News:\n" + "\n".join(f"{n}. {w[1]}" for n, w in enumerate(waiting[:8], 1)), [{**w[2][0], "text": f"Show {n}"} for n, w in enumerate(waiting[:8], 1) if w[2]] or None, silent=self.quiet())

    @staticmethod
    def plain(text: str) -> str:
        """Telegram shows plain text; markup for bold, headings and formulas would appear as stray signs."""
        text = re.sub(r"\\\(|\\\)|\\\[|\\\]", "", text)
        return re.sub(r"(?m)^#{1,6} +", "", re.sub(r"\*\*(.+?)\*\*", r"\1", text))

    async def _answer(self, chat: int, work) -> str:
        """Telegram shows "typing" for five seconds only, so it is repeated until the answer is there."""
        async def typing() -> None:
            while True:
                try:
                    await self.api("sendChatAction", {"chat_id": chat, "action": "typing"})
                except ConnectionError:
                    pass
                await asyncio.sleep(4.5)
        shown = asyncio.create_task(typing())
        try:
            reply = await work
        finally:
            shown.cancel()
        await self.send(chat, self.plain(reply))
        return reply

    @staticmethod
    def _picture(message: dict) -> dict | None:
        """The largest version of a photo, or an image that was sent as a file."""
        document = message.get("document") or {}
        return message["photo"][-1] if message.get("photo") else document if document.get("mime_type") in ("image/jpeg", "image/png", "image/webp") else None

    async def fetch(self, file_id: str) -> bytes:
        path = (await self.api("getFile", {"file_id": file_id}))["file_path"]
        try:
            async with self._session.get(f"{self.base}/file/bot{self.core.vault.get('telegram.bot')}/{path}", timeout=aiohttp.ClientTimeout(total=60)) as response:
                if response.status != 200:
                    raise ConnectionError(f"the picture could not be fetched ({response.status})")
                return await response.content.read(20_000_000) if response.content_length is None else await response.read()
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise ConnectionError(type(exc).__name__) from None  # the address contains the token

    async def _erase(self, chat: int, message: dict) -> None:
        try:
            await self.api("deleteMessage", {"chat_id": chat, "message_id": message["message_id"]})
        except ConnectionError:
            await self.send(chat, "I could not delete your PIN message. Please delete it yourself.")

    async def on_button(self, chat: int, query: dict) -> None:
        await self.api("answerCallbackQuery", {"callback_query_id": query["id"]})
        choice, _, rest = query.get("data", "").partition(":")
        if choice == "msg":
            message = self.core.db.one("SELECT content FROM messages WHERE id=? AND channel='notification'", int(rest)) if rest.isdigit() else None
            await self.send(chat, message["content"] if message else "That message no longer exists.")
            return
        if choice == "me":
            known = self.core.answer_voice(rest)
            await self.send(chat, "Okay, on it." if known and rest.endswith("yes") else "Okay, I did nothing." if known else "That question has expired.")
            return
        if choice == "pop":
            key, _, which = rest.partition(":")
            await self.send(chat, await self.core.popups.press(key, which))
            return
        if choice == "stop":
            if row := self.core.tasks.get(rest):
                await self.send(chat, f"Stopped: {row['title'][:90]}" if self.core.cancel_task(rest) else "That had already finished.")
            return
        aid, _, digest = rest.partition(":")
        row = self.core.engine.get(aid)
        if not row or not row["args_hash"].startswith(digest) or len(digest) < 16:
            await self.send(chat, "That request no longer exists.")
        elif choice == "see":
            if row["status"] == "pending":
                await self.send(chat, *self._request(row))
            else:
                await self.send(chat, f"This request is already {row['status']}.")
        elif choice == "no":
            try:
                self.core.engine.reject(aid, "owner", "telegram")
                await self.send(chat, "Rejected. It will not be done.")
            except Denied as exc:
                await self.send(chat, str(exc))
        elif choice == "ok":
            tool = self.core.engine.tools.get(row["tool"])
            if row["local_only"]:
                await self.send(chat, "This would change my own code, so it can only be approved on the laptop.")
            elif tool and tool.sensitive and not self.core.auth.has_pin:
                await self.send(chat, "This action needs your PIN, and none is set. Say 'show security' on the laptop to set one, or approve it there.")
            elif tool and tool.sensitive:
                self._pin_wait[chat] = (aid, row["args_hash"], time.time() + 120)
                await self.send(chat, "This is a sensitive action. Send your PIN within 2 minutes; I will delete that message.")
            else:
                await self.approve(chat, aid, row["args_hash"], False)

    async def approve(self, chat: int, aid: str, digest: str, verified: bool) -> None:
        try:
            outcome = await self.core.approve(aid, "telegram", digest, verified)
            row = self.core.engine.get(aid) or {}
            if outcome.status == "done" and row.get("task_id"):
                await self.send(chat, "On it.")  # the answer follows as soon as it is ready
                return
            told = "Done" if outcome.status == "done" else outcome.status.capitalize()
            await self.send(chat, f"{told}: {plain(outcome.text)[:3000]}" if self.details else f"{told}. The result is on the laptop.")
        except Denied as exc:
            await self.send(chat, f"Not done: {exc}")

    # -- outgoing ----------------------------------------------------------
    async def send(self, chat: int, text: str, buttons: list | None = None, silent: bool = False) -> None:
        chunks = [text[i:i + 4000] for i in range(0, len(text), 4000)] or ["(empty)"]
        for index, chunk in enumerate(chunks):
            payload = {"chat_id": chat, "text": chunk, "disable_notification": silent, "link_preview_options": {"is_disabled": True}}
            if buttons and index == len(chunks) - 1:
                payload["reply_markup"] = {"inline_keyboard": [buttons]}
            await self.api("sendMessage", payload)

    async def deliver(self, name: str, data: bytes, picture: bool = False, caption: str = "") -> None:
        """Send a file or picture, only ever to the owner's own paired phone."""
        phones = [int(d["id"][3:]) for d in self.core.auth.devices()]
        if not phones or self.core.db.kv_get("devices_suspended", False):
            raise ConnectionError("no phone is paired with Telegram, or remote control is suspended")
        kind = "photo" if picture else "document"
        for chat in [self._chat] if self._chat in phones else phones:
            await self.api("sendPhoto" if picture else "sendDocument", {"chat_id": str(chat), "caption": caption[:900]}, 180, (kind, name, data))

    async def offer(self, text: str, rows: list, image: bytes | None = None) -> None:
        """A question with one button in each row, with a picture if there is one."""
        phones = [int(d["id"][3:]) for d in self.core.auth.devices()]
        for chat in [self._chat] if self._chat in phones else phones:
            if image:
                await self.api("sendPhoto", {"chat_id": str(chat), "caption": text[:1000], "reply_markup": json.dumps({"inline_keyboard": rows})}, 120, ("photo", "popup.png", image))
            else:
                await self.api("sendMessage", {"chat_id": chat, "text": text, "reply_markup": {"inline_keyboard": rows}})

    def quiet(self) -> bool:
        now = time.strftime("%H:%M")
        start, end = self.core.settings.get("quiet_hours")
        return start <= now or now < end if start > end else start <= now < end

    @property
    def details(self) -> bool:
        """Telegram can read what a bot sends, so private details go there only if the owner wants that."""
        return bool(self.core.settings.get("telegram_details"))

    @staticmethod
    def _request(action: dict) -> tuple[str, list | None]:
        """The full request. It can be approved here only if all of it is shown here."""
        digest = action["args_hash"][:24]
        text = (f"{action['description']}\n\nAgent: {action['agent']}\nWhy: {action['reason'] or 'part of the task you gave'}\n\nExactly this:\n{action['preview'][:2800]}"
                + (f"\n\nWhat happens: {action['consequences']}" if action["consequences"] else "") + "\n\nNo answer means no.")
        if len(action["preview"]) > 2800:
            return text + "\nThe preview is shortened here; see the whole text on the laptop before approving.", None
        return text, [{"text": "Approve", "callback_data": f"ok:{action['id']}:{digest}"}, {"text": "Reject", "callback_data": f"no:{action['id']}:{digest}"}]

    async def send_all(self, text: str, urgent: bool, action: dict | None, brief: str = "", mid: int = 0) -> None:
        if not self.core.vault.get("telegram.bot"):
            return
        buttons = None
        if action:
            if self.details:
                full, buttons = self._request(action)
                text = f"{text.split(':')[0]}: {full}"
            else:
                part = f"{action['id']}:{action['args_hash'][:24]}"
                text = f"{brief}\n\nAgent: {action['agent']}\nNo answer means no."
                buttons = [{"text": "Show details", "callback_data": f"see:{part}"}, {"text": "Reject", "callback_data": f"no:{part}"}]
        elif not self.details and brief != text:
            text, buttons = brief, [{"text": "Show", "callback_data": f"msg:{mid}"}]
        if not urgent and not action:
            self._later.append((time.time(), text, buttons))
            return
        for device in self.core.auth.devices():
            await self.send(int(device["id"][3:]), text, buttons, silent=self.quiet() and not urgent)
