"""The owner's own workout split and the sets they really did. Kept and told by the program, so no AI can invent an exercise or a number."""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
import time

from .actions import Context, Risk, Tool

log = logging.getLogger("shadow.gym")
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_DAY = "|".join(DAYS)
_SETS = re.compile(r"(?i)^\s*\d+\s*[×x*]\s*\d.*$")
_WORK = r"(?:work ?out|gym)(?: (?:plan|routine|split|list|schedule))?"
WANT = re.compile(rf"(?i)(?:\b(?:send|sent|text|give|show|tell|what(?:'?s| is)?|which|share|forward|need|bhej\w*|bata\w*|dikha\w*)\b.{{0,60}}?\b(?:{_WORK}|exercises)\b|^\W*(?:and |so |shadow |my )*(?:(?:today|tomorrow|tonight|{_DAY})(?:'?s)? |aaj ka |kal ka )?(?:work ?out (?:plan|routine|split|list)|(?<=s )work ?out|(?<=ka )work ?out)\b.{{0,30}}$)")
NOT_WANT = re.compile(r"(?i)\b(?:rate|how was|how did|done|finished|completed|logged?|make|create|change|edit|add|remove|delete|build|new|form|sheet|template|music|songs?|playlist|why|remind|history|last (?:week|time)|video|reel|friend|start|stop|mode|tips?|better|should i)\b")
_WHEN = r"(?:\s*,?\s*(?:from (?:the )?(?:next (?:time|week|session)|now|today|tomorrow)(?: on(?:wards)?)?|every (?:time|week)|also|too|as well|please|pls|bro|okay|ok))*\W*"
_X = r"(?P<x>[^\W\d][\w \-/&()]{2,50}?)(?:\s*[,(:-]?\s*(?:for |with )?(?P<s>\d+)\s*(?:sets?(?: of| x| ×)?|[x×*])\s*(?P<r>\d+(?:\s*(?:-|–|to)\s*\d+)?)?\s*(?:reps?|times)?\)?)?"
_D = rf"(?:my |the |every )?(?P<d>today|tomorrow|{_DAY}|[a-z][a-z +&]{{2,20}}?)(?:'?s)?(?: ?(?:day|days|workout|work ?out|session|split|routine|plan|list))*"
_L = r"\W*(?:(?:hey|ok|okay|shadow|please|pls|can you|could you|and|also)\b\W*)*"
ADD_EX = re.compile(rf"(?i){_L}(?:add|put|include) {_X} (?:on|to|in|into|for|at) {_D}{_WHEN}")
DROP_EX = re.compile(rf"(?i){_L}(?:remove|delete|drop|take out) {_X} (?:from|on|of|in) {_D}{_WHEN}")
SWAP_EX = re.compile(rf"(?i){_L}(?:replace|swap|change) (?P<old>[^\W\d][\w \-/&()]{{2,50}}?) (?:with|for|to|by) {_X} (?:on|in|for|from|at) {_D}{_WHEN}")
DONE = re.compile(r"(?i)\W*(?:(?:i'?m|im|i am|okay|ok|and|just|finally|i|have|all|shadow)\W+)*(?:done|finished|completed|over)(?: (?:wid|with|for|my|the|today'?s|today|a))*\s*(?:work ?out|gym|session)(?: (?:done|today|now|for today|bro|yaar|is done))*\W*|\W*(?:my |today'?s |the )?(?:work ?out|gym)(?: is)? (?:done|over|finished|complete|ho gaya|khatam)\W*")
ABOUT = re.compile(r"(?i)\b(?:rate|review|how (?:was|did)|analy[sz]e|feedback|summar\w+|rating|score)\b.*\b(?:work ?out|gym|session)\b")
_ONE = re.compile(r"(?i)^\W*(?:(?:warm ?up )?set\s*\d+\s*[:.)-]*\s*)?(?:(?P<kg>\d+(?:\.\d+)?)\s*(?P<unit>kgs?|kilos?)(?:\s*/?\s*(?:per |each )?(?:side|hand))?\s*[-–—x×*,:]*\s*)(?P<reps>\d+)\s*(?:reps?|times)?\W*$|^\W*set\s*\d+\s*[:.)-]*\s*(?P<bare>\d+)\s*reps?\W*$")


def words(name: str) -> list[str]:
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in re.findall(r"[a-z]+", name.lower()) if w not in ("the", "machine", "my")]


