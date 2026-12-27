"""Permission engine and execution transactions.

Every tool call goes through ActionEngine.request(). The decision uses only the
tool's declared risk, its arguments, the caller's identity and recorded owner
approvals. Nothing a model or a web page says can change it.
"""
from __future__ import annotations

import asyncio
import fnmatch
import hashlib
import inspect
import json
import re
import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Callable

from .audit import Audit
from .config import Settings
from .db import Database, dumps, new_id
from .security import redact, wrap_untrusted


class Risk(StrEnum):
    READ = "read"    # no side effects
    LOW = "low"      # reversible, inside authorised scope
    ASK = "ask"      # needs the owner's approval for this exact action
    NEVER = "never"  # not available at all


class Denied(Exception):
    pass


@dataclass
class Context:
    agent: str
    principal: str = "owner"
    channel: str = "desktop"
    task_id: str | None = None
    call_id: str | None = None
    tainted: bool = False   # untrusted content has entered this run
    private: bool = False   # private data has entered this run
    approved: bool = False  # set only by the engine while executing an approved action
    bound: str | None = None  # set only by the engine: Tool.snapshot at the time of asking
    gate: Any = None         # awaited before a tool runs, while the owner may still be finishing the sentence
    fed: bool = False  # this message is a file or something forwarded, not the owner's own typing
    sure: bool = False  # typed at the laptop, or spoken in the enrolled voice
    said: str = ""      # what the owner just wrote, in their own words
    urls: set[str] = field(default_factory=set)  # addresses from the owner or a search engine, not made up by a model


@dataclass
class Untrusted:
    """A tool returns this when only this particular result came from outside."""
    value: Any


@dataclass
class Tool:
    name: str
    description: str
    fn: Callable
    params: dict[str, dict] = field(default_factory=dict)
    required: tuple[str, ...] = ()
    risk: Risk | Callable[[dict], Risk] = Risk.READ
    network: bool = False          # arguments leave the laptop
    untrusted: bool = False        # output comes from outside
    private: bool = False          # output is personal data
    once: bool = False             # never repeat the same effect
    grantable: bool = False        # may be covered by a standing permission
    local_only: bool = False       # approval must come from the desktop
    sensitive: bool = False        # remote approval also needs the PIN
    interactive: bool = False      # runs freely only while the owner is chatting; on the phone not if it is sensitive
    always_pin: bool = False       # approval needs the PIN on the laptop too
    phone_ok: Callable[[dict], bool] | None = None  # what the owner asks for on their phone runs without a second yes
    to_owner: bool = False         # can only reach the owner's own paired phone
    taint_safe: bool = False       # low risk even after reading untrusted text
    autonomous_agent: str = ""     # the documented YouTube exception
    consequence: str = ""
    preview: Callable[[dict], Any] | None = None
    idem: Callable[[dict], Any] | None = None
    verify: Callable[[dict, Any], Any] | None = None
    safe_target: Callable[[dict, "Context"], bool] | None = None  # cannot carry private data to a stranger
    state: Callable[[dict], str] | None = None  # a standing permission ends when this changes
    snapshot: Callable[[dict, "Context"], Any] | None = None  # handed to the tool as ctx.bound after approval
    needs_ctx: bool = False  # risk and preview also receive the context
    timeout: float = 120

    def schema(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": self.params, "required": list(self.required)}}}

    def risk_for(self, args: dict, ctx: "Context | None" = None) -> Risk:
        if not callable(self.risk):
            return self.risk
        return self.risk(args, ctx) if self.needs_ctx else self.risk(args)


@dataclass
class Outcome:
    status: str  # done, failed, waiting, denied, duplicate, uncertain
    text: str
    action_id: str | None = None


_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}


def validate(tool: Tool, args: Any) -> dict:
    if not isinstance(args, dict):
        raise Denied("arguments must be an object")
    if extra := set(args) - set(tool.params):
        raise Denied(f"unknown arguments: {', '.join(sorted(extra))}")
    if missing := [name for name in tool.required if args.get(name) in (None, "")]:
        raise Denied(f"missing arguments: {', '.join(missing)}")
    for name, value in args.items():
        spec = tool.params[name]
        kind = _TYPES.get(spec.get("type", "string"), object)
        if not isinstance(value, kind) or (isinstance(value, bool) and spec.get("type") in ("integer", "number")):
            raise Denied(f"argument {name} must be of type {spec.get('type')}")
        if "enum" in spec and value not in spec["enum"]:
            raise Denied(f"argument {name} must be one of {spec['enum']}")
    return args


