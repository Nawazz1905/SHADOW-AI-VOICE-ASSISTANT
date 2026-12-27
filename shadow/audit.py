"""Append-only, hash-chained audit log. Editing any past row breaks the chain."""
from __future__ import annotations

import hashlib
import json
import time

from .db import Database, dumps
from .security import redact_obj

GENESIS = "0" * 64


def _digest(prev: str, ts: float, actor: str, event: str, detail: str) -> str:
    return hashlib.sha256(dumps([prev, repr(ts), actor, event, detail]).encode()).hexdigest()


class Audit:
    def __init__(self, db: Database) -> None:
        self.db = db

    def log(self, actor: str, event: str, **detail) -> None:
        text = dumps(redact_obj(detail))
        with self.db.tx():
            last = self.db.one("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1")
            prev = last["hash"] if last else GENESIS
            ts = time.time()
            self.db.run("INSERT INTO audit(ts,actor,event,detail,prev,hash) VALUES(?,?,?,?,?,?)",
                        ts, actor, event, text, prev, _digest(prev, ts, actor, event, text))

    def verify(self) -> int | None:
        """Return None if intact, else the sequence number of the first bad row."""
        prev = GENESIS
        for row in self.db.all("SELECT * FROM audit ORDER BY seq"):
            if row["prev"] != prev or row["hash"] != _digest(prev, row["ts"], row["actor"], row["event"], row["detail"]):
                return row["seq"]
            prev = row["hash"]
        return None

    def recent(self, limit: int = 100) -> list[dict]:
        rows = self.db.all("SELECT seq,ts,actor,event,detail FROM audit ORDER BY seq DESC LIMIT ?", limit)
        for row in rows:
            row["detail"] = json.loads(row["detail"])
        return rows