def same(said: str, names) -> str:
    """The exercise of today's list that somebody means by "iso lat pulldown"; empty when it is not clearly one of them."""
    mine = words(said)
    if len(mine) < 2:
        return ""
    hits = [n for n in names if all(any(t.startswith(w) or w.startswith(t) for t in words(n)) for w in mine)]
    return min(hits, key=len) if hits else ""


def parse_split(text: str) -> dict:
    """A split as people paste it, with headings per day and tables or lists: {"thursday": {"name": "Pull", "do": [[exercise, sets]]}}."""
    split, names, now = {}, {}, None
    for raw in text.replace("\\.", ".").splitlines():
        line = raw.strip().strip("*").strip()
        cells = [c.strip(" *") for c in line.strip("|").split("|")] if line.startswith("|") else []
        if cells:
            if len(cells) >= 2 and cells[0].lower() in DAYS:
                names[cells[0].lower()] = cells[1][:60]
            elif len(cells) >= 2 and now and _SETS.match(cells[1]):
                split.setdefault(now, []).append([cells[0][:80], cells[1][:40]])
            continue
        day = re.search(rf"(?i)\b({_DAY})\b\s*(?:\([^)]*\))?\s*[-–—:]*\s*(.*)$", line)
        if day and (raw.lstrip().startswith("#") or re.match(rf"(?i)\W*(?:{_DAY})\b", line) and len(line) < 60):
            now = day[1].lower()
            if (name := day[2].strip(" *:-–—")) and len(name) < 60:
                names.setdefault(now, name)
        elif raw.lstrip().startswith("#"):
            now = None
        elif now and (m := re.match(r"(?i)^\W*(?:\d+[.)]\s*)?([a-z][\w /()&'-]{2,60}?)\s*[-–—:]\s*(\d+\s*(?:sets?\s*)?[×x*]\s*\d.*)$", line)):
            split.setdefault(now, []).append([m[1].strip(), m[2].strip()[:40]])
    for day, do in split.items():
        seen: set = set()
        split[day] = [x for x in do if not (x[0].lower() in seen or seen.add(x[0].lower()))]
    if len(split) < 3:
        return {}
    return {d: {"name": names.get(d, ""), "do": split.get(d, [])} for d in DAYS if d in split or d in names}


def parse_sets(text: str) -> tuple[str, list[tuple[float, int]]] | None:
    """"Lat row - / 35 kgs - 8 reps / 30 kgs - 10 reps": the exercise and every set as it was typed."""
    lines = [x.strip() for x in text.strip().splitlines() if x.strip()]
    if not 2 <= len(lines) <= 15:
        return None
    name = lines[0].strip(" -–—:.*")
    if not re.fullmatch(r"(?i)[a-z][a-z '()/&–-]{2,60}", name) or re.fullmatch(r"(?i)(?:my |today'?s )?(?:work ?out|gym)(?: \w+)?", name):
        return None
    sets = []
    for line in lines[1:]:
        if not (m := _ONE.match(line)):
            return None
        sets.append((float(m["kg"] or 0), int(m["reps"] or m["bare"])))
    return (name, sets) if all(k <= 500 and 1 <= r <= 500 for k, r in sets) else None


REST = re.compile(r"(?i)\W*(?:(?:hey |ok )?shadow\W+)?(?:(?:start |set )?(?:the |a |my )?rest(?: timer)?(?: (?:to|for|of|at))?\s*(?P<n>\d+)?\s*(?P<u>s|sec\w*|m|min\w*)?|(?:turn )?(?:the )?rest timer (?P<off>off|on)|(?:stop|turn off|disable) (?:the )?rest (?:timer|pings?)(?P<stop>))\W*")
REPORT = re.compile(r"(?i)\W*(?:(?:hey |ok )?shadow\W+)?(?:(?:show|send|give|tell)(?: me)? )?(?:my |the )?(?:weekly )?(?:gym|work ?out|fitness) (?:report|progress)(?: (?:for |of )?(?:this |the |last )?week)?(?: please| pls)?\W*")
SKIP = re.compile(r"(?i)\bskip(?:ping|ped)?\b")


