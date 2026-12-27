"""Persistent task board with dependencies, checkpoints and crash recovery."""
from __future__ import annotations

import json
import time

from .audit import Audit
from .db import Database, dumps, new_id
from .security import redact

ACTIVE = ("queued", "running", "waiting_approval", "waiting_provider", "paused")
FINAL = ("done", "failed", "cancelled")
MAX_ATTEMPTS = 3


class Tasks:
    def __init__(self, db: Database, audit: Audit) -> None:
        self.db, self.audit = db, audit
        self.listeners: list = []

    def _changed(self, tid: str) -> None:
        for listener in self.listeners:
            listener(self.get(tid))

    def create(self, title: str, agent: str, detail: str = "", priority: int = 5, parent: str | None = None,
               depends_on: list[str] | None = None, deadline: float | None = None, source: str = "desktop",
               checkpoint: dict | None = None, status: str = "queued", tainted: bool = False) -> str:
        tid, now = new_id("tsk"), time.time()
        with self.db.tx():
            self.db.run("INSERT INTO tasks(id,parent_id,title,detail,agent,status,priority,deadline,source,checkpoint,created,updated,tainted)"
                        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", tid, parent, title[:200], detail, agent, status, priority, deadline,
                        source, dumps(checkpoint) if checkpoint else None, now, now, int(tainted))
            for dep in depends_on or []:
                if not self.db.one("SELECT 1 FROM tasks WHERE id=?", dep):
                    raise ValueError(f"unknown dependency {dep}")
                self.db.run("INSERT OR IGNORE INTO task_deps VALUES(?,?)", tid, dep)
            self.db.run("INSERT INTO search VALUES('task',?,?,?,?)", tid, title, redact(detail), now)
            self.audit.log(source, "task.created", id=tid, agent=agent)  # no title: the audit log cannot be erased
        self._changed(tid)
        return tid

    def get(self, tid: str) -> dict | None:
        return self.db.one("SELECT * FROM tasks WHERE id=?", tid)

    def list(self, limit: int = 100) -> list[dict]:
        return self.db.all("SELECT id,parent_id,title,agent,status,priority,deadline,progress,blocker,result,error,source,attempts,created,updated,tainted"
                           " FROM tasks ORDER BY CASE WHEN status IN ('done','failed','cancelled') THEN 1 ELSE 0 END, priority, created DESC LIMIT ?", limit)

    def update(self, tid: str, **fields) -> None:
        if "checkpoint" in fields and fields["checkpoint"] is not None:
            fields["checkpoint"] = dumps(fields["checkpoint"])
        fields["updated"] = time.time()
        names = ", ".join(f"{name}=?" for name in fields)
        self.db.run(f"UPDATE tasks SET {names} WHERE id=?", *fields.values(), tid)
        self._changed(tid)

    def checkpoint(self, tid: str) -> dict | None:
        raw = (self.get(tid) or {}).get("checkpoint")
        return json.loads(raw) if raw else None

    def step(self, tid: str | None, agent: str, kind: str, text: str) -> None:
        self.db.run("INSERT INTO task_steps(task_id,agent,ts,kind,text) VALUES(?,?,?,?,?)", tid, agent, time.time(), kind, redact(text)[:2000])

    def steps(self, tid: str | None = None, limit: int = 100) -> list[dict]:
        if tid:
            return self.db.all("SELECT * FROM task_steps WHERE task_id=? ORDER BY id", tid)
        return self.db.all("SELECT * FROM task_steps ORDER BY id DESC LIMIT ?", limit)

    def claim(self, max_priority: int = 9, paused_agents: list[str] = ()) -> dict | None:
        """Atomically take the next runnable task."""
        with self.db.tx():
            self._block_on_failed_deps()
            for row in self.db.all(
                    "SELECT * FROM tasks t WHERE status IN ('queued','waiting_provider') AND not_before<=? AND priority<=?"
                    " AND NOT EXISTS(SELECT 1 FROM task_deps d JOIN tasks p ON p.id=d.depends_on WHERE d.task_id=t.id AND p.status!='done')"
                    " ORDER BY priority, created", time.time(), max_priority):
                if row["agent"] in paused_agents:
                    continue
                self.db.run("UPDATE tasks SET status='running', updated=? WHERE id=?", time.time(), row["id"])
                return self.get(row["id"])
        return None

    def _block_on_failed_deps(self) -> None:
        self.db.run("UPDATE tasks SET status='failed', error='a task it depends on did not succeed', updated=? WHERE status='queued' AND id IN"
                    " (SELECT d.task_id FROM task_deps d JOIN tasks p ON p.id=d.depends_on WHERE p.status IN ('failed','cancelled'))", time.time())

    def cancel(self, tid: str, by: str) -> bool:
        changed = self.db.run("UPDATE tasks SET status='cancelled', updated=? WHERE id=? AND status NOT IN ('done','failed','cancelled')", time.time(), tid)
        if changed:
            self.audit.log(by, "task.cancelled", id=tid)
            self._changed(tid)
        return bool(changed)

    def recover(self) -> list[dict]:
        rows = self.db.all("SELECT * FROM tasks WHERE status='running'")
        for row in rows:
            attempts = row["attempts"] + 1
            if attempts >= MAX_ATTEMPTS:
                self.update(row["id"], status="failed", attempts=attempts, error="stopped after repeated crashes")
            else:
                self.update(row["id"], status="queued", attempts=attempts)
            self.audit.log("system", "task.recovered", id=row["id"], attempts=attempts)
        return rows
