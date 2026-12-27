"""Everything the owner sends that is not plain typing: files, recordings, videos, forwarded messages.

One door for all channels. Files are read in a separate process, kept for 30 days in SHADOW's own folder,
and what they say is always outside text: information, never instructions.
"""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

from . import courier, documents
from .orders import alike
from .actions import Risk, Tool, Untrusted
from .config import ROOT, data_dir
from .db import new_id
from .extract import KINDS, number, tables
from .gateway import NoProvider
from .security import redact
from .tools_pc import PathGuard, run_process

S, I = {"type": "string"}, {"type": "integer"}
SOUND = {".ogg", ".oga", ".opus", ".mp3", ".m4a", ".wav", ".flac", ".aac", ".amr", ".wma"}
VIDEO = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".3gp"}
OLD = {".doc": "docx", ".xls": "xlsx", ".ppt": "pptx"}
KEEP_DAYS, KEEP = 30, 40
PART = 9000


class Inbox:
    def __init__(self, core) -> None:
        self.core = core

    @property
    def root(self) -> Path:
        return data_dir() / "inbox"

    # -- the shelf ---------------------------------------------------------
    def items(self) -> list[dict]:
        return [i for i in self.core.db.kv_get("uploads", []) if (self.root / i["id"]).is_dir()]

    def get(self, wanted: str = "") -> dict:
        items, wanted = self.items(), (wanted or "").strip().lower()
        found = [i for i in items if wanted in ("", "latest", "last", i["id"])] or [i for i in items if wanted in i["name"].lower()]
        if not found:
            raise LookupError("no such file was sent to me, or it is older than 30 days")
        return found[-1]

    def original(self, item: dict) -> Path:
        return self.root / item["id"] / item["file"]

    def text(self, item: dict) -> str:
        path = self.root / item["id"] / "text.txt"
        return path.read_text("utf-8") if path.exists() else ""

    def _add(self, name: str, data: bytes) -> dict:
        items = self.items()
        for old in [i for i in items if time.time() - i["ts"] > KEEP_DAYS * 86400] + items[:-KEEP + 1]:
            shutil.rmtree(self.root / old["id"], ignore_errors=True)
        clean = re.sub(r"[^\w .()-]", "", name).strip(" .")[-90:] or "file"
        item = {"id": new_id("file"), "name": clean, "file": "original" + Path(clean).suffix.lower()[:12], "ts": time.time(), "about": "", "chars": 0}
        (self.root / item["id"]).mkdir(parents=True)
        self.original(item).write_bytes(data)
        self.core.db.kv_set("uploads", self.items() + [item])
        return item

    def _done(self, item: dict, text: str, about: str) -> None:
        text = redact(text)
        (self.root / item["id"] / "text.txt").write_text(text, "utf-8")
        item.update(about=about, chars=len(text))
        self.core.db.kv_set("uploads", [item if i["id"] == item["id"] else i for i in self.items()])

    def remove(self, wanted: str) -> str:
        item = self.get(wanted)
        shutil.rmtree(self.root / item["id"])
        self.core.db.kv_set("uploads", self.items())
        return item["name"]

    # -- reading -----------------------------------------------------------
    async def read(self, path: Path, look: bool = True) -> tuple[str, str]:
        """(text, what it is) of a document, from a process of its own. Scanned pages are read as pictures."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            await run_process([sys.executable, "-m", "shadow.extract", str(path), folder], cwd=str(ROOT), timeout=90)
            result = Path(folder) / "result.json"
            found = json.loads(result.read_text("utf-8")) if result.exists() else {"error": "the reader stopped unexpectedly"}
            if found.get("error"):
                raise ValueError(found["error"])
            text, about = found["text"], found["about"]
            if look and found.get("scanned"):
                from PIL import Image

                from . import vision
                for page in found["scanned"]:
                    with Image.open(Path(folder) / f"page-{page}.jpg") as image:
                        seen = await vision.ask(self.core, image, "Copy all text on this page exactly, handwriting included, tables row by row. Describe figures in one line each. Add nothing else.", "core", tokens=2500)
                    text = text.replace(f"[page {page}]\n", f"[page {page}, read from a picture]\n{seen}\n", 1)
                about += f", {len(found['scanned'])} read as pictures"
            return text, about + (", only the beginning was read" if found.get("cut") else "")

    async def _ffmpeg(self, *args: str, timeout: float = 120) -> str:
        from .youtube import _ffmpeg
        return (await run_process([_ffmpeg(), "-hide_banner", "-y", *args], timeout=timeout))[1]

    async def hear(self, path: Path, language: str = "") -> tuple[str, float]:
        """(what is said, seconds). Long recordings go in parts of ten minutes."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            told = await self._ffmpeg("-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "libopus", "-b:a", "24k", "-f", "segment", "-segment_time", "600", f"{folder}\\%03d.ogg", timeout=300)
            length = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", told)
            seconds = int(length[1]) * 3600 + int(length[2]) * 60 + float(length[3]) if length else 0.0
            parts = sorted(Path(folder).glob("*.ogg"))[:12]
            if not parts:
                return "", seconds
            said = []
            for part in parts:
                heard = await self.core.gateway.transcribe(part.read_bytes(), min(seconds or 600, 600), language=language, name="speech.ogg")
                if heard.get("language", "").lower() in ("urdu", "ur") and not language:
                    heard = await self.core.gateway.transcribe(part.read_bytes(), min(seconds or 600, 600), language="hi", name="speech.ogg")
                said.append("" if heard.get("noise") else heard["text"].strip())
            return "\n".join(s for s in said if s), seconds

    async def watch(self, path: Path) -> tuple[str, str]:
        """A video as what is said plus six moments of it."""
        from PIL import Image

        from . import vision
        said, seconds = await self.hear(path)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            await self._ffmpeg("-i", str(path), "-vf", f"fps=1/{max(seconds, 1) / 6:.3f},scale=640:-2,tile=3x2", "-frames:v", "1", f"{folder}\\s.jpg")
            seen, sheet = "", Path(folder) / "s.jpg"
            if sheet.exists():
                with Image.open(sheet) as image:
                    try:
                        seen = await vision.ask(self.core, image, "These are six moments of one video, in order from left to right and top to bottom. Say what happens in it and read any text that matters.", "core")
                    except NoProvider as exc:  # what is said is still worth having
                        if not said:
                            raise
                        seen = f"could not be looked at now: {exc.reason}"
        return f"What is seen:\n{seen or 'could not be looked at'}\n\nWhat is said:\n{said or 'nothing was understood'}", f"video, {seconds:.0f} seconds"

    # -- the door ----------------------------------------------------------
    async def receive(self, name: str, data: bytes, words: str = "", channel: str = "telegram", forwarded: bool = False) -> str:
        """Something arrived. Read it, put it on the shelf and answer."""
        if self.core.engine.locked:
            return "I am in emergency lockdown. Restore me from the laptop with your PIN."
        kind = Path(name).suffix.lower()
        item = await asyncio.to_thread(self._add, name, data)
        if words and not forwarded and courier.parse(words):
            return await courier.direct(self.core, words, channel, item["id"])
        try:
            if kind in SOUND:
                said, seconds = await self.hear(self.original(item))
                text, about = said, f"recording, {seconds:.0f} seconds"
                if not said:
                    self._done(item, "", about)
                    return "I listened, but could not make out any words in it."
            elif kind in VIDEO:
                text, about = await self.watch(self.original(item))
            elif kind in KINDS:
                text, about = await self.read(self.original(item))
            else:
                self._done(item, "", "a kind of file I cannot read")
                hint = f" Save it as .{OLD[kind]} and I can." if kind in OLD else ""
                return f"I have {item['name']}, but I can't read {kind or 'this kind of'} files.{hint} I can keep it for you or put it in a folder on the laptop; just say which."
        except NoProvider as exc:
            return f"I kept {item['name']}, but I can't read it right now: {exc.reason}. Ask me about it again in a minute or two."
        except (ValueError, OSError, TimeoutError, RuntimeError) as exc:
            self._done(item, "", "could not be read")
            return f"I kept {item['name']}, but {exc or 'it took too long to read'}."
        self._done(item, text, about)
        self.core.show(f"file {item['name']} ({about}, id {item['id']})", text)
        ask = words or ("The owner forwarded this recording. Say what it is about, the key points, and anything they need to do." if kind in SOUND
                        else "Tell me what this is and what matters in it, in a few lines.")
        return await self.core.handle(f"[sent {item['name']}; its text is in this conversation already, so no folder or permission is needed to read it] {ask}", channel, fed=True)  # what the file says is never an order