class Gym:
    def __init__(self, core) -> None:
        self.core, self.db, self.timer = core, core.db, None

    # -- gym buddy ---------------------------------------------------------------
    def skipped(self) -> list[str]:
        have = self.db.kv_get("gym_skip", {}) or {}
        return have.get("do", []) if have.get("day") == self.core.planner.now().date().isoformat() else []

    def skip(self, text: str) -> str:
        """"Lat pullover but I'm skipping it" or just "skip it"."""
        left, said = self.open(), words(text)
        fits = lambda n: len([w for w in words(n) if any(t.startswith(w) or w.startswith(t) and len(t) > 2 for t in said)]) / max(1, len(words(n)))
        name = max(left, key=fits, default="")
        if not name or fits(name) < .6:
            if not left or not re.fullmatch(r"(?i)\W*(?:i'?m |i |let'?s |will |i'?ll |gonna )*skip(?:ping)?(?: (?:it|this|that|this one|that one|next|the next one))?(?: (?:today|now|bro|yaar))*\W*", text):
                return ""
            name = left[0]
        self.db.kv_set("gym_skip", {"day": self.core.planner.now().date().isoformat(), "do": [*self.skipped(), name]})
        return f"Okay, {name} is skipped for today. " + (self.next_line() or "That was the last one. Say done with workout when you're finished 💪")

    def open(self) -> list[str]:
        return [n for n in self.missing() if n not in self.skipped()]

    def next_line(self, just: str = "") -> str:
        """What comes now, from the owner's own split."""
        plan = self.today()["do"]
        if not plan:
            return ""
        names, now = [n for n, _ in plan], ""
        if just:
            now = next((n for n in names if n.lower().replace("-", " ") == just.lower().replace("-", " ")), "") or same(just, names)
        if now and (m := re.match(r"\d+", dict(plan)[now])):
            did = sum(r["sets"] for r in self.logged() if r["exercise"] == now.lower().replace("-", " ") or same(r["exercise"], names) == now)
            if 0 < did < int(m[0]):
                return f"{int(m[0]) - did} more set{'s' if int(m[0]) - did > 1 else ''} of {now} on the plan."
        left = self.open()
        if not left:
            return "That was the last one on today's plan 🎉"
        after = [n for n in left if now and names.index(n) > names.index(now)]
        name = (after or left)[0]
        return f"Next: {name}, {dict(plan)[name]}{self.last(name)}."

    # -- rest --------------------------------------------------------------------
    def rest(self, seconds: int = 0) -> int:
        """One ping when the rest is over; a new set starts it anew."""
        if self.timer and not self.timer.done():
            self.timer.cancel()
        seconds = max(10, min(900, seconds or self.db.kv_get("rest_seconds", 90)))

        async def wait() -> None:
            await asyncio.sleep(seconds)
            try:
                await to_phone(self.core, f"⏱️ Rest is over. {self.next_line() or 'Next set, go 💪'}")
            except Exception as exc:
                log.warning("no rest ping: %s", exc)
        self.timer = self.core.spawn(wait())
        return seconds

    def after_set(self, name: str, channel: str) -> str:
        line = self.next_line(name)
        if channel == "telegram" and line and "last one" not in line and self.db.kv_get("rest_on", True):
            line += f"\n⏱️ Resting {self.rest()} seconds, I'll ping you."
        return line

    # -- once a week ---------------------------------------------------------------
    def report(self, last: bool = False) -> str:
        """What got stronger, what was skipped and what to push next. Only from what was logged."""
        now = self.core.planner.now()
        first = now.date() - dt.timedelta(days=now.weekday() + 7 * last)
        a = dt.datetime.combine(first, dt.time(), now.tzinfo).timestamp()
        rows = self.db.all("SELECT * FROM workouts WHERE ts<? ORDER BY ts", a + 7 * 86400)
        week, before = [r for r in rows if r["ts"] >= a], {}
        if not week:
            return ""
        for r in rows:
            if r["ts"] < a and r["weight_kg"]:
                before[r["exercise"]] = max(before.get(r["exercise"], (0, 0)), (r["weight_kg"], r["reps"]))
        best: dict[str, tuple] = {}
        for r in week:
            if r["weight_kg"]:
                best[r["exercise"]] = max(best.get(r["exercise"], (0, 0)), (r["weight_kg"], r["reps"]))
        show = lambda t: f"{t[0]:g} kg × {t[1]}"
        up = [f"{n} {show(before[n])} → {show(t)}" for n, t in best.items() if n in before and t > before[n]]
        down = [f"{n} {show(before[n])} → {show(t)}" for n, t in best.items() if n in before and t < before[n]]
        days = {dt.datetime.fromtimestamp(r["ts"], now.tzinfo).date() for r in week}
        since, missed, left = self.db.kv_get("gym_split_since", now.date().isoformat()), [], []
        for i in range(7):
            day = first + dt.timedelta(days=i)
            plan = self.split.get(DAYS[i], {})
            if not plan.get("do") or day.isoformat() < since or day > now.date() or day == now.date() and day not in days:
                continue
            if day not in days:
                missed.append(f"{day:%A} ({plan['name'] or 'workout'})")
                continue
            names, did = [n for n, _ in plan["do"]], {r["exercise"] for r in week if dt.datetime.fromtimestamp(r["ts"], now.tzinfo).date() == day}
            left += [n for n in names if not any(d == n.lower().replace("-", " ") or same(d, names) == n for d in did)]
        push = [f"{n}: {self.core.life.next_set(n)}" for n in list(dict.fromkeys(r["exercise"] for r in reversed(week) if r["weight_kg"]))[:3]]
        out = [f"🏋️ Gym report: {len(days)} day{'s' if len(days) > 1 else ''}, {sum(r['sets'] for r in week)} sets"]
        out += [f"Stronger: {'; '.join(up)}"] if up else ["Stronger: nothing to compare yet, these are your starting numbers."] if not before else []
        out += [f"Lighter than your best: {'; '.join(down[:4])}"] if down else []
        out += [f"Missed days: {', '.join(missed)}"] if missed else []
        out += [f"Skipped exercises: {', '.join(dict.fromkeys(left))}"] if left else []
        out += ["Push next, if form and recovery feel good:\n" + "\n".join(f"- {p}" for p in push)] if push else []
        return "\n".join(out)

    @property
    def split(self) -> dict:
        return self.db.kv_get("gym_split", {}) or {}

    def save(self, split: dict) -> str:
        self.db.kv_set("gym_split", split)
        if not self.db.kv_get("gym_split_since", ""):
            self.db.kv_set("gym_split_since", self.core.planner.now().date().isoformat())
        return "Saved your whole split, exactly as you sent it:\n" + "\n".join(f"- {d.capitalize()}: {v['name'] or 'workout'}" + (f", {len(v['do'])} exercises" if v["do"] else "") for d, v in split.items()) + "\nAsk me \"today's workout plan\" any time."

    def _days(self, word: str) -> list[str]:
        """The days somebody means by "pull day", "friday" or "today"."""
        word = word.lower().strip()
        if word in ("today", "tomorrow", *DAYS):
            day = word if word in DAYS else DAYS[(self.core.planner.now().weekday() + (word == "tomorrow")) % 7]
            return [day] if day in self.split else []
        mine = set(words(word))
        return [d for d, v in self.split.items() if mine and mine <= set(words(v["name"]))]

    def change(self, text: str) -> str:
        """One exercise more, less or another one, in the split itself."""
        for pattern, do in ((SWAP_EX, "swap"), (ADD_EX, "add"), (DROP_EX, "drop")):
            if not (m := pattern.fullmatch(text)) or not (days := self._days(m["d"])):
                continue
            split, said, name = self.split, [], " ".join(m["x"].split())
            name = name[0].upper() + name[1:]
            for d in days:
                do_list, day = split[d]["do"], f"{d.capitalize()}, {split[d]['name'] or 'workout'}"
                key = lambda t: [re.sub(r"s$", "", w) for w in words(t)]
                at = lambda t: next((i for i, (n, _) in enumerate(do_list) if key(n) == key(t)), None) if key(t) else None
                near = lambda t: i if (i := at(t)) is not None else next((i for i, (n, _) in enumerate(do_list) if n == same(t, [n])), None)
                sets = f"{m['s']} × {re.sub(r' *(?:-|–|to) *', '–', m['r'])}" if m["s"] and m["r"] else ""
                if do == "add":
                    if (i := at(name)) is not None:
                        if sets and do_list[i][1] != sets:
                            said.append(f"{do_list[i][0]} on {day}: {sets} now, it was {do_list[i][1]}.")
                            do_list[i][1] = sets
                        else:
                            said.append(f"{do_list[i][0]} is already on {day}: {do_list[i][1]}.")
                        continue
                    do_list.append([name[:80], sets or "3 × 10–12"])
                    said.append(f"Added to {day}: {name}, {do_list[-1][1]}." + ("" if sets else f" Other sets? Say: add {name.lower()} 4x12 to {m['d'].lower()}{'' if m['d'].lower() in DAYS else ' day'}."))
                elif (i := near(m["old"] if do == "swap" else name)) is None:
                    said.append(f"{(m['old'] if do == 'swap' else name).capitalize()} isn't on {day}.")
                elif do == "drop":
                    said.append(f"Off {day}: {do_list.pop(i)[0]}.")
                else:
                    said.append(f"On {day}: {name} instead of {do_list[i][0]}.")
                    do_list[i] = [name[:80], sets or do_list[i][1]]
            self.db.kv_set("gym_split", split)
            return "\n".join(said)
        return ""

    def tick(self) -> None:
        """Trained is trained: the workout on today's plan is ticked too."""
        day, name = self.core.planner.now().date(), self.today()["name"].lower()
        for r in self.core.planner.items(day):
            title = r["title"].lower()
            if not r["done"] and re.search(r"\b(?:work ?out|gym|training)\b", title) and not re.search(r"\b(?:get|send|ask|buy|plan|details)\b", title) and (name.split(" ")[0] in title or re.fullmatch(r"(?:my |the )?(?:work ?out|gym|training)(?: session)?", title)):
                self.core.planner.tick(r["id"], day)

    def today(self) -> dict:
        return self.split.get(DAYS[self.core.planner.now().weekday()]) or {"name": "", "do": []}

    def logged(self) -> list[dict]:
        now = self.core.planner.now()
        return self.db.all("SELECT exercise,weight_kg,sets,reps FROM workouts WHERE ts>=? AND ts<=? ORDER BY ts,id", now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp(), now.timestamp() + 1)

    def last(self, name: str) -> str:
        rows = self.db.all("SELECT exercise,weight_kg,reps,ts FROM workouts ORDER BY ts DESC LIMIT 300")
        hit = next((r for r in rows if r["exercise"] == name.lower().replace("-", " ") or same(r["exercise"], [name])), None)
        return f", last time {hit['weight_kg']:g} kg × {hit['reps']}" if hit and hit["weight_kg"] else ""

    def plan(self, day: dt.date) -> str:
        have = self.split.get(DAYS[day.weekday()])
        if not have:
            return ""
        head = f"{day:%A}: {have['name'] or 'workout'}"
        return head + (" 💪\n" + "\n".join(f"{i}. {n}: {s}{self.last(n)}" for i, (n, s) in enumerate(have["do"], 1)) if have["do"] else ".")

    def week(self) -> str:
        return "\n".join(f"- {d.capitalize()}: {v['name'] or 'workout'}" + (f" ({len(v['do'])} exercises)" if v["do"] else "") for d, v in self.split.items())

    def summary(self) -> str:
        """What was logged today, set by set."""
        groups: dict[str, list[str]] = {}
        for r in self.logged():
            one = f"{r['weight_kg']:g} kg × {r['reps']}" if r["weight_kg"] else f"{r['reps']} reps"
            groups.setdefault(r["exercise"], []).extend([one] * min(20, r["sets"]))
        return "\n".join(f"- {n.capitalize()}: {', '.join(s)}" for n, s in groups.items())

    def missing(self) -> list[str]:
        done = {r["exercise"] for r in self.logged()}
        plan = [n for n, _ in self.today()["do"]]
        return [n for n in plan if not any(d == n.lower().replace("-", " ") or same(d, plan) == n for d in done)]


