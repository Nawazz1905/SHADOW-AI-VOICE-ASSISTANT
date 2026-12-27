"""Local backups, retention, full export and staged restore.

Backups live on the same SSD, so they do not protect against the drive failing.
Credentials are deliberately left out: a wiped key must never come back.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
import sqlite3
from pathlib import Path

from .config import data_dir
from .db import MIGRATIONS, Database

EXPORT_TABLES = ("memories", "messages", "tasks", "task_deps", "task_steps", "actions", "grants", "audit", "nodes", "edges",
                 "projects", "workouts", "body", "jobs", "people", "plan", "plan_marks", "dates", "counts", "cards", "board", "board_marks")


def _sha(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


class Backups:
    def __init__(self, db: Database | None, settings_path: Path, folder: Path | None = None) -> None:
        self.db, self.settings_path = db, settings_path
        self.folder = folder or data_dir() / "backups"
        self.folder.mkdir(parents=True, exist_ok=True)

    def create(self, now: dt.datetime | None = None) -> Path:
        now = now or dt.datetime.now()
        while (final := self.folder / now.strftime("%Y%m%d-%H%M%S")).exists():
            now += dt.timedelta(seconds=1)
        work = self.folder / f".partial-{final.name}"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        target = sqlite3.connect(work / "shadow.db")
        try:
            with self.db._lock:
                self.db.conn.backup(target)
        finally:
            target.close()
        if self.settings_path.exists():
            shutil.copy2(self.settings_path, work / "settings.json")
        files = {f.name: _sha(f) for f in work.iterdir()}
        (work / "manifest.json").write_text(json.dumps({"created": now.isoformat(), "files": files}), "utf-8")
        if problem := self.validate(work):
            shutil.rmtree(work)
            raise RuntimeError(f"backup failed its check: {problem}")
        work.rename(final)
        return final

    def validate(self, folder: Path) -> str | None:
        """Return None when the backup is usable, otherwise the reason it is not."""
        try:
            files = json.loads((folder / "manifest.json").read_text("utf-8"))["files"]
            if "shadow.db" not in files:
                return "no database in backup"
            for name, digest in files.items():
                if Path(name).name != name or _sha(folder / name) != digest:
                    return f"{name} is damaged"
            conn = sqlite3.connect(f"{(folder / 'shadow.db').resolve().as_uri()}?mode=ro&immutable=1", uri=True)
            try:
                if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    return "database integrity check failed"
                if not 0 < conn.execute("PRAGMA user_version").fetchone()[0] <= len(MIGRATIONS):
                    return "unsupported database version"
            finally:
                conn.close()
        except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
            return str(exc)
        return None

    def list(self) -> list[Path]:
        found = []
        for path in self.folder.iterdir():
            try:
                dt.datetime.strptime(path.name, "%Y%m%d-%H%M%S")
            except ValueError:
                continue
            found.append(path)
        return sorted(found, reverse=True)

    def prune(self) -> list[Path]:
        """Keep the latest valid backup of the 7 newest days and 4 newest weeks."""
        good = [p for p in self.list() if self.validate(p) is None]
        if not good:
            return []
        days, weeks, keep = set(), set(), set()
        for path in good:
            when = dt.datetime.strptime(path.name, "%Y%m%d-%H%M%S")
            if when.date() not in days and len(days) < 7:
                days.add(when.date())
                keep.add(path)
            week = when.isocalendar()[:2]
            if week not in weeks and len(weeks) < 4:
                weeks.add(week)
                keep.add(path)
        removed = [p for p in good if p not in keep]
        for path in removed:
            shutil.rmtree(path)
        return removed

    def purge(self) -> int:
        """Replace every older copy of the data by one fresh, checked backup, so that deleted text is gone from them too."""
        fresh, base = self.create(), data_dir()
        old = [p for p in self.list() if p != fresh] + [p for name in ("pre-migration-v*.db", "before-restore-*", "restore-rejected-*") for p in base.glob(name)]
        for path in old:
            shutil.rmtree(path) if path.is_dir() else path.unlink()
        return len(old)

    def export(self, target: Path) -> Path:
        """Write all personal data as readable JSON. Never includes credentials."""
        settings = json.loads(self.settings_path.read_text("utf-8")) if self.settings_path.exists() else {}
        with self.db.tx():
            tables = {name: self.db.all(f"SELECT * FROM {name}") for name in EXPORT_TABLES}
        with target.open("x", encoding="utf-8") as handle:
            json.dump({"format": 1, "exported": dt.datetime.now().isoformat(), "settings": settings, "tables": tables}, handle, ensure_ascii=False, indent=1)
        return target

    def stage_restore(self, folder: Path) -> None:
        """Schedule a restore; it is applied at next start, before the database opens."""
        if problem := self.validate(folder):
            raise ValueError(f"cannot restore: {problem}")
        staged, work = data_dir() / "restore-pending", data_dir() / ".restore-partial"
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(staged, ignore_errors=True)
        shutil.copytree(folder, work)
        work.rename(staged)  # it appears only when complete


# What the owner has decided about access since the backup was made. A restore must not undo it.
_KEEP_KV = ("pin", "pin_tries", "lockdown", "devices_suspended", "guest_mode", "telegram_offset")
_KEEP_SETTINGS = ("authorised_folders", "providers", "paused_agents", "webcam_enabled", "location_enabled", "voice")


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _carry_over(current: Path, prepared: Path) -> bool:
    """Bring today's access decisions into the restored database. False: today's could not be read."""
    Database(prepared).close()  # brings an older backup up to date
    new = sqlite3.connect(prepared, isolation_level=None)
    old = None
    try:
        new.execute("BEGIN IMMEDIATE")
        # Standing permissions and open approvals belong to the past. Phones stay only if they are trusted today.
        new.execute("UPDATE grants SET revoked=strftime('%s','now') WHERE revoked IS NULL")
        new.execute("UPDATE actions SET status='expired' WHERE status IN ('pending','approved')")
        new.execute("UPDATE devices SET revoked=strftime('%s','now') WHERE revoked IS NULL")
        new.execute("DELETE FROM kv WHERE key='pairing'")
        new.execute("SAVEPOINT today")
        try:
            if not current.exists():
                raise sqlite3.DatabaseError("missing")
            old = sqlite3.connect(current)
            if old.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("damaged")
            for key in _KEEP_KV:
                row = old.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
                new.execute("DELETE FROM kv WHERE key=?", (key,))
                if row:
                    new.execute("INSERT INTO kv VALUES(?,?)", (key, row[0]))
            for table in ("devices", "actions"):  # finished actions are kept so that nothing is sent twice
                names = sorted(_columns(old, table) & _columns(new, table))
                verb, where = ("REPLACE", "") if table == "devices" else ("IGNORE", " WHERE status NOT IN ('pending','approved')")
                new.executemany(f"INSERT OR {verb} INTO {table}({','.join(names)}) VALUES({','.join('?' * len(names))})",
                                old.execute(f"SELECT {','.join(names)} FROM {table}{where}").fetchall())
            readable = True
        except sqlite3.Error:
            new.execute("ROLLBACK TO today")
            readable = False
        new.execute("COMMIT")
        new.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        new.execute("PRAGMA journal_mode=DELETE")
        return readable
    finally:
        new.close()
        if old:
            old.close()


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text("utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _note(base: Path, text: str) -> None:
    """Told to the owner at the next start."""
    (base / "restore-note.txt").write_text(text, "utf-8")


def apply_pending_restore(base: Path | None = None) -> Path | None:
    """Swap in a staged restore, keeping the replaced files. Safe to run again if it was interrupted."""
    base = base or data_dir()
    staged = base / "restore-pending"
    if not staged.exists():
        return None
    ready, stamp = staged / "ready.txt", f"{dt.datetime.now():%Y%m%d-%H%M%S}"
    if not ready.exists():
        if problem := Backups(None, base / "settings.json", base / "backups").validate(staged):
            staged.rename(base / f"restore-rejected-{stamp}")
            _note(base, f"The restore was not done, because the copy of the backup was damaged ({problem}). Your current data is unchanged.")
            return None
        prepared = staged / "prepared.db"
        for name in ("prepared.db", "prepared.db-wal", "prepared.db-shm"):
            (staged / name).unlink(missing_ok=True)
        shutil.copyfile(staged / "shadow.db", prepared)
        known = _carry_over(base / "shadow.db", prepared)
        if (staged / "settings.json").exists():
            now, old = _load(base / "settings.json"), _load(staged / "settings.json")
            merged = {k: v for k, v in old.items() if k not in _KEEP_SETTINGS} | {k: now[k] for k in _KEEP_SETTINGS if k in now}
            (staged / "prepared.json").write_text(json.dumps(merged, indent=2), "utf-8")
        _note(base, "The backup was restored. Your current PIN, paired phones, folders and provider choices were kept; standing permissions must be given again." if known else
              "The backup was restored. The damaged database could not be read, so the PIN is the one from the backup and phones must be paired again.")
        tmp = staged / "ready.tmp"
        tmp.write_text(f"before-restore-{stamp}", "utf-8")
        tmp.rename(ready)
    kept = base / ready.read_text("utf-8")
    kept.mkdir(exist_ok=True)
    # Each prepared file disappears from the staging folder in the same step that puts it in place,
    # so after an interruption only the missing steps are done and nothing good is moved away.
    for source, old_names in (("prepared.db", ("shadow.db-wal", "shadow.db-shm", "shadow.db")), ("prepared.json", ("settings.bak", "settings.json"))):
        if (staged / source).exists():
            for name in old_names:
                if (base / name).exists():
                    os.replace(base / name, kept / name)
            os.replace(staged / source, base / old_names[-1])
    shutil.rmtree(staged)
    return kept
