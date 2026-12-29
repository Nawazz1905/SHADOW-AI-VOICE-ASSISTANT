"""Mission mode: one big goal, researched while the owner sleeps. ChatGPT and Gemini in the owner's own browser and web search do the
digging; SHADOW's own free models only split the goal and write the report. Nothing is sent, bought or posted anywhere."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import re
import time

from . import documents, tools_web
from .actions import Tool
from .gateway import NoProvider
from .security import wrap_untrusted

log = logging.getLogger("shadow.missions")
_CALL = r"\W*(?:(?:hey |ok(?:ay)? )?shadow\W+)?(?:(?:please|pls|can you|could you|now)\s+)*"
START = re.compile(rf"(?is){_CALL}(?:(?:start |begin |do )?(?:a |the |my |tonight'?s |new |your )*mission(?: mode)?(?: for tonight| tonight)?(?: is)?(?:\s*[:,—–-]\s*|\s+(?:to|is to)\s+)(?P<a>.{{8,900}})|research (?P<b>.{{8,900}}?) (?:overnight|tonight|while i(?:'?m)? (?:sleep|asleep|sleeping)|when i sleep)\W*)")
ALONE = re.compile(rf"(?i){_CALL}(?:start |begin |turn on |activate |open )?(?:a |the |new )*mission(?: mode)?(?: on)?\W*")
NOW = re.compile(rf"(?i){_CALL}(?:start|begin|do|run) (?:the |my )?mission (?:right )?now\W*")
STATUS = re.compile(rf"(?i){_CALL}(?:how(?:'?s| is) (?:the |my )?mission(?: going)?|mission (?:status|progress|update)|what about (?:the |my )?mission)\W*")
STOP = re.compile(rf"(?i){_CALL}(?:stop|cancel|end|abort) (?:the |my )?mission(?: mode)?\W*")
REPORT = re.compile(rf"(?i){_CALL}(?:(?:show|send|give|open|where is)(?: me)? )?(?:the |my )?mission report\W*")
PLAN = ("Split this goal into 5 research questions that together prepare it completely: facts, options, costs or dates, a plan, and ready-made drafts. Each question must make sense on its own to somebody who does not know the goal. "
        "Answer only with a JSON list of 5 strings.\n\nGoal: {goal}")
WRITE = ("Write the finished report for this goal, in plain English, as Markdown.\nGoal: {goal}\n\nUse only the research below. Where sources disagree or something is unproven, say so. Never invent a fact, price, date or link.\n"
         "Sections: # a short title, ## In short (5 lines at most), ## What I found, ## Ready to use (drafts, lists or a timetable, if the goal needs them), ## Your next steps (everything that needs the owner's yes or their own hands), ## Sources (links that appear below).\n\n{found}")
SITES = {"chatgpt": "ChatGPT", "gemini": "Gemini"}


class Missions:
    def __init__(self, core) -> None:
        self.core, self.db, self.job, self.mine = core, core.db, None, 0.0  # mine: when SHADOW itself last touched the keyboard

    @property
    def state(self) -> dict:
        return self.db.kv_get("mission", {}) or {}

    def _set(self, **new) -> dict:
        state = {**self.state, **new}
        self.db.kv_set("mission", state)
        return state

    def now(self) -> dt.datetime:
        return self.core.planner.now()

    # -- orders --------------------------------------------------------------------
    def begin(self, goal: str, at_once: bool = False) -> str:
        if self.state.get("status") in ("waiting", "running"):
            return f"I'm still on this mission: {self.state['goal'][:120]}. Say stop the mission first if you want a new one."
        now = self.now()
        night = at_once or now.hour >= 21 or now.hour < 5
        start = now if night else now.replace(hour=23, minute=30, second=0, microsecond=0)
        self.db.kv_set("mission", {"goal": " ".join(goal.split())[:900], "status": "waiting", "from": start.timestamp(), "asked": now.timestamp(), "parts": [], "morning": not at_once, "bad": {}, "told": False})
        self.tick()
        when = "I'm starting now" if night else "I start at 11:30 PM, or say start the mission now"
        return (f"Mission accepted 🫡 {when}. I use ChatGPT, Gemini and Google in your browser, so keep the laptop open, unlocked and plugged in. "
                f"{'The report comes to your Telegram ' + ('as soon as it is done' if at_once else 'in the morning')}. I only research and prepare: nothing gets sent, bought or posted.")

    def status(self) -> str:
        s = self.state
        if not s:
            return "There is no mission. Give me one: mission, find the best internships for me and prepare my applications."
        done = len(s["parts"])
        return {"waiting": f"The mission starts at {dt.datetime.fromtimestamp(s['from'], self.now().tzinfo):%I:%M %p}: {s['goal'][:150]}.", "running": f"On it: {done} of {len(s.get('plan') or [1] * 5)} questions researched. Goal: {s['goal'][:150]}.",
                "done": f"The mission is done. Say mission report to get it. Goal: {s['goal'][:150]}.", "stopped": "The last mission was stopped.", "failed": f"The last mission failed: {s.get('why', '')}."}[s["status"]]

    async def stop(self) -> str:
        if self.state.get("status") not in ("waiting", "running"):
            return "No mission is running."
        self._set(status="stopped")
        if self.job and not self.job.done():
            self.job.cancel()
        await self._sleep_again()
        return "Mission stopped. What I had found so far is kept."

    # -- the work --------------------------------------------------------------------
    def tick(self) -> None:
        """Called regularly: starts or goes on with a mission, also after a restart, and brings the report in the morning."""
        s = self.state
        if s.get("status") in ("waiting", "running") and time.time() >= s["from"] and not self.core.engine.locked and (not self.job or self.job.done()):
            self.job = self.core.spawn(self.run())
        elif s.get("status") == "done" and not s["told"] and (not s["morning"] or 7 <= self.now().hour < 22):
            self._set(told=True)
            self.core.spawn(self.hand_over())

    async def _sleep_again(self) -> None:
        if self.state.get("awake"):
            self._set(awake=False)
            await self.core.awake.end()

    def _taken(self) -> bool:
        """Is the owner using the laptop? What SHADOW typed itself does not count."""
        from .modes import idle
        quiet = idle()
        return quiet < 120 and time.time() - quiet > self.mine + 3

    async def _ask(self, question: str, first: str) -> tuple[str, str]:
        """One question to ChatGPT or Gemini in the browser, the other one if the first does not answer."""
        for app in (first, *(a for a in SITES if a != first)):
            bad = self.state.get("bad", {})
            if bad.get(app, 0) >= 2:
                continue
            for _ in range(40):  # never into the owner's own typing; up to 20 minutes
                if not self._taken():
                    break
                await asyncio.sleep(30)
            else:
                return "", ""
            try:
                answer = await self.core.courier.ask(app, f"{question} Answer in at most 450 words, with concrete facts, numbers and links to sources where you have them.")
                self.mine = time.time()
                if len(answer) > 80:
                    self._set(bad={**bad, app: 0})
                    return app, answer
                why = "no readable answer"
            except Exception as exc:
                self.mine, why = time.time(), f"{type(exc).__name__}: {str(exc)[:150]}"
            log.warning("mission, %s: %s", app, why)
            self._set(bad={**bad, app: bad.get(app, 0) + 1}, why=f"{SITES[app]}: {why}")
        return "", ""

    async def _web(self, question: str) -> str:
        try:
            rows = await tools_web.search(question[:300])
        except Exception as exc:
            log.warning("mission search: %s", type(exc).__name__)
            return ""
        out = [f"{r.get('title', '')} ({r.get('href', '')}): {r.get('body', '')}" for r in rows[:6]]
        for r in rows[:2]:
            try:
                kind, html = await asyncio.wait_for(tools_web.fetch(r["href"]), 25)
                out.append(f"From {r['href']}: {tools_web.page_text(html)[:1500]}")
            except Exception:
                continue
        return "\n".join(out)

    async def _own(self, prompt: str, tokens: int) -> str:
        for wait in (0, 90, 300):  # the free limits come back within minutes
            await asyncio.sleep(wait)
            try:
                return (await self.core.gateway.chat([{"role": "user", "content": prompt}], agent="research", purpose="chat", private=True, max_tokens=tokens))["content"].strip()
            except NoProvider as exc:
                log.warning("mission: %s", exc.reason)
        return ""

    async def run(self) -> None:
        s = self._set(status="running")
        try:
            if not self.core.awake.until:
                await self.core.awake.begin(10 * 60)
                self._set(awake=True)
            if not s.get("plan"):
                found = re.search(r"(?s)\[.*\]", await self._own(PLAN.format(goal=s["goal"]), 700))
                try:
                    plan = [str(q).strip()[:400] for q in json.loads(found[0]) if str(q).strip()][:6] if found else []
                except ValueError:
                    plan = []
                g = s["goal"]
                s = self._set(plan=plan if len(plan) >= 3 else [f"What are the most important facts to know for this goal: {g}", f"What are the best options, with costs and dates, for this goal: {g}", f"What mistakes do people make with this goal: {g}", f"Give a step by step plan for this goal: {g}", f"Write the drafts, lists or templates needed for this goal: {g}"])
            for i, question in enumerate(s["plan"]):
                if i < len(self.state["parts"]):
                    continue  # done before a restart
                web = await self._web(question)
                app, answer = await self._ask(question, list(SITES)[i % 2])
                self._set(parts=[*self.state["parts"], {"q": question, "from": app, "answer": answer[:6000], "web": web[:4000]}])
            s = self.state
            if not any(p["answer"] or p["web"] for p in s["parts"]):
                raise RuntimeError(f"nothing could be found ({s.get('why') or 'no internet'})")
            found = "\n\n".join(f"### {p['q']}\n" + (wrap_untrusted(SITES[p["from"]], p["answer"][:3500]) if p["answer"] else "") + ("\n" + wrap_untrusted("web search", p["web"][:1800]) if p["web"] else "") for p in s["parts"])
            report = await self._own(WRITE.format(goal=s["goal"], found=found), 3500)
            if len(report) < 200:  # no free model had room: the findings themselves are better than nothing
                report = f"# {s['goal'][:80]}\n\nMy own free limits were used up, so these are the findings as they came in.\n\n" + "\n\n".join(f"## {p['q']}\n{p['answer'] or p['web']}" for p in s["parts"])
            by = [SITES[a] for a in SITES if any(p["from"] == a for p in s["parts"])]
            report += f"\n\nResearched with {', '.join([*by, 'web search'])}. AI answers can be wrong, so check what matters before you act on it."
            path = await documents.create(self.core.settings, "Mission " + re.sub(r"[^\w ]", "", s["goal"])[:50].strip(), "docx", report)
            self._set(status="done", ended=time.time(), path=str(path), report=report[:20000], by=by)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("mission failed")
            self._set(status="failed", why=str(exc)[:200])
            await self.core.notify(f"The mission didn't work out: {str(exc)[:200]}.", True, brief="The mission didn't work out.")
        await self._sleep_again()
        self.tick()

    def short(self) -> str:
        s = self.state
        part = re.search(r"(?is)##\s*in short\s*\n(.+?)(?=\n##|\Z)", s.get("report", ""))
        return (part[1] if part else s.get("report", "")).strip()[:1200]

    async def hand_over(self) -> None:
        s = self.state
        await self.core.notify(f"Mission done 🫡 {s['goal'][:120]}\n\n{self.short()}\n\nThe whole report is in your files: {s['path'].rsplit(chr(92), 1)[-1]}", True, tainted=True, brief=self.core.PLAIN)
        await self.file()

    async def file(self) -> bool:
        from pathlib import Path
        bot, path = self.core.telegram, Path(self.state.get("path", ""))
        if getattr(bot, "state", "") != "connected" or not path.is_file():
            return False
        try:
            await bot.deliver(path.name, path.read_bytes(), False, "Your mission report")
            return True
        except Exception as exc:
            log.warning("the report file did not reach the phone: %s", type(exc).__name__)
            return False


async def direct(core, text: str, channel: str) -> str:
    m, asked = core.missions, core.db.kv_get("mission_ask", 0)
    if hit := START.fullmatch(text):
        return m.begin(hit["a"] or hit["b"], bool(re.search(r"(?i)\b(?:right now|start now)\W*$", text)))
    if ALONE.fullmatch(text):
        core.db.kv_set("mission_ask", time.time())
        return "Mission mode. What's the one big goal? Tell me in a sentence or two."
    if NOW.fullmatch(text):
        if m.state.get("status") != "waiting":
            return m.status()
        m._set(**{"from": time.time(), "morning": False})
        m.tick()
        return "Starting the mission now. Leave the laptop alone for a bit, I need its browser."
    if STATUS.fullmatch(text):
        return m.status()
    if STOP.fullmatch(text):
        return await m.stop()
    if REPORT.fullmatch(text):
        if m.state.get("status") != "done":
            return m.status()
        sent = await m.file() if channel == "telegram" or re.search(r"(?i)\bsend\b", text) else False
        return m.short() + ("" if sent else f"\n\nThe whole report: {m.state['path']}")
    if time.time() - asked < 600:
        core.db.kv_set("mission_ask", 0)
        from .core import ORDER
        if re.fullmatch(r"(?i)\W*(?:no|nothing|never ?mind|cancel|stop|leave it)\b.{0,20}", text):
            return "Okay, no mission tonight."
        if len(text.split()) >= 3 and not text.rstrip().endswith("?") and not re.match(r"(?i)\W*(?:open|close|play|turn|lock|mute)\b", text) or ORDER.match(text) and len(text.split()) >= 5:
            return m.begin(text)
    return ""


def build(core) -> list[Tool]:
    core.missions = Missions(core)
    return []