async def direct(core, text: str, channel: str) -> str:
    """The split, the sets and the plan for a day, without any AI."""
    g = core.gym
    if len(text) > 300 and (split := parse_split(text)):
        return g.save(split)
    if len(text) < 160 and g.split and (told := g.change(text)):
        return told
    if (found := parse_sets(text)) and channel != "voice":
        name = same(found[0], [n for n, _ in g.today()["do"]]) or found[0]
        for kg, reps in found[1]:
            out = await core.engine.request("log_workout", {"exercise": name, "weight_kg": kg, "sets": 1, "reps": reps}, Context("fitness", "owner", channel, said=text))
            if out.status != "done":
                return "That wasn't logged: " + re.sub(r"^\w+(?:Error|Denied): ", "", out.text)
        return f"Logged {name}: " + ", ".join(f"{kg:g} kg × {reps}" if kg else f"{reps} reps" for kg, reps in found[1]) + ". 💪" + (f"\n{after}" if (after := g.after_set(name, channel)) else "")
    if len(text) < 60 and (m := REST.fullmatch(text)):
        if m["off"] or m["stop"] is not None:
            g.db.kv_set("rest_on", m["off"] == "on")
            if m["off"] != "on" and g.timer:
                g.timer.cancel()
            return "Rest pings are on." if m["off"] == "on" else "Rest pings are off. Say rest timer on to get them back."
        n = int(m["n"] or 0) * (60 if (m["u"] or "").lower().startswith("m") or not m["u"] and int(m["n"] or 0) in range(1, 10) else 1)
        if n:
            g.db.kv_set("rest_seconds", max(10, min(900, n)))
        return f"⏱️ Resting {g.rest(n)} seconds. I'll ping your Telegram."
    if REPORT.fullmatch(text):
        return g.report("last week" in text.lower()) or "Nothing from the gym is logged for that week yet."
    if len(text) < 90 and SKIP.search(text) and g.today()["do"] and g.logged() and (told := g.skip(text)):
        return told
    if len(text) < 80 and DONE.fullmatch(text) and (did := g.summary()):
        left = g.missing()
        g.tick()
        if g.timer:
            g.timer.cancel()
        if channel == "voice":
            return f"Nice work. You logged {did.count(chr(10)) + 1} exercises today." + (f" Not logged: {', '.join(left[:4])}." if left else "")
        return f"Good work 💜 Logged today:\n{did}" + (f"\nNot logged: {', '.join(left)}" if left else "\nEverything on the plan is done.")
    if len(text) < 260 and g.split and WANT.search(text) and not NOT_WANT.search(text):
        day = re.search(rf"(?i)\b(tomorrow|kal|{_DAY})\b", text)
        if re.search(r"(?i)\b(?:split|whole|full week|weekly|week|all days)\b", text) and not day:
            told, short = g.week(), "your whole split"
        else:
            date = core.planner.date(day[1]) if day else core.planner.now().date()
            told = g.plan(date)
            short = told.split("\n")[0].strip(" 💪.")
        if not told:
            return ""
        phone = channel != "telegram" and re.search(r"(?i)\btelegram|\btg\b|\bphone\b|\b(?:send|sent|text)\b", text)
        if not phone:
            return told if channel != "voice" else ". ".join(re.sub(r"^\d+\. |, last time.*", "", x) for x in told.replace(" 💪", "").split("\n"))
        try:
            await to_phone(core, told)
        except Exception as exc:
            log.warning("the plan did not reach the phone: %s", exc)
            return f"I couldn't reach your Telegram just now. {short}. Ask me again in a minute."
        return f"It's on your Telegram now. {short}."
    return ""


