"""Memory, tasks, fitness, career, people and notifications."""
from __future__ import annotations

import datetime as dt
import re
import time

from .actions import Risk, Tool, Untrusted
from .db import new_id
from .memory import CERTAINTY, LAYERS

S, I, N, B = {"type": "string"}, {"type": "integer"}, {"type": "number"}, {"type": "boolean"}
JOB_STATUS = ["found", "preparing", "applied", "interview", "offer", "rejected", "closed"]


def build(services) -> list[Tool]:
    db, memory, tasks = services.db, services.memory, services.tasks

    def fenced(rows, empty=""):
        """Rows that outside text had a part in keep their warning when they are read again."""
        return Untrusted(rows) if any(r["tainted"] for r in rows) else rows or empty

    def remember(a, ctx):
        certainty = a.get("certainty", "fact")
        if ctx.tainted:
            certainty = "uncertain"  # text from outside cannot become an established fact
        memory.remember(a["title"], a["content"], a.get("layer", "personal"), certainty, "external content" if ctx.tainted else ctx.channel, a.get("project", ""), ctx.agent, tainted=ctx.tainted)
        return f"Remembered as {certainty}."

    def search_memory(a, ctx):
        return fenced(memory.search(a["query"], limit=10), "Nothing found. Do not guess.")

    def channel_lessons(a, ctx):
        return fenced([m for m in memory.list() if m["agent"] == ctx.agent][:20], "No lessons saved yet.")

    def add_task(a, ctx):
        deadline = dt.datetime.fromisoformat(a["deadline"]).timestamp() if a.get("deadline") else None
        tid = tasks.create(a["title"], "owner", a.get("detail", ""), a.get("priority", 5), deadline=deadline, source=ctx.channel, status="paused", tainted=ctx.tainted)
        return f"Added to your task list ({tid})."

    def finish_task(a, ctx):
        row = tasks.get(a["id"])
        if not row or row["agent"] != "owner":
            raise LookupError("no such personal task")
        tasks.update(a["id"], status="done", progress=100)
        return "Marked as done."

    # -- fitness -----------------------------------------------------------
    def log_workout(a, ctx):
        if not (0 <= a.get("weight_kg", 0) <= 500 and 1 <= a["sets"] <= 50 and 1 <= a["reps"] <= 500):
            raise ValueError("those numbers do not look right")
        if ctx.agent == "core" and ctx.said:  # a model likes to fill in numbers that nobody said
            said = " ".join([ctx.said, *(r["content"] for r in db.all("SELECT content FROM messages WHERE role='user' ORDER BY ts DESC, id DESC LIMIT 2"))]).lower()
            for i, words in enumerate(("one|ek", "two|do", "three|teen", "four|char|chaar", "five|paanch", "six|chhe", "seven|saat", "eight|aath", "nine|nau", "ten|das"), 1):
                said = re.sub(rf"\b({words})\b", str(i), said)
            known = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", said)}
            if missing := [k for k in ("sets", "reps", "weight_kg") if a.get(k) and float(a[k]) not in known]:
                raise ValueError(f"nothing was logged: they did not say the {', '.join(missing)}. Ask them, never guess")
        name = " ".join(a["exercise"].lower().replace("-", " ").split())
        if ctx.agent == "core" and ctx.said:
            from .gym import words
            spoken = words(ctx.said)
            before = db.one("SELECT 1 FROM workouts WHERE exercise=? AND weight_kg=? AND ts BETWEEN ? AND ?", name, a.get("weight_kg", 0), time.time() - 7200, time.time() - 20)
            if before and not any(w in spoken for w in words(name)):
                raise ValueError(f"{name} is logged already and this message is not about it. Log only what this message says")
        best = db.one("SELECT weight_kg,sets,reps,ts FROM workouts WHERE exercise=? ORDER BY weight_kg DESC, reps DESC LIMIT 1", name)
        db.run("INSERT INTO workouts(ts,exercise,weight_kg,sets,reps,note) VALUES(?,?,?,?,?,?)", time.time(), name, a.get("weight_kg", 0), a["sets"], a["reps"], a.get("note", ""))
        text = f"Logged {name}: {a.get('weight_kg', 0)} kg, {a['sets']} x {a['reps']}."
        if best and (a.get("weight_kg", 0), a["reps"]) > (best["weight_kg"], best["reps"]):
            text += f" New best; the previous one was {best['weight_kg']} kg x {best['reps']}."
        if getattr(services, "life", None):
            text += f" Next time: {services.life.next_set(name)}."
        if ctx.agent == "core" and getattr(services, "gym", None) and (after := services.gym.after_set(name, ctx.channel)):
            text += f" {after}"
        return text

    def workout_history(a, ctx):
        like = f"%{a.get('exercise', '').lower()}%"
        rows = db.all("SELECT ts,exercise,weight_kg,sets,reps FROM workouts WHERE exercise LIKE ? ORDER BY ts DESC LIMIT 40", like)
        return [{**r, "ts": time.strftime("%Y-%m-%d", time.localtime(r["ts"])), "volume_kg": r["weight_kg"] * r["sets"] * r["reps"]} for r in rows] or "No workouts logged."

    def log_body(a, ctx):
        db.run("INSERT INTO body(ts,metric,value,unit) VALUES(?,?,?,?)", time.time(), a["metric"].lower(), a["value"], a["unit"])
        return f"Logged {a['metric']}: {a['value']} {a['unit']}."

    def body_history(a, ctx):
        rows = db.all("SELECT ts,metric,value,unit FROM body WHERE metric LIKE ? ORDER BY ts DESC LIMIT 60", f"%{a.get('metric', '').lower()}%")
        return [{**r, "ts": time.strftime("%Y-%m-%d", time.localtime(r["ts"]))} for r in rows] or "Nothing logged."

    # -- career ------------------------------------------------------------
    def save_job(a, ctx):
        now, old = time.time(), db.one("SELECT id FROM jobs WHERE lower(company)=lower(?) AND lower(role)=lower(?)", a["company"], a["role"])
        if old:
            db.run("UPDATE jobs SET url=COALESCE(?,url), status=COALESCE(?,status), deadline=COALESCE(?,deadline), notes=COALESCE(?,notes), updated=?, tainted=max(tainted,?) WHERE id=?",
                   a.get("url"), a.get("status"), a.get("deadline"), a.get("notes"), now, int(ctx.tainted), old["id"])
            return "Updated the tracked job."
        db.run("INSERT INTO jobs(id,company,role,url,status,deadline,notes,created,updated,tainted) VALUES(?,?,?,?,?,?,?,?,?,?)", new_id("job"), a["company"], a["role"], a.get("url", ""), a.get("status", "found"), a.get("deadline", ""), a.get("notes", ""), now, now, int(ctx.tainted))
        return "Added to the job tracker."

    def save_person(a, ctx):
        db.run("INSERT INTO people VALUES(?,?,?,?,?,?)", new_id("per"), a["name"], a["relationship"], a.get("context", ""), 1, time.time())
        memory.remember(a["name"], f"{a['relationship']}. {a.get('context', '')}", "people")
        memory.link("person", a["name"], "person", "owner", a["relationship"][:40])
        return f"I will remember {a['name']}."

    async def notify(a, ctx):
        await services.notify(f"{ctx.agent}: {a['message']}", urgent=False, tainted=ctx.tainted)
        return "Sent to you."

    return [
        Tool("remember", "Save a lasting fact, decision or preference", remember, {"title": S, "content": S, "layer": {**S, "enum": list(LAYERS[:4])},
             "certainty": {**S, "enum": list(CERTAINTY)}, "project": S}, ("title", "content"), Risk.LOW, taint_safe=True),
        Tool("search_memory", "Search memories, conversations, tasks and decisions, with dates", search_memory, {"query": S}, ("query",), private=True),
        Tool("channel_lessons", "Lessons this agent saved earlier with remember", channel_lessons),
        Tool("add_task", "Add an item to the owner's own to-do list", add_task, {"title": S, "detail": S, "deadline": {**S, "description": "ISO date"}, "priority": I}, ("title",), Risk.LOW, taint_safe=True),
        Tool("finish_task", "Mark one of the owner's tasks as done", finish_task, {"id": S}, ("id",), Risk.LOW, taint_safe=True),
        Tool("list_tasks", "Show the task board", lambda a, c: fenced(tasks.list(50), "Nothing on the task board."), private=True),
        Tool("log_workout", "Record an exercise", log_workout, {"exercise": S, "weight_kg": N, "sets": I, "reps": I, "note": S}, ("exercise", "sets", "reps"), Risk.LOW),
        Tool("workout_history", "Past workouts and volume", workout_history, {"exercise": S}, private=True),
        Tool("log_body", "Record weight, a measurement, calories or protein", log_body, {"metric": S, "value": N, "unit": S}, ("metric", "value", "unit"), Risk.LOW),
        Tool("body_history", "Past measurements and nutrition", body_history, {"metric": S}, private=True),
        Tool("save_job", "Add or update a job in the tracker", save_job, {"company": S, "role": S, "url": S, "status": {**S, "enum": JOB_STATUS}, "deadline": S, "notes": S},
             ("company", "role"), Risk.LOW, taint_safe=True),
        Tool("list_jobs", "Show tracked jobs", lambda a, c: fenced(db.all("SELECT id,company,role,url,status,deadline,notes,applied,follow,contact,mail,tainted FROM jobs ORDER BY updated DESC LIMIT 50"), "No jobs tracked."), private=True),
        Tool("save_person", "Remember someone the owner introduced, once they agree", save_person, {"name": S, "relationship": S, "context": S}, ("name", "relationship"), Risk.LOW),
        Tool("notify_owner", "Send the owner a short update", notify, {"message": S}, ("message",), Risk.LOW, taint_safe=True),
    ]
