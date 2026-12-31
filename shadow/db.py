"""SQLite storage with versioned migrations and integrity checks."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .config import data_dir

MIGRATIONS = [
    """
    CREATE TABLE tasks(
      id TEXT PRIMARY KEY, parent_id TEXT, title TEXT NOT NULL, detail TEXT DEFAULT '',
      agent TEXT NOT NULL, status TEXT NOT NULL, priority INTEGER NOT NULL DEFAULT 5,
      deadline REAL, progress INTEGER DEFAULT 0, checkpoint TEXT, result TEXT, error TEXT,
      blocker TEXT, source TEXT, attempts INTEGER DEFAULT 0, not_before REAL DEFAULT 0,
      created REAL NOT NULL, updated REAL NOT NULL);
    CREATE INDEX tasks_status ON tasks(status, priority, created);
    CREATE TABLE task_deps(task_id TEXT, depends_on TEXT, PRIMARY KEY(task_id, depends_on));
    CREATE TABLE task_steps(id INTEGER PRIMARY KEY, task_id TEXT, agent TEXT, ts REAL, kind TEXT, text TEXT);
    CREATE TABLE actions(
      id TEXT PRIMARY KEY, idem_key TEXT NOT NULL, task_id TEXT, call_id TEXT, agent TEXT NOT NULL,
      tool TEXT NOT NULL, args TEXT NOT NULL, args_hash TEXT NOT NULL, description TEXT NOT NULL,
      reason TEXT, consequences TEXT, preview TEXT, risk TEXT NOT NULL, status TEXT NOT NULL,
      local_only INTEGER DEFAULT 0, created REAL NOT NULL, expires REAL, reminded REAL,
      decided REAL, decided_by TEXT, finished REAL, result TEXT, verified TEXT);
    CREATE INDEX actions_status ON actions(status, created);
    CREATE INDEX actions_idem ON actions(idem_key);
    CREATE TABLE grants(id TEXT PRIMARY KEY, agent TEXT, tool TEXT, match TEXT, note TEXT,
      created REAL, expires REAL, revoked REAL);
    CREATE TABLE audit(seq INTEGER PRIMARY KEY, ts REAL, actor TEXT, event TEXT, detail TEXT,
      prev TEXT, hash TEXT);
    CREATE TABLE messages(id INTEGER PRIMARY KEY, ts REAL, channel TEXT, principal TEXT, role TEXT, content TEXT, private INTEGER DEFAULT 0);
    CREATE TABLE memories(id TEXT PRIMARY KEY, layer TEXT, title TEXT, content TEXT, certainty TEXT,
      source TEXT, project TEXT, agent TEXT, created REAL, updated REAL, superseded_by TEXT);
    CREATE TABLE nodes(id TEXT PRIMARY KEY, kind TEXT, name TEXT, ref TEXT, UNIQUE(kind, name));
    CREATE TABLE edges(src TEXT, dst TEXT, rel TEXT, created REAL, PRIMARY KEY(src, dst, rel));
    CREATE VIRTUAL TABLE search USING fts5(kind UNINDEXED, ref UNINDEXED, title, body, ts UNINDEXED,
      tokenize='unicode61 remove_diacritics 2');
    CREATE TABLE quota(provider TEXT, day TEXT, requests INTEGER DEFAULT 0, tokens INTEGER DEFAULT 0,
      PRIMARY KEY(provider, day));
    CREATE TABLE shared_data(id INTEGER PRIMARY KEY, ts REAL, provider TEXT, model TEXT, agent TEXT,
      sensitivity TEXT, chars INTEGER, redactions INTEGER);
    CREATE TABLE kv(key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE devices(id TEXT PRIMARY KEY, kind TEXT, name TEXT, added REAL, revoked REAL);
    CREATE TABLE projects(path TEXT PRIMARY KEY, name TEXT, tech TEXT, remote TEXT, summary TEXT, scanned REAL);
    CREATE TABLE workouts(id INTEGER PRIMARY KEY, ts REAL, exercise TEXT, weight_kg REAL, sets INTEGER, reps INTEGER, note TEXT);
    CREATE TABLE body(id INTEGER PRIMARY KEY, ts REAL, metric TEXT, value REAL, unit TEXT);
    CREATE TABLE jobs(id TEXT PRIMARY KEY, company TEXT, role TEXT, url TEXT, status TEXT, deadline TEXT,
      notes TEXT, created REAL, updated REAL);
    CREATE TABLE people(id TEXT PRIMARY KEY, name TEXT, relationship TEXT, context TEXT, consent INTEGER, created REAL);
    """,
    # tainted = text from outside had a part in it, so it must never be treated as the owner's own words.
    # bound = what the outside world looked like when the owner was asked.
    """
    ALTER TABLE messages ADD COLUMN tainted INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE memories ADD COLUMN tainted INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE tasks ADD COLUMN tainted INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE jobs ADD COLUMN tainted INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE actions ADD COLUMN bound TEXT;
    UPDATE memories SET tainted=1 WHERE source='external content';
    """,
    # Deleted text is also overwritten in the search index, not only marked as deleted.
    """
    INSERT INTO search(search, rank) VALUES('secure-delete', 1);
    """,
    # The planner. days = weekday numbers for what repeats, then day is when it begins.
    """
    CREATE TABLE plan(id TEXT PRIMARY KEY, title TEXT NOT NULL, day TEXT NOT NULL, start TEXT NOT NULL DEFAULT '', minutes INTEGER NOT NULL DEFAULT 0, days TEXT NOT NULL DEFAULT '',
      remind INTEGER NOT NULL DEFAULT 10, tainted INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
    CREATE INDEX plan_day ON plan(day);
    CREATE TABLE plan_marks(plan_id TEXT NOT NULL, day TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0, skipped INTEGER NOT NULL DEFAULT 0, told INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(plan_id, day));
    """,
    """
    CREATE TABLE dates(id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, month INTEGER NOT NULL, day INTEGER NOT NULL, year INTEGER NOT NULL DEFAULT 0, told TEXT NOT NULL DEFAULT '',
      tainted INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
    CREATE TABLE counts(id INTEGER PRIMARY KEY, ts REAL NOT NULL, kind TEXT NOT NULL, amount REAL NOT NULL, note TEXT NOT NULL DEFAULT '', tainted INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX counts_kind ON counts(kind, ts);
    CREATE TABLE cards(id TEXT PRIMARY KEY, deck TEXT NOT NULL, q TEXT NOT NULL, a TEXT NOT NULL, step INTEGER NOT NULL DEFAULT 0, due REAL NOT NULL DEFAULT 0, tainted INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
    """,
    """
    CREATE TABLE board(id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', at TEXT NOT NULL DEFAULT '', value REAL NOT NULL DEFAULT 0, created REAL NOT NULL,
      done REAL NOT NULL DEFAULT 0, tainted INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE board_marks(item TEXT NOT NULL, day TEXT NOT NULL, PRIMARY KEY(item, day));
    """,
    # "Chest-Supported Row" and "chest supported row" are one exercise.
    """
    UPDATE workouts SET exercise=replace(exercise, '-', ' ') WHERE exercise LIKE '%-%';
    """,
    # The career assistant. mail_from = the page on which the address is published; an address without one is never written to.
    """
    ALTER TABLE jobs ADD COLUMN jd TEXT NOT NULL DEFAULT '';
    ALTER TABLE jobs ADD COLUMN applied TEXT NOT NULL DEFAULT '';
    ALTER TABLE jobs ADD COLUMN follow TEXT NOT NULL DEFAULT '';
    ALTER TABLE jobs ADD COLUMN contact TEXT NOT NULL DEFAULT '';
    ALTER TABLE jobs ADD COLUMN mail TEXT NOT NULL DEFAULT '';
    ALTER TABLE jobs ADD COLUMN mail_from TEXT NOT NULL DEFAULT '';
    CREATE TABLE resumes(id TEXT PRIMARY KEY, label TEXT NOT NULL, text TEXT NOT NULL, path TEXT NOT NULL DEFAULT '', job TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
    CREATE TABLE mails(id TEXT PRIMARY KEY, job TEXT NOT NULL, kind TEXT NOT NULL, addr TEXT NOT NULL, source TEXT NOT NULL DEFAULT '', subject TEXT NOT NULL, body TEXT NOT NULL, path TEXT NOT NULL DEFAULT '', status TEXT NOT NULL, created REAL NOT NULL, sent REAL NOT NULL DEFAULT 0);
    CREATE TABLE answers(id INTEGER PRIMARY KEY, ts REAL NOT NULL, kind TEXT NOT NULL, topic TEXT NOT NULL, part TEXT NOT NULL DEFAULT '', q TEXT NOT NULL, said TEXT NOT NULL DEFAULT '', score REAL NOT NULL, fix TEXT NOT NULL DEFAULT '');
    CREATE INDEX answers_ts ON answers(kind, ts);
    CREATE TABLE steps(id TEXT PRIMARY KEY, track TEXT NOT NULL, n INTEGER NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, how TEXT NOT NULL DEFAULT '', done REAL NOT NULL DEFAULT 0);
    """,
]


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def dumps(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


class Database:
    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path or data_dir() / "shadow.db")
        self._lock = threading.RLock()
        self._depth = 0
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(
            "PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA foreign_keys=ON; PRAGMA secure_delete=ON; PRAGMA busy_timeout=5000;")
        self._migrate()

    def _migrate(self) -> None:
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise RuntimeError("database was created by a newer version of SHADOW")
        if 0 < version < len(MIGRATIONS):
            target = self.path.with_name(f"pre-migration-v{version}-{int(time.time())}.db")
            with sqlite3.connect(target) as copy:
                self.conn.backup(copy)
            copy.close()
        for number, script in enumerate(MIGRATIONS[version:], version + 1):
            self.conn.executescript(f"BEGIN;{script};PRAGMA user_version={number};COMMIT;")
        if version < 3:
            self.scrub(True)  # text deleted before this version is still in unused parts of the file

    def scrub(self, rebuild: bool = False) -> None:
        """Remove deleted text from the write-ahead file as well, and with rebuild from every unused part."""
        with self._lock:
            if self._depth:
                return
            if rebuild:
                self.conn.execute("INSERT INTO search(search) VALUES('optimize')")
                self.conn.execute("VACUUM")
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()

    @contextmanager
    def tx(self):
        """Serialise writers; nested use joins the outer transaction."""
        with self._lock:
            outer = self._depth == 0
            if outer:
                self.conn.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield self
            except BaseException:
                self._depth -= 1
                if outer:
                    self.conn.execute("ROLLBACK")
                raise
            self._depth -= 1
            if outer:
                self.conn.execute("COMMIT")

    def run(self, sql: str, *args) -> int:
        """Execute a write and return the number of affected rows."""
        with self._lock:
            return self.conn.execute(sql, args).rowcount

    def all(self, sql: str, *args) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql: str, *args) -> dict | None:
        with self._lock:
            row = self.conn.execute(sql, args).fetchone()
            return dict(row) if row else None

    def kv_get(self, key: str, default=None):
        row = self.one("SELECT value FROM kv WHERE key=?", key)
        return json.loads(row["value"]) if row else default

    def kv_set(self, key: str, value) -> None:
        self.run("INSERT INTO kv VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", key, dumps(value))

    def check(self) -> str:
        with self._lock:
            return self.conn.execute("PRAGMA integrity_check").fetchone()[0]

    def close(self) -> None:
        with self._lock:
            self.conn.close()
