"""Mission mode: one big goal, researched while the owner sleeps. ChatGPT and Gemini in the owner's own browser and web search do the
digging; SHADOW's own free models plan the report and write it, and every fact keeps its source. Nothing is sent, bought or posted anywhere."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import re
import time

from . import report
from .actions import Tool
from .gateway import NoProvider

log = logging.getLogger("shadow.missions")
_CALL = r"\W*(?:(?:hey |ok(?:ay)? )?shadow\W+)?(?:(?:please|pls|can you|could you|now)\s+)*"
START = re.compile(rf"(?is){_CALL}(?:(?:start |begin |do )?(?:a |the |my |tonight'?s |new |your )*mission(?: mode)?(?: for tonight| tonight)?(?: is)?(?:\s*[:,—–-]\s*|\s+(?:to|is to)\s+)(?P<a>.{{8,900}})|research (?P<b>.{{8,900}}?) (?:overnight|tonight|while i(?:'?m)? (?:sleep|asleep|sleeping)|when i sleep)\W*)")
ALONE = re.compile(rf"(?i){_CALL}(?:start |begin |turn on |activate |open )?(?:a |the |new )*mission(?: mode)?(?: on)?\W*")
NOW = re.compile(rf"(?i){_CALL}(?:start|begin|do|run) (?:the |my )?mission (?:right )?now\W*")
STATUS = re.compile(rf"(?i){_CALL}(?:how(?:'?s| is) (?:the |my )?mission(?: going)?|mission (?:status|progress|update)|what about (?:the |my )?mission)\W*")
STOP = re.compile(rf"(?i){_CALL}(?:stop|cancel|end|abort) (?:the |my )?mission(?: mode)?\W*")
REPORT = re.compile(rf"(?i){_CALL}(?:(?:show|send|give|open|where is)(?: me)? )?(?:the |my )?mission report\W*")
# When no model can plan: a report always needs these.
PLAIN = (("Background and present situation", "What are the most important facts today about this", "overview latest"), ("The main options", "What are the best options, with what each costs, for this", "best options cost"),
         ("Risks and common mistakes", "What goes wrong and which mistakes do people make with this", "mistakes problems"), ("How to do it", "What are the steps, one after another, for this", "step by step guide"))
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
                f"{'The report comes to your Telegram ' + ('as soon as it is done' if at_once else 'in the morning')}. I only research and prepare: nothing gets sent, bought or posted. You get a proper report with sources, as Word and PDF.")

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
            for _ in range(40 if self.state.get("morning") else 3):  # never into the owner's own typing; at night up to 20 minutes, otherwise the web alone has to do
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

    async def _own(self, prompt: str, tokens: int) -> str:
        for wait in (0, 90, 300):  # the free limits come back within minutes
            await asyncio.sleep(wait)
            try:
                return (await self.core.gateway.chat([{"role": "user", "content": prompt}], agent="research", purpose="agent", private=True, max_tokens=tokens))["content"].strip()
            except NoProvider as exc:
                log.warning("mission: %s", exc.reason)
        return ""

    async def run(self) -> None:
        s = self._set(status="running")
        try:
            if not self.core.awake.until:
                await self.core.awake.begin(10 * 60)
                self._set(awake=True)
            goal = s["goal"]
            if not s.get("plan"):
                got = await report.asked(self._own, report.PLAN.format(goal=goal, today=f"{self.now():%d %B %Y}"), 3500, "sections")
                plan = [{"heading": str(p["heading"])[:80], "question": str(p["question"])[:400], "search": [str(q)[:120] for q in p.get("search") or [] if q][:3] or [str(p["question"])[:200]]}
                        for p in (got.get("sections") if isinstance(got.get("sections"), list) else []) if isinstance(p, dict) and p.get("heading") and p.get("question")][:7]
                s = self._set(plan=plan if len(plan) >= 3 else [{"heading": h, "question": f"{q}: {goal}", "search": [f"{goal[:110]} {w}".strip()]} for h, q, w in PLAIN], title=" ".join(str(got.get("title") or "").split())[:110] or (goal if len(goal) < 80 else goal[:80].rsplit(" ", 1)[0]), sources=[])
            for i, part in enumerate(s["plan"]):
                if i < len(self.state["parts"]):
                    continue  # done before a restart
                seen = {x["url"] or x["title"]: x for x in self.state.get("sources", [])}
                found = await report.gather(part["search"], seen)
                if len(found) < 2:  # the search gave nothing or was asked too often: other words, a little later
                    await asyncio.sleep(8)
                    found += [x for x in await report.gather([part["question"][:120], f"{part['heading']} {goal[:80]}"], seen) if x not in found]
                if not found:
                    found = [x for x in self.state.get("sources", []) if x["url"]][:7]  # what the report has already often answers it
                app, answer = await self._ask(part["question"], list(SITES)[i % 2])
                if answer:
                    found = [*found, {"title": f"{SITES[app]}, answer of {self.now():%d %B %Y} to: {part['question'][:90]}", "url": "", "text": answer[:3300]}]
                sources = list(self.state.get("sources", []))
                for x in found:
                    if "n" not in x:
                        x["n"] = len(sources) + 1
                        sources.append(x)
                others = "; ".join(p["heading"] for p in s["plan"] if p is not part)
                text = await report.section(self._own, goal, part, found, others)
                if more := await report.gaps(self._own, goal, part, text):  # one more round for prices, dates and names that are still missing
                    seen = {x["url"] or x["title"]: x for x in sources}
                    extra = [x for x in await report.gather(more, seen) if x not in found]
                    for x in extra:
                        if "n" not in x:
                            x["n"] = len(sources) + 1
                            sources.append(x)
                    if extra:
                        text = await report.section(self._own, goal, part, [*found, *extra], others)
                self._set(sources=sources, parts=[*self.state["parts"], {"heading": part["heading"], "text": text, "from": app}])
            s = self.state
            if not s["sources"]:
                raise RuntimeError(f"nothing could be found ({s.get('why') or 'no internet'})")
            by = [SITES[a] for a in SITES if any(p["from"] == a for p in s["parts"])]
            end = await report.close(self._own, goal, s["title"], s["parts"])
            text = report.assemble(end, s["parts"], s["sources"], by)
            paths = await report.files(self.core.settings, s["title"], end["subtitle"], text)
            if not paths:
                raise RuntimeError("the report is written, but neither the Word file nor the PDF could be made")
            short = end["summary"] + ("\n\n" + "\n".join(f"- {report.CITE.sub('', f).replace(' .', '.')}" for f in end["findings"][:5]) if end["findings"] else "")
            self._set(status="done", ended=time.time(), path=str(paths[0]), paths=[str(p) for p in paths], report=text[:60000], short=report.CITE.sub("", short), by=by, sources=[])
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
        return (s.get("short") or s.get("report", "")).strip()[:1800]

    async def hand_over(self) -> None:
        s = self.state
        await self.core.notify(f"Your research is done 🫡 {s.get('title') or s['goal'][:120]}\n\n{self.short()}\n\nThe whole report, with its sources, is in your SHADOW files folder as Word and PDF: {s['path'].rsplit(chr(92), 1)[-1]}", True, tainted=True, brief=self.core.PLAIN)
        await self.file()

    async def file(self) -> bool:
        from pathlib import Path
        bot, paths = self.core.telegram, [p for p in map(Path, self.state.get("paths") or [self.state.get("path", "")]) if p.is_file()]
        if getattr(bot, "state", "") != "connected" or not paths:
            return False
        try:
            for path in paths:
                await bot.deliver(path.name, path.read_bytes(), False, "Your research report")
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