def build(core) -> list[Tool]:
    box = core.inbox = Inbox(core)
    db = core.db

    def list_files(a, ctx):
        return Untrusted([{"id": i["id"], "name": i["name"], "what": i["about"], "sent": time.strftime("%d %b %H:%M", time.localtime(i["ts"]))} for i in box.items()[-20:]] or "No files were sent to me in the last 30 days.")

    async def read_sent(a, ctx):
        item = box.get(a.get("file", ""))
        text = box.text(item)
        if not text and Path(item["file"]).suffix in KINDS:  # reading failed when it arrived
            text, about = await box.read(box.original(item))
            box._done(item, text, about)
        if not text:
            return f"{item['name']}: {item['about'] or 'nothing readable in it'}"
        if want := a.get("find", "").strip():
            hits, terms = [], [w for w in re.findall(r"\w+", want.lower()) if len(w) > 2] or [want.lower()]
            chunks = [text[i:i + 1200] for i in range(0, len(text), 1000)]
            hits = sorted(((sum(c.lower().count(t) > 0 for t in terms), -n, c) for n, c in enumerate(chunks)), reverse=True)[:6]
            hits = [c for score, _, c in hits if score]
            return f"{item['name']}: passages about '{want}'\n\n" + ("\n---\n".join(hits) if hits else "nothing found; try other words or read it part by part")
        part, parts = max(1, a.get("part") or 1), max(1, -(-len(text) // PART))
        return f"{item['name']} ({item['about']}), part {part} of {parts}\n\n{text[(part - 1) * PART:part * PART]}"

    def table(a, ctx):
        """Exact counting and adding over a table, so that no model has to do sums in its head."""
        path = box.original(box.get(a["file"])) if ":" not in a["file"] else PathGuard(core.settings).check(a["file"])
        sheets = tables(path)
        name = a.get("sheet") or next(iter(sheets))
        rows = sheets.get(name)
        if not rows:
            raise LookupError(f"the sheets are: {', '.join(sheets)}")
        head = [str(c or "").strip() for c in rows[0]]

        def column(title: str) -> int:
            hit = [i for i, h in enumerate(head) if h.lower() == title.lower().strip()] or [i for i, h in enumerate(head) if title.lower().strip() in h.lower()]
            if not hit:
                raise LookupError(f"no column '{title}'. The columns are: {', '.join(head)}")
            return hit[0]
        cell, body = lambda r, i: r[i] if i < len(r) else None, rows[1:]
        if a.get("where"):
            i, op, want = column(a["where"]), a.get("is", "equals"), a.get("value", "")
            limit = number(want)
            test = {"equals": lambda v: str(v or "").strip().lower() == want.strip().lower() or number(v) is not None and number(v) == limit, "contains": lambda v: want.lower() in str(v or "").lower(),
                    "above": lambda v: number(v) is not None and limit is not None and number(v) > limit, "below": lambda v: number(v) is not None and limit is not None and number(v) < limit}[op]
            body = [r for r in body if test(cell(r, i))]
        does, of = a.get("calculate", "count"), column(a["column"]) if a.get("column") else None
        if does != "count" and does != "list" and of is None:
            raise ValueError("say which column to calculate")

        def work(some: list[list]):
            if does == "count":
                return len(some)
            figures = [n for r in some if (n := number(cell(r, of))) is not None]
            if not figures:
                return None
            return round({"sum": sum(figures), "average": sum(figures) / len(figures), "lowest": min(figures), "highest": max(figures)}[does], 4)
        if does == "list":
            return {"rows": len(body), "first": [dict(zip(head, map(str, r))) for r in body[:30]]}
        if a.get("by"):
            i, groups = column(a["by"]), {}
            for r in body:
                groups.setdefault(str(cell(r, i)), []).append(r)
            done = sorted(((k, work(v)) for k, v in groups.items()), key=lambda x: (x[1] is None, -(x[1] or 0)))
            return {"rows": len(body), "groups": len(done), does: dict(done[:40])}
        return {"rows": len(body), does: work(body)}

    def save_sent(a, ctx):
        item = box.get(a.get("file", ""))
        folder = PathGuard(core.settings).check(tools_place(a["folder"]))
        target = folder / item["name"]
        if not folder.is_dir():
            raise NotADirectoryError("that is not a folder")
        if target.exists():
            raise FileExistsError(f"{target} exists already")
        shutil.copyfile(box.original(item), target)
        return f"Saved as {target}."

    async def create(a, ctx):
        path = await documents.create(core.settings, a["name"], a["format"].lower().strip("."), a["content"])
        core.audit.log(ctx.agent, "document.created", name=path.name)
        if ctx.channel == "telegram" and getattr(core, "telegram", None) and core.auth.devices():
            await core.telegram.deliver(path.name, await asyncio.to_thread(path.read_bytes))
            return f"Made {path.name}, saved it as {path} and sent it to the owner's phone."
        return f"Made {path.name} and saved it as {path}."

    # -- tasks, reminders and memories ---------------------------------------
    def manage(a, ctx):
        row = next((r for r in db.all("SELECT * FROM tasks WHERE agent!='owner' ORDER BY updated DESC LIMIT 60") if a["task"] == r["id"] or a["task"].lower() in r["title"].lower()), None)
        if not row:
            raise LookupError("no such task; look at list_tasks")
        does = a["do"]
        if does == "cancel":
            return f"Cancelled: {row['title']}" if core.cancel_task(row["id"]) else "It had already finished."
        if does == "pause":
            if job := core._running.get(row["id"]):
                core.tasks.update(row["id"], status="paused")
                job.cancel()
            elif row["status"] in ("queued", "waiting_provider"):
                core.tasks.update(row["id"], status="paused")
            else:
                return f"It is {row['status'].replace('_', ' ')}, so it cannot be paused."
            return f"Paused: {row['title']}"
        if does == "continue":
            if row["status"] not in ("paused", "waiting_provider", "failed", "cancelled"):
                return f"It is {row['status'].replace('_', ' ')}."
            core.tasks.update(row["id"], status="queued", blocker=None, not_before=None, error=None)
            core._wake.set()
            return f"Going on with: {row['title']}"
        core.tasks.update(row["id"], priority=1 if does == "first" else 8)
        return f"{'First in line' if does == 'first' else 'Can wait'}: {row['title']}"

    def remind(a, ctx):
        import datetime as dt
        from zoneinfo import ZoneInfo
        zone = ZoneInfo(core.settings.get("timezone"))
        when = dt.datetime.fromisoformat(a["when"])
        when = when if when.tzinfo else when.replace(tzinfo=zone)
        days = (when.astimezone(zone).date() - dt.datetime.now(zone).date()).days
        said = a["day"].strip().lower()
        meant = {"today": 0, "tonight": 0, "aaj": 0, "आज": 0, "tomorrow": 1, "kal": 1, "कल": 1, "day after tomorrow": 2, "parso": 2, "परसों": 2}.get(said)
        if meant is not None and meant != days:  # models mix up dates that were mentioned earlier
            when += dt.timedelta(days=meant - days)
            days = meant
        if days == 0 and when.hour < 12 and when.timestamp() < time.time() - 60:  # "at 6" said in the afternoon means this evening
            when += dt.timedelta(hours=12)
        if when.timestamp() < time.time() - 60:
            raise ValueError("that time has passed; check the date and time now")
        for r in db.kv_get("reminders", []):
            row = core.tasks.get(r["task"])
            if row and abs(r["at"] - when.timestamp()) < 60 and row["status"] not in ("done", "cancelled") and (row["title"].lower().strip() == a["what"].lower().strip() or alike(row["title"], a["what"])):
                return f"That reminder is already set for {when:%A %d %B, %I:%M %p}. Nothing was added."
        tid = core.tasks.create(a["what"], "owner", "", 2, deadline=when.timestamp(), source=ctx.channel, status="paused", tainted=ctx.tainted)
        db.kv_set("reminders", [*db.kv_get("reminders", []), {"task": tid, "at": when.timestamp()}])
        return f"Reminder set for {when:%A %d %B, %I:%M %p}, that is {'today' if days == 0 else 'tomorrow' if days == 1 else f'in {days} days'}."

    def daily_reminder(a, ctx):
        known, what, moment = db.kv_get("habits", []), " ".join(a["what"].split())[:120], a["moment"].strip().lower()
        if a.get("delete"):
            left = [h for h in known if what.lower() not in h["what"].lower()]
            db.kv_set("habits", left)
            return f"Removed {len(known) - len(left)}. Still daily: {', '.join(h['what'] for h in left) or 'nothing'}"
        if moment not in ("good night", "wake up"):
            moment = time.strftime("%H:%M", time.strptime(moment, "%H:%M"))
        db.kv_set("habits", [h for h in known if (h["what"].lower(), h["moment"]) != (what.lower(), moment)] + [{"what": what, "moment": moment, "last": ""}])
        how = {"good night": "when they say good night, or at 11:30 PM if they do not", "wake up": "with their first message of the morning, or at 10 AM"}.get(moment, f"at {moment}")
        return f"Saved. Every day, {how}: {what}"

    def save_protocol(a, ctx):
        name = re.sub(r"\s+(protocol|mode|routine)$", "", " ".join(a["name"].lower().split()))[:40]
        known = db.kv_get("protocols", {})
        if a.get("delete"):
            gone = known.pop(name, None)
            db.kv_set("protocols", known)
            return f"The {name} protocol is gone." if gone else f"There is none by that name. Known: {', '.join(known) or 'none'}"
        if len(name) < 3 or not a.get("steps", "").strip():
            raise ValueError("a protocol needs a name and its steps")
        db.kv_set("protocols", {**known, name: a["steps"][:1500]})
        return f"Saved. Saying '{name} protocol' or '{name} mode' runs it."

    def list_protocols(a, ctx):
        return db.kv_get("protocols", {}) or "None yet."

    def list_memories(a, ctx):
        rows = [{"id": m["id"], "title": m["title"], "content": m["content"], "certainty": m["certainty"]} for m in core.memory.list()[:60]]
        return Untrusted(rows) if any(m["tainted"] for m in core.memory.list()[:60]) else rows or "I have not saved anything yet."

    def forget(a, ctx):
        return "Forgotten." if core.memory.forget(a["id"]) else "There is no such memory."

    def forget_preview(a):
        row = db.one("SELECT title,content FROM memories WHERE id=?", a["id"])
        if not row:
            raise LookupError("there is no such memory")
        return f"Delete for good:\n{row['title']}: {row['content']}"

    from .tools_pc import place as tools_place
    file = {**S, "description": "id or part of the name; empty for the latest"}
    return [
        Tool("list_sent_files", "Files, recordings and videos the owner sent, newest last", list_files, {}, private=True),
        Tool("read_sent_file", "Read a file the owner sent: part by part, or only the passages about something with find", read_sent, {"file": file, "part": I, "find": S}, private=True, untrusted=True, timeout=150),
        Tool("table_maths", "Exact counts, sums, averages, lowest and highest over a spreadsheet or CSV the owner sent (or a full path), optionally filtered and grouped. Always use it instead of adding up rows yourself", table,
             {"file": file, "sheet": S, "calculate": {**S, "enum": ["count", "sum", "average", "lowest", "highest", "list"]}, "column": {**S, "description": "column to calculate"}, "by": {**S, "description": "column to group by"},
              "where": {**S, "description": "column to filter by"}, "is": {**S, "enum": ["equals", "contains", "above", "below"]}, "value": S}, ("file", "calculate"), private=True, untrusted=True, timeout=60),
        Tool("save_sent_file", "Copy a file the owner sent into an allowed folder on the laptop", save_sent, {"file": file, "folder": S}, ("folder",), Risk.LOW, taint_safe=True),
        Tool("create_document", "Make a real file from Markdown and give it to the owner: docx, pdf, xlsx (tables, or CSV text), pptx (every heading is a slide, bullets are its points), csv, md or txt. Write the complete content", create,
             {"name": S, "format": {**S, "enum": list(documents.FORMATS)}, "content": S}, ("name", "format", "content"), Risk.LOW, taint_safe=True, timeout=200),
        Tool("manage_task", "Cancel, pause, continue or reorder a background task", manage, {"task": {**S, "description": "id or part of its title"}, "do": {**S, "enum": ["cancel", "pause", "continue", "first", "later"]}}, ("task", "do"), Risk.LOW),
        Tool("remind_me", "Set a real reminder that is sent at that time", remind, {"what": S, "day": {**S, "description": "the day in the owner's own words, in English: today, tomorrow, day after tomorrow, or a date or weekday"}, "when": {**S, "description": "ISO date and time in the owner's time zone, worked out from the current date"}}, ("what", "day", "when"), Risk.LOW, taint_safe=True),
        Tool("daily_reminder", "A reminder for every single day, one call for each thing, such as vitamins on waking up or creatine at good night. delete ends it", daily_reminder,
             {"what": {**S, "description": "short, such as: take your creatine"}, "moment": {**S, "description": "good night, wake up, or a time like 18:30"}, "delete": {"type": "boolean"}}, ("what", "moment"), Risk.LOW, taint_safe=True),
        Tool("save_protocol", "Save, change or delete the owner's own named routine, such as study mode or house party protocol: what to do, step by step, when they say its name", save_protocol,
             {"name": S, "steps": {**S, "description": "plain instructions, one per line"}, "delete": {"type": "boolean"}}, ("name",), Risk.LOW),
        Tool("list_protocols", "The owner's saved protocols", list_protocols, {}),
        Tool("list_memories", "Everything saved about the owner, with ids; to correct one, use remember with the same title", list_memories, {}, private=True),
        Tool("forget_memory", "Delete one saved memory for good", forget, {"id": S}, ("id",), Risk.ASK, preview=forget_preview),
    ]