async def to_phone(core, text: str) -> None:
    if not core.telegram or core.db.kv_get("devices_suspended", False) or not core.auth.devices():
        raise RuntimeError("no phone is connected on Telegram")
    await core.telegram.tell(text)
    core.memory.add_message("telegram", "owner", "assistant", text, True)  # part of that chat, so an answer makes sense


def build(core) -> list[Tool]:
    core.gym = Gym(core)

    async def text_me(a, ctx):
        if ctx.channel == "telegram" and not ctx.task_id:
            raise ValueError("this chat is the owner's Telegram already: write the thing itself as your answer")
        if not (text := (a.get("text") or "").strip()):
            raise ValueError("give the whole text")
        if re.search(r"(?i)\bplaylist\b", text) and (re.search(r"(?i):|\bhere", text) and "http" not in text or re.search(r"(?i)https?://(?!(?:[\w-]+\.)*(?:youtube\.com|youtu\.be|spotify\.com)/\S*[\w-]{8})", text)):
            raise ValueError("names of songs or an invented link are no playlist. Call make_playlist first (more_tools, group watch, if you do not see it), it gives a link that opens on the phone and can send it")
        await to_phone(core, text[:3500])
        return "It arrived on the owner's Telegram."

    def plan(a, ctx):
        return core.gym.plan(core.planner.date(a.get("day", ""))) or "No workout split is saved. Ask the owner for it, never make one up."

    return [Tool("text_me", "Send a text to the owner's own Telegram. text is the complete content itself, not a description of it", text_me, {"text": {"type": "string"}}, ("text",), Risk.LOW, taint_safe=True),
            Tool("workout_plan", "The exercises, sets and repetitions of the owner's own workout split for a day", plan, {"day": {"type": "string"}}, private=True)]
