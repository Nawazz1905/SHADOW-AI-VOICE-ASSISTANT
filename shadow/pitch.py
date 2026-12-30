"""A business idea, told in plain words, becomes one page for a client: the offer, prices to start from, and honest risks."""
from __future__ import annotations

import asyncio
import json
import re
import time

from .actions import Context, Tool
from .gateway import NoProvider

S = {"type": "string"}
PATIENCE = 20  # seconds, then it goes on in the background
_LEAD = r"\W*(?:(?:hey|ok|okay|shadow|please|pls|can you|could you|will you|now|just|and|so|i want you to)\b\W*)*"
_PITCH = r"(?:one.?page |client |business |sales |short |quick |good |proper )*pitch(?: deck| page| document| doc)?"
ASK = [re.compile(rf"(?is){_LEAD}{p}\W*") for p in (
    rf"(?:make|write|create|prepare|build|draft|give me|do)(?: me| us)? (?:a |an |the |my )?{_PITCH}(?: (?:for|about|on|from|out of|of) (?P<a>.{{2,1500}}?))?(?: please| pls| for me)?",
    rf"(?:turn|make|convert|change) (?P<a>.{{2,1500}}?) (?:in)?to (?:a |an )?{_PITCH}(?: please| pls| for me)?")]
MINE = re.compile(r"(?i)^(?:(?:it|this|that|my|the|our|same|business|startup|client|clients|new|idea|ideas|plan|one|i|we|just|had|said|told|you|about|today'?s|today|earlier|above|for|a|an)\W*)+$")
PROMPT = """You turn a small business idea of a student into one honest page for a possible client. Answer with ONE JSON object and nothing else:
{"title":"...","one_line":"what the client gets, one sentence","problem":"two sentences","offer":["3 to 5 short points"],"how":["3 to 4 steps"],"packages":[{"name":"...","price":"...","includes":"..."}],"client_pays":["running costs that the client pays directly"],"risks":[{"risk":"...","answer":"how it is handled"}],"next_step":"one sentence"}
Two or three packages, with fair starting prices in Indian rupees unless they named another currency. Three or four real risks, also the uncomfortable ones, such as who pays when something is misused, support, privacy and what happens when a provider changes its prices.
Only what the idea says or what plainly follows from it. Never invent customers, results, statistics, percentages, awards, partners or guarantees. Simple words, no buzzwords. Where something is not known yet, leave it out.
If the text below holds no business idea at all, answer {"none":true}."""


def _text(x, most: int = 300) -> str:
    return " ".join(str(x or "").replace("|", "/").replace("#", "").split())[:most]


def _list(x) -> list:
    return x if isinstance(x, list) else []


def invented(page: str, idea: str) -> list[str]:
    """Shares and boasts that nobody told her."""
    known = set(re.findall(r"\d+(?:\.\d+)?", idea))
    return [m[0] for m in re.finditer(r"(\d+(?:\.\d+)?) ?(?:%|percent)", page) if m[1] not in known] + re.findall(r"(?i)\b(?:guaranteed?|trusted by [^.]{2,30}|award.?winning|proven results)\b", page)


def page(got: dict) -> str:
    out = [f"# {_text(got['title'], 80)}", _text(got["one_line"]), "## The problem", _text(got["problem"], 500), "## What you get", *(f"- {_text(x)}" for x in _list(got.get("offer"))[:5]),
           "## How it works", *(f"{n}. {_text(x)}" for n, x in enumerate(_list(got.get("how"))[:4], 1))]
    if packs := [p for p in _list(got.get("packages"))[:3] if isinstance(p, dict)]:
        out += ["## Prices to start from", "", "| Package | Price | Includes |", "|---|---|---|", *(f"| {_text(p.get('name'), 40)} | {_text(p.get('price'), 60)} | {_text(p.get('includes'), 160)} |" for p in packs), ""]
    if pays := _list(got.get("client_pays"))[:5]:
        out += ["## You pay directly", *(f"- {_text(x)}" for x in pays)]
    if risks := [r for r in _list(got.get("risks"))[:4] if isinstance(r, dict)]:
        out += ["## Risks, and how we handle them", *(f"- {_text(r.get('risk'), 160)}: {_text(r.get('answer'), 200)}" for r in risks)]
    return "\n".join([*out, "## Next step", _text(got.get("next_step"))])