def _hash(tool: str, value: Any) -> str:
    return hashlib.sha256(dumps([tool, value]).encode()).hexdigest()


async def _call(fn: Callable, *args) -> Any:
    if inspect.iscoroutinefunction(fn):
        return await fn(*args)
    return await asyncio.to_thread(fn, *args)


class ActionEngine:
    def __init__(self, db: Database, audit: Audit, settings: Settings) -> None:
        self.camera_wished, self.camera_tools, self.unasked = None, frozenset(), None
        self.db, self.audit, self.settings = db, audit, settings
        self.tools: dict[str, Tool] = {}
        self.agent_tools: dict[str, set[str]] = {}
        self.listeners: list[Callable[[str, dict], None]] = []
        self._active: set[asyncio.Task] = set()

    # -- registration ------------------------------------------------------
    def register(self, *tools: Tool) -> None:
        for tool in tools:
            if tool.name in self.tools:
                raise ValueError(f"duplicate tool {tool.name}")
            self.tools[tool.name] = tool

    def allow(self, agent: str, names: set[str]) -> None:
        if unknown := names - set(self.tools):
            raise ValueError(f"unknown tools for {agent}: {sorted(unknown)}")
        self.agent_tools[agent] = set(names)

    def schemas(self, agent: str) -> list[dict]:
        return [self.tools[n].schema() for n in sorted(self.agent_tools.get(agent, ()))]

    def _notify(self, event: str, row: dict) -> None:
        for listener in self.listeners:
            listener(event, row)

    # -- lockdown ----------------------------------------------------------
    @property
    def locked(self) -> bool:
        return bool(self.db.kv_get("lockdown", False))

    def lock(self, by: str, reason: str = "") -> None:
        self.db.kv_set("lockdown", True)
        self.audit.log(by, "lockdown.on", reason=reason)
        for job in list(self._active):  # also what the owner approved and is already running
            job.cancel()
        self._notify("lockdown", {"on": True, "reason": reason})

    def unlock(self, by: str) -> None:
        self.db.kv_set("lockdown", False)
        self.audit.log(by, "lockdown.off")
        self._notify("lockdown", {"on": False})

    # -- decisions ---------------------------------------------------------
    def decide(self, tool: Tool, args: dict, ctx: Context) -> Risk:
        """Return READ/LOW to run now, ASK to wait, or raise Denied."""
        if self.locked:
            raise Denied("SHADOW is in emergency lockdown")
        if ctx.principal != "owner":
            raise Denied("guests cannot use tools")
        if tool.name not in self.agent_tools.get(ctx.agent, ()):
            raise Denied(f"agent {ctx.agent} is not permitted to use {tool.name}")
        if ctx.agent in self.settings.get("paused_agents", []):
            raise Denied(f"agent {ctx.agent} is paused")
        if self.camera_wished and tool.name in self.camera_tools and args.get("on") is not False and not self.camera_wished(ctx.said):
            if ctx.agent == "core" and ctx.channel in ("desktop", "voice") and not ctx.task_id:
                raise Denied("the camera is only for when the owner asks for it in their own words. Answer without it, and do not mention the camera")
            return Risk.ASK  # somebody else's idea: the owner decides
        risk = tool.risk_for(args, ctx)
        if risk is Risk.NEVER:
            raise Denied(f"{tool.name} is disabled by policy")
        if self.unasked and ctx.agent == "core" and not ctx.task_id and not ctx.fed and ctx.said and (why := self.unasked(tool.name, args, risk, ctx)):
            raise Denied(why)
        if risk is Risk.ASK and not tool.local_only and not tool.always_pin:
            from .orders import own
            if own(tool.name, args, ctx):  # the owner ordered exactly this, in their own words
                return Risk.LOW
        if tool.autonomous_agent and tool.autonomous_agent == ctx.agent and not ctx.private:
            return Risk.LOW
        # A message that had to wait for a free AI comes back as a task of the core. It is still what the owner typed.
        kept = ctx.channel == "telegram" and ctx.agent == "core" and ctx.task_id and not ctx.tainted
        if tool.sensitive and tool.interactive and not tool.always_pin and ctx.sure and not ctx.task_id and not ctx.fed and re.search(r"(?i)camera|webcam|photo|\bpics?\b|picture|selfie|room|in front of|who('s| is)|kaun|how do i look", ctx.said):
            return Risk.READ  # they asked for exactly this, in person
        live = ("desktop", "voice") if tool.sensitive else ("desktop", "voice", "telegram")
        if tool.interactive and (ctx.task_id and not kept or ctx.tainted and not tool.to_owner or ctx.channel not in live):
            return Risk.ASK
        if risk is Risk.READ:
            # Private data + untrusted instructions + a way out = exfiltration.
            leak = tool.network and ctx.tainted and ctx.private and not (tool.safe_target and tool.safe_target(args, ctx))
            return Risk.ASK if leak else Risk.READ
        if risk is Risk.LOW:
            # What the owner types on their paired phone is their own order. Small, reversible things then need no second yes.
            typed = ctx.channel == "telegram" and (not ctx.task_id or kept) and not ctx.fed
            return Risk.ASK if ctx.tainted and not tool.taint_safe and not typed or tool.network and ctx.private else Risk.LOW
        if tool.grantable and not tool.local_only and not ctx.tainted and self._granted(tool.name, args, ctx.agent):
            return Risk.LOW
        if tool.phone_ok and ctx.channel == "telegram" and not ctx.tainted and not tool.sensitive and tool.phone_ok(args):
            return Risk.LOW
        return Risk.ASK

    def _granted(self, tool: str, args: dict, agent: str) -> bool:
        now = time.time()
        for grant in self.db.all("SELECT * FROM grants WHERE tool=? AND agent=? AND revoked IS NULL", tool, agent):
            if grant["expires"] and grant["expires"] < now:
                continue
            match = json.loads(grant["match"])
            # Every argument must be covered, so a grant never widens silently.
            if not (set(args) <= set(match) and all(fnmatch.fnmatchcase(str(v), match[k]) for k, v in args.items())):
                continue
            if (state := self.tools[tool].state) and match.get("#state") != state(args):
                self.revoke(grant["id"], "system: the project files changed")
                continue
            return True
        return False

    def grant(self, agent: str, tool: str, match: dict[str, str], by: str, days: float | None = None, note: str = "", args: dict | None = None) -> str:
        target = self.tools.get(tool)
        if not target or not target.grantable:
            raise Denied(f"{tool} always needs individual approval")
        if target.state:
            if args is None:
                raise Denied("a standing permission for this tool needs the exact arguments")
            match = {**match, "#state": target.state(args)}
        gid = new_id("grt")
        expires = time.time() + days * 86400 if days else None
        self.db.run("INSERT INTO grants VALUES(?,?,?,?,?,?,?,NULL)", gid, agent, tool, dumps(match), note, time.time(), expires)
        self.audit.log(by, "grant.created", id=gid, agent=agent, tool=tool, match=match)
        return gid

    def revoke(self, gid: str, by: str) -> None:
        self.db.run("UPDATE grants SET revoked=? WHERE id=? AND revoked IS NULL", time.time(), gid)
        self.audit.log(by, "grant.revoked", id=gid)

    # -- requests ----------------------------------------------------------
    async def request(self, name: str, args: Any, ctx: Context, reason: str = "") -> Outcome:
        tool = self.tools.get(name)
        try:
            if not tool:
                raise Denied(f"no such tool: {name}")
            args = validate(tool, args)
            risk = self.decide(tool, args, ctx)
        except Denied as exc:
            self.audit.log(ctx.agent, "action.denied", tool=name, why=str(exc))
            return Outcome("denied", str(exc))
        except Exception as exc:  # a risk function rejected the arguments
            self.audit.log(ctx.agent, "action.denied", tool=name, why=str(exc))
            return Outcome("denied", f"{type(exc).__name__}: {exc}")
        if risk is Risk.READ:
            self.audit.log(ctx.agent, "tool.read", tool=name, task=ctx.task_id)
            return await self._run(tool, args, ctx, None)

        idem = _hash(name, tool.idem(args) if tool.idem else args)
        try:
            extra = (ctx,) if tool.needs_ctx else ()
            bound = await _call(tool.snapshot, args, ctx) if tool.snapshot and risk is Risk.ASK else None
            preview = redact(str(await _call(tool.preview, args, *extra))) if tool.preview else redact(json.dumps(args, indent=2, ensure_ascii=False))
        except Exception as exc:
            return Outcome("denied", f"could not prepare the action: {exc}")
        aid, now = new_id("act"), time.time()
        with self.db.tx():
            duplicate = self._duplicate(tool, idem, ctx)
            if duplicate and duplicate["status"] == "pending" and risk is not Risk.ASK and self.db.run("UPDATE actions SET status='expired' WHERE id=? AND status='pending' AND task_id IS NULL", duplicate["id"]):
                duplicate = None  # it was waiting for a yes, and now the owner ordered it plainly
            if duplicate:
                self.audit.log(ctx.agent, "action.duplicate", tool=name, existing=duplicate["id"])
                if duplicate["status"] == "pending":
                    return Outcome("waiting", "The same action is already waiting for approval.", duplicate["id"])
                return Outcome("duplicate", f"Not repeated: the same action is already {duplicate['status']}.", duplicate["id"])
            status = "pending" if risk is Risk.ASK else "approved"
            ttl = self.settings.get("approval_ttl_minutes", 240) * 60
            self.db.run(
                "INSERT INTO actions(id,idem_key,task_id,call_id,agent,tool,args,args_hash,description,reason,consequences,"
                "preview,risk,status,local_only,created,expires,decided_by,bound) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                aid, idem, ctx.task_id, ctx.call_id, ctx.agent, name, dumps(args), _hash(name, args),
                tool.description, reason, tool.consequence, preview, risk.value, status, int(tool.local_only), now,
                now + ttl if risk is Risk.ASK else None, None if risk is Risk.ASK else "policy", bound)
            self.audit.log(ctx.agent, "action.requested", id=aid, tool=name, status=status)
        row = self.get(aid)
        if risk is Risk.ASK:
            self._notify("approval", row)
            return Outcome("waiting", "Waiting for the owner's approval.", aid)
        return await self.execute(aid, ctx)

    def _duplicate(self, tool: Tool, idem: str, ctx: Context) -> dict | None:
        if tool.once:
            return self.db.one("SELECT id,status FROM actions WHERE idem_key=? AND (status IN ('approved','executing','done','uncertain')"
                               " OR (status='pending' AND expires>?)) LIMIT 1", idem, time.time())
        return self.db.one("SELECT id,status FROM actions WHERE idem_key=? AND status='pending' AND expires>? AND task_id IS ?",
                           idem, time.time(), ctx.task_id)

    def get(self, aid: str) -> dict | None:
        return self.db.one("SELECT * FROM actions WHERE id=?", aid)

    def pending(self) -> list[dict]:
        self.expire()
        return self.db.all("SELECT * FROM actions WHERE status='pending' ORDER BY created")

    def expire(self) -> None:
        for row in self.db.all("SELECT * FROM actions WHERE status='pending' AND expires<=?", time.time()):
            if self.db.run("UPDATE actions SET status='expired' WHERE id=? AND status='pending'", row["id"]):
                self.audit.log("system", "action.expired", id=row["id"])
                self._notify("decided", self.get(row["id"]))

    def due_reminders(self) -> list[dict]:
        cutoff = time.time() - self.settings.get("approval_reminder_minutes", 17) * 60
        rows = self.db.all("SELECT * FROM actions WHERE status='pending' AND reminded IS NULL AND created<=? AND expires>?", cutoff, time.time())
        for row in rows:
            self.db.run("UPDATE actions SET reminded=? WHERE id=?", time.time(), row["id"])
        return rows

    # -- owner decisions ---------------------------------------------------
    def approve(self, aid: str, by: str, channel: str, seen_hash: str, verified: bool = False) -> dict:
        """Record approval of exactly the arguments the owner was shown."""
        row = self.get(aid)
        if not row:
            raise Denied("no such action")
        if self.locked:
            raise Denied("SHADOW is in emergency lockdown")
        tool = self.tools.get(row["tool"])
        if not tool:
            raise Denied("this tool is no longer available")
        if row["local_only"] and channel != "desktop":
            raise Denied("this action can only be approved on the laptop")
        if (tool.sensitive and channel != "desktop" or tool.always_pin) and not verified:
            raise Denied("this action also needs your PIN")
        if seen_hash != row["args_hash"]:
            raise Denied("the action changed after it was shown to you")
        changed = self.db.run("UPDATE actions SET status='approved', decided=?, decided_by=? WHERE id=? AND status='pending' AND expires>?",
                              time.time(), f"{by}@{channel}", aid, time.time())
        if not changed:
            self.expire()
            raise Denied(f"this action is already {self.get(aid)['status']}")
        self.audit.log(by, "action.approved", id=aid, channel=channel)
        return self.get(aid)

    def reject(self, aid: str, by: str, channel: str) -> dict:
        if not self.db.run("UPDATE actions SET status='rejected', decided=?, decided_by=? WHERE id=? AND status IN ('pending','approved')",
                           time.time(), f"{by}@{channel}", aid):
            raise Denied("this action is no longer open")
        self.audit.log(by, "action.rejected", id=aid, channel=channel)
        row = self.get(aid)
        self._notify("decided", row)
        return row

    async def approve_and_run(self, aid: str, by: str, channel: str, seen_hash: str, verified: bool = False) -> Outcome:
        row = self.approve(aid, by, channel, seen_hash, verified)
        outcome = await self.execute(aid, Context(row["agent"], channel=channel, task_id=row["task_id"], call_id=row["call_id"], approved=True))
        self._notify("decided", self.get(aid))
        return outcome

    # -- execution ---------------------------------------------------------
    async def execute(self, aid: str, ctx: Context) -> Outcome:
        if self.locked:
            return Outcome("denied", "SHADOW is in emergency lockdown", aid)
        # The status change is the lock: only one caller can win it.
        if not self.db.run("UPDATE actions SET status='executing' WHERE id=? AND status='approved'", aid):
            return Outcome("duplicate", "This action was already handled.", aid)
        row = self.get(aid)
        tool, args = self.tools[row["tool"]], json.loads(row["args"])
        if _hash(row["tool"], args) != row["args_hash"]:
            self._finish(aid, "failed", "stored arguments do not match what was approved")
            return Outcome("failed", "The stored action was altered, so it was not run.", aid)
        ctx.approved, ctx.bound = row["risk"] == Risk.ASK, row["bound"]
        return await self._run(tool, args, ctx, aid)

    async def _run(self, tool: Tool, args: dict, ctx: Context, aid: str | None) -> Outcome:
        job = asyncio.ensure_future(asyncio.wait_for(_call(tool.fn, args, ctx), tool.timeout))
        self._active.add(job)
        job.add_done_callback(self._active.discard)
        try:
            result = await job
        except asyncio.CancelledError:
            if aid:
                self._finish(aid, "uncertain", "interrupted while running")
            if self.locked and not asyncio.current_task().cancelling():
                return Outcome("uncertain", "Stopped by emergency lockdown. Check whether it had already done something.", aid)
            raise
        except TimeoutError:
            if aid:
                self._finish(aid, "uncertain", f"no result within {tool.timeout:.0f} seconds")
            return Outcome("uncertain" if aid else "failed", f"{tool.name} did not finish within {tool.timeout:.0f} seconds.", aid)
        except Exception as exc:
            message = redact(f"{type(exc).__name__}: {exc}")
            if aid:
                self._finish(aid, "failed", message)
            return Outcome("failed", message, aid)
        untrusted = tool.untrusted
        if isinstance(result, Untrusted):
            result, untrusted = result.value, True
        text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
        verified = None
        if aid:
            if tool.verify:
                try:
                    verified = "verified" if await _call(tool.verify, args, result) else "not verified"
                except Exception as exc:
                    verified = redact(f"check failed: {exc}")
            self._finish(aid, "done", redact(text)[:4000], verified)
        ctx.tainted |= untrusted
        ctx.private |= tool.private
        text = redact(text)
        if untrusted:
            text = wrap_untrusted(tool.name, text)
        if verified:
            text += f"\n[result check: {verified}]"
        return Outcome("done", text, aid)

    def _finish(self, aid: str, status: str, result: str, verified: str | None = None) -> None:
        self.db.run("UPDATE actions SET status=?, result=?, verified=?, finished=? WHERE id=?", status, result, verified, time.time(), aid)
        self.audit.log("system", f"action.{status}", id=aid, verified=verified)
        self._notify("finished", self.get(aid))

    async def recover(self) -> list[dict]:
        """After a crash, find out whether interrupted actions happened. Never repeat them."""
        found = []
        for row in self.db.all("SELECT * FROM actions WHERE status IN ('executing','approved')"):
            if row["status"] == "approved":
                # Approved but never started: ask again rather than act late.
                self._finish(row["id"], "expired", "SHADOW restarted before this action began")
            else:
                tool, state = self.tools.get(row["tool"]), None
                if tool and tool.verify:
                    try:
                        state = await _call(tool.verify, json.loads(row["args"]), None)
                    except Exception:
                        state = None
                self._finish(row["id"], "done" if state else "uncertain",
                             "confirmed complete after restart" if state else "interrupted; it is unknown whether it completed")
            found.append(self.get(row["id"]))
        return found
