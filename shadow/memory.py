"""Layered memory, universal search and knowledge graph. Owner-only by design."""
from __future__ import annotations

import json
import re
import time

from .db import Database, new_id
from .security import redact

LAYERS = ("personal", "project", "people", "agent", "conversation", "task")
CERTAINTY = ("fact", "assumption", "uncertain")


class GuestDenied(PermissionError):
    pass


def _owner(principal: str) -> None:
    if principal != "owner":
        raise GuestDenied("guests cannot access the owner's memory")


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


class Memory:
    def __init__(self, db: Database) -> None:
        self.db = db

    def remember(self, title: str, content: str, layer: str = "personal", certainty: str = "fact", source: str = "conversation",
                 project: str = "", agent: str = "core", principal: str = "owner", tainted: bool = False) -> str:
        """Store a memory. A new version of the same titled fact supersedes the old one, which is kept."""
        _owner(principal)
        if layer not in LAYERS or certainty not in CERTAINTY:
            raise ValueError("unknown memory layer or certainty")
        title, content, now = redact(title.strip())[:200], redact(content.strip()), time.time()
        if not title or not content:
            raise ValueError("a memory needs a title and content")
        with self.db.tx():
            old = self.db.one("SELECT * FROM memories WHERE superseded_by IS NULL AND layer=? AND project=? AND lower(title)=lower(?)", layer, project, title)
            if not old:
                for row in self.db.all("SELECT * FROM memories WHERE superseded_by IS NULL AND layer=? AND project=?", layer, project):
                    if _words(row["content"]) == _words(content):
                        old = row
                        break
            if old and _words(old["content"]) == _words(content):
                # The owner repeating it makes it trusted; outside text never changes that.
                self.db.run("UPDATE memories SET updated=?, tainted=min(tainted,?) WHERE id=?", now, int(tainted), old["id"])
                return old["id"]
            # An unverified claim must not overwrite an established fact, nor outside text the owner's words.
            if old and (old["certainty"] == "fact" and certainty != "fact" or tainted and not old["tainted"]):
                title = f"{title} (unconfirmed)"
                old = None
            mid = new_id("mem")
            self.db.run("INSERT INTO memories VALUES(?,?,?,?,?,?,?,?,?,?,NULL,?)", mid, layer, title, content, certainty, source, project, agent, now, now, int(tainted))
            self.db.run("INSERT INTO search VALUES('memory',?,?,?,?)", mid, title, content, now)
            if old:
                self.db.run("UPDATE memories SET superseded_by=? WHERE id=?", mid, old["id"])
                self.db.run("DELETE FROM search WHERE kind='memory' AND ref=?", old["id"])
            if project:
                self.link("project", project, "memory", title, "has", ref=mid)
        return mid

    LASTING = re.compile(r"(?i)\b(?:name|birthday|born|anniversary|religio\w*|favou?rite|preferences?|likes?|liked|interests?|food|drinks?|shake|schedule|split|contact|sister|brother|mother|father|friends?|family|pets?|stud(?:y|ies)|college|university|job|work|career|goals?|allerg\w*|health|smoking|habits?|lives|city|games?|gaming)\b")
    PASSING = re.compile(r"(?i)\b(?:planned|plans? (?:to|for)|today|tomorrow|tonight|currently|right now|mood|feeling|muted|mute|mode|whereabouts|outing|walk|visit|requests?|requested|heading|attended|event|reminders?|download|assignments|next|skipped|performance|points|slept|sleep|woke|wake|bath|said that|mentioned|lunch|breakfast|integration|notifications?|closure|repaid|taken|re-add|unlock\w*)\b|\b(?:on|around|at)\b.{0,24}\b\d{1,2} \w+ 20\d\d\b")

    @classmethod
    def lasting(cls, m: dict) -> bool:
        """Who they are, as opposed to what was going on that day."""
        if re.search(r"(?i)\b(?:mode|music)\b", m["title"]):
            return "music" in m["title"].lower()
        return bool(cls.LASTING.search(m["title"])) or not cls.PASSING.search(f"{m['title']}. {m['content']}")

    def outdated(self, title: str) -> bool:
        """They said it is not true. Kept in the history like every older version, but no longer known."""
        row = self.db.one("SELECT id FROM memories WHERE superseded_by IS NULL AND layer='personal' AND lower(title)=lower(?)", title.strip())
        if not row:
            return False
        self.db.run("UPDATE memories SET superseded_by='wrong' WHERE id=?", row["id"])
        self.db.run("DELETE FROM search WHERE kind='memory' AND ref=?", row["id"])
        return True

    def forget(self, mid: str, principal: str = "owner") -> bool:
        """Really delete a memory, the older versions it replaced and the record of saving it.
        What was said in a conversation stays until the history is deleted; backups keep their copy."""
        _owner(principal)
        gone = self.db.one("SELECT title,content FROM memories WHERE id=?", mid)
        with self.db.tx():
            for row in self.db.all("SELECT id FROM memories WHERE superseded_by=?", mid):
                self.forget(row["id"])
            self.db.run("DELETE FROM edges WHERE dst IN (SELECT id FROM nodes WHERE ref=?) OR src IN (SELECT id FROM nodes WHERE ref=?)", mid, mid)
            self.db.run("DELETE FROM nodes WHERE ref=?", mid)
            self.db.run("DELETE FROM search WHERE kind='memory' AND ref=?", mid)
            self.db.run("DELETE FROM memories WHERE id=?", mid)
            for row in self.db.all("SELECT id,args FROM actions WHERE tool='remember' AND args!='{}'") if gone else []:
                if redact(str(json.loads(row["args"]).get("content", "")).strip()) == gone["content"]:
                    self.db.run("UPDATE actions SET args='{}', preview='', reason='', result='' WHERE id=?", row["id"])
        self.db.scrub()
        return bool(gone)

    def erase_history(self, before: float | None = None) -> int:
        """Delete conversations, and the working notes of finished agent tasks. Memories, the owner's own tasks
        and the bare record that an action happened are kept. Returns the number of messages deleted."""
        before = time.time() + 1 if before is None else before
        finished = "SELECT id FROM tasks WHERE agent!='owner' AND status IN ('done','failed','cancelled') AND updated<?"
        with self.db.tx():
            self.db.run("DELETE FROM search WHERE kind='conversation' AND ref IN (SELECT CAST(id AS TEXT) FROM messages WHERE ts<?)", before)
            count = self.db.run("DELETE FROM messages WHERE ts<?", before)
            # Message numbers can start again, so the start of the current topic has to follow.
            last = self.db.one("SELECT coalesce(max(id),0) AS id FROM messages")["id"]
            for row in self.db.all("SELECT key FROM kv WHERE key LIKE 'topic\\_%' ESCAPE '\\'"):
                self.db.kv_set(row["key"], min(last, self.db.kv_get(row["key"], 0)))
            self.db.run(f"DELETE FROM task_steps WHERE ts<? AND (task_id IS NULL OR task_id IN ({finished}))", before, before)
            self.db.run(f"DELETE FROM search WHERE kind='task' AND ref IN ({finished})", before)
            self.db.run(f"DELETE FROM task_deps WHERE depends_on IN ({finished}) OR task_id IN ({finished})", before, before)
            self.db.run("UPDATE actions SET args='{}', preview='', reason='', result='' WHERE created<? AND status NOT IN ('pending','approved','executing')", before)
            self.db.run(f"DELETE FROM tasks WHERE id IN ({finished})", before)
        self.db.scrub(True)
        return count

    def list(self, layer: str | None = None, principal: str = "owner") -> list[dict]:
        _owner(principal)
        where, args = ("AND layer=?", (layer,)) if layer else ("", ())
        return self.db.all(f"SELECT * FROM memories WHERE superseded_by IS NULL {where} ORDER BY updated DESC", *args)

    def add_message(self, channel: str, principal: str, role: str, content: str, private: bool = False, tainted: bool = False) -> int:
        content, now = redact(content), time.time()
        with self.db.tx():
            self.db.run("INSERT INTO messages(ts,channel,principal,role,content,private,tainted) VALUES(?,?,?,?,?,?,?)", now, channel, principal, role, content, int(private), int(tainted))
            row = self.db.one("SELECT last_insert_rowid() AS id")
            if principal == "owner":
                self.db.run("INSERT INTO search VALUES('conversation',?,?,?,?)", str(row["id"]), f"{role} via {channel}", content, now)
        return row["id"]

    def history(self, principal: str, limit: int = 16, topic: bool = False) -> list[dict]:
        """The latest messages; with topic, only those since the owner last asked for a fresh start."""
        rows = self.db.all("SELECT id,ts,role,content,channel,private,tainted FROM messages WHERE principal=? AND id>? ORDER BY id DESC LIMIT ?",
                           principal, self.db.kv_get(f"topic_{principal}", 0) if topic else 0, limit)
        return rows[::-1]

    def amend(self, mid: int, content: str) -> None:
        """Correct what a message says, for example when only part of it was spoken."""
        content = redact(content)
        with self.db.tx():
            self.db.run("UPDATE messages SET content=? WHERE id=?", content, mid)
            self.db.run("UPDATE search SET body=? WHERE kind='conversation' AND ref=?", content, str(mid))

    def new_topic(self, principal: str) -> None:
        """Later replies no longer build on what was said so far. Nothing is deleted."""
        self.db.kv_set(f"topic_{principal}", self.db.one("SELECT coalesce(max(id),0) AS id FROM messages")["id"])

    def search(self, query: str, kinds: list[str] | None = None, limit: int = 8, principal: str = "owner") -> list[dict]:
        """Ranked matches with source and date. An empty list means nothing was found."""
        _owner(principal)
        tokens = [t for t in re.findall(r"\w+", query) if len(t) > 1][:12]
        if not tokens:
            return []
        expression = " OR ".join(f'"{t}"*' for t in tokens)
        rows = self.db.all("SELECT kind,ref,title,snippet(search,3,'','',' ... ',40) AS text,ts,bm25(search,0,0,3,1) AS score"
                           " FROM search WHERE search MATCH ? ORDER BY score LIMIT ?", expression, limit * 4)
        rows = [r for r in rows if not kinds or r["kind"] in kinds][:limit]
        for row in rows:
            row["date"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(row["ts"]))
            table = {"memory": "memories", "conversation": "messages", "task": "tasks"}[row["kind"]]
            source = self.db.one(f"SELECT tainted FROM {table} WHERE id=?", row["ref"])
            row["tainted"] = bool(not source or source["tainted"])
        return rows

    # -- knowledge graph ---------------------------------------------------
    def node(self, kind: str, name: str, ref: str = "") -> str:
        name = redact(name)[:200]
        row = self.db.one("SELECT id FROM nodes WHERE kind=? AND name=?", kind, name)
        if row:
            return row["id"]
        nid = new_id("nod")
        self.db.run("INSERT INTO nodes VALUES(?,?,?,?)", nid, kind, name, ref)
        return nid

    def link(self, kind_a: str, a: str, kind_b: str, b: str, rel: str, ref: str = "") -> None:
        with self.db.tx():
            self.db.run("INSERT OR IGNORE INTO edges VALUES(?,?,?,?)", self.node(kind_a, a), self.node(kind_b, b, ref), rel, time.time())

    def graph(self, principal: str = "owner", limit: int = 300) -> dict:
        _owner(principal)
        nodes = self.db.all("SELECT id,kind,name FROM nodes LIMIT ?", limit)
        ids = {n["id"] for n in nodes}
        return {"nodes": nodes, "edges": [e for e in self.db.all("SELECT src,dst,rel FROM edges") if e["src"] in ids and e["dst"] in ids]}