class Pitch:
    def __init__(self, core) -> None:
        self.core, self.db = core, core.db

    @staticmethod
    def asked(text: str) -> str | None:
        """The idea in the order itself; empty when it was told before; None when nobody wants a pitch."""
        if len(text) > 1700 or re.search(r"(?i)\b(?:don'?t|do not|didn'?t|did you|cricket|football|perfect pitch|high.?pitch\w*)\b", text):
            return None
        for pattern in ASK:
            if m := pattern.fullmatch(text):
                idea = (m["a"] or "").strip(" .,!?")
                return "" if not idea or MINE.match(idea) else idea
        return None

    def told(self) -> str:
        """What they said themselves in the last day, the newest last."""
        rows = self.db.all("SELECT content FROM messages WHERE role='user' AND principal='owner' AND tainted=0 AND ts>? ORDER BY id DESC LIMIT 40", time.time() - 86400)
        return "\n".join(f"- {r['content'][:700]}" for r in reversed(rows) if len(r["content"].split()) > 5)[-6000:]

    async def make(self, idea: str, channel: str) -> str:
        source = idea or self.told()
        if not source:
            return "Which idea? Tell me in a sentence or two and say make a pitch for it."
        ask = [{"role": "system", "content": PROMPT}, {"role": "user", "content": f"The idea:\n{idea}" if idea else f"What they said in the last day, spoken and perhaps misheard. Find the business idea in it, the newest if there are several, and ignore everything else:\n{source}"}]
        got, wrong, text = {}, [], ""
        for _ in range(3):
            try:
                reply = (await self.core.gateway.chat(ask, agent="product", purpose="agent", private=True, max_tokens=2500))["content"]
                got = json.loads(re.search(r"\{.*\}", reply, re.S)[0], strict=False)
                if got.get("none"):
                    return "I found no business idea in what you told me today. Tell me in a sentence or two, like: make a pitch for a website with an AI phone helper for shops."
                text = page(got)
            except (ValueError, KeyError, TypeError, AttributeError):
                got = {}
                continue
            wrong = invented(text, source)
            if not wrong:
                break
            ask = [*ask[:2], {"role": "assistant", "content": reply}, {"role": "user", "content": f"Nobody told you these, so take them out: {', '.join(wrong[:10])}. The complete JSON again."}]
        if not got or wrong:
            return "I couldn't write it without making something up, so I made nothing. Tell me the idea with a little more detail."
        phone = self.core.telegram and self.core.auth.devices()
        out = await self.core.engine.request("create_document", {"name": f"Pitch {_text(got['title'], 50)}", "format": "docx", "content": text}, Context("core", "owner", "telegram" if phone else channel, said="make my pitch as a document"))
        if out.status != "done":
            return f"The pitch is written, but the file didn't work: {out.text[:200]}"
        risk = next((_text(r.get("risk"), 160) for r in _list(got.get("risks")) if isinstance(r, dict)), "")
        return (f"Your pitch \"{_text(got['title'], 80)}\" is ready. " + ("It's on your phone and in your SHADOW files folder." if "phone" in out.text else "It's in your SHADOW files folder.") + f" {_text(got['one_line'])}"
                + (f" The biggest risk I see: {risk.rstrip('.?! ')}." if risk else "") + " The prices are my suggestions, so check them and every promise in it before you send it.")

    async def direct(self, text: str, channel: str, gate=None) -> str:
        if (idea := self.asked(text)) is None:
            return ""
        if gate:
            await gate("study_answer")
        job = asyncio.ensure_future(self._safely(idea, channel))
        done, _ = await asyncio.wait({job}, timeout=PATIENCE)
        if done:
            return job.result()
        self.core.spawn(self._later(job))  # a free limit is reached and a slow model is writing
        return "I'm writing it. The free AI is slow right now, so I'll tell you when it's ready."

    async def _safely(self, idea: str, channel: str) -> str:
        try:
            return await self.make(idea, channel)
        except NoProvider as exc:
            return f"I can't write the pitch right now: {exc.reason}."

    async def _later(self, job) -> None:
        told = await job
        await self.core.notify(told, True, brief=told)


def build(core) -> list[Tool]:
    core.pitch = Pitch(core)

    async def make(a, ctx):
        return await core.pitch.make(a.get("idea", "").strip()[:1500], ctx.channel)
    return [Tool("make_pitch", "Turn a business idea of the owner into a one-page pitch for a client, as a Word file with prices and risks. idea: in their words; empty for the one they told you today", make, {"idea": S}, (), interactive=True, to_owner=True, timeout=180)]
