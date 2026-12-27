"""Sleep log, focus timer, streaks, the Sunday recap, and who owes whom. Everything stays in the table of the tracker."""
from __future__ import annotations

import datetime as dt
import re
import time

from .actions import Risk, Tool, Untrusted

S, N = {"type": "string"}, {"type": "number"}
_CALL, _END = r"\W*(?:(?:hey |ok(?:ay)? )?shadow\W+)?(?:please |can you |could you )?", r"(?: please| pls| yaar| bro)?\W*"
_RS, _AMT = r"(?:rs\.?|inr|₹|rupees)?\s*", r"(?P<n>\d[\d,]*(?:\.\d+)?)\s*(?:rs\.?|inr|₹|rupees|bucks)?"
_WHO, _WHY = r"(?P<who>[a-z][\w.]*(?: [a-z][\w.]*)?)", r"(?: (?:for|on) (?P<why>[\w &'-]{2,60}?))?"
SLEPT = re.compile(rf"(?i){_CALL}(?:i )?slept (?:for )?(?:about |around |only |like )?(?P<h>\d{{1,2}}(?:\.\d+)?) ?(?:h|hrs?|hours?)(?: (?:and )?(?P<m>\d{{1,2}}) ?(?:m|mins?|minutes?))?(?: (?:last night|today))?{_END}")
SLEPT_AT = re.compile(r"(?i)\bi (?:only |actually |just )?(?:slept|went to (?:sleep|bed)|fell asleep) (?:at |like |around |about |only |by )*(?P<h>\d{1,2})(?:[:.](?P<m>\d\d))? ?(?P<ap>am|pm|a\.m|p\.m|o'?clock|baje)?(?! ?(?:h\b|hrs?|hours?|min|times|days))")
WOKE_AT = re.compile(r"(?i)\bwoke up (?:at |like |around |about |only |by )*(?P<h>\d{1,2})(?:[:. -](?P<m>\d\d))? ?(?P<ap>am|pm)?")
SLEEP_ASK = re.compile(rf"(?i){_CALL}(?:how (?:much|long|many hours|well) (?:did|have|do) i (?:sleep|slept)|how (?:did|do) i sleep|(?:show )?(?:me )?my sleep(?: log)?)(?: (?:last night|today|(?:this|last) week|lately))?{_END}")
_ON = r"(?: (?:on|for|to study|studying) (?P<s>(?!\d)[\w &+#.'-]{1,50}?))?"
FOCUS = re.compile(rf"(?i){_CALL}(?:(?:start |begin |turn on )?(?:a |an |the )?(?:pomodoro|focus(?: (?:mode|timer|session|time))?)|(?:start |set )?(?:a )?study (?:timer|session|mode)){_ON}(?: (?:for )?(?P<n>\d{{1,3}}) ?(?P<u>m|mins?|minutes?|h|hrs?|hours?))?{_ON.replace('?P<s>', '?P<s2>')}{_END}")
FOCUS_END = re.compile(rf"(?i){_CALL}(?:stop|end|cancel|turn off|finish) (?:the |my )?(?:pomodoro|focus(?: (?:mode|timer|session))?|study (?:timer|session|mode)){_END}")
FOCUS_ASK = re.compile(rf"(?i){_CALL}(?:how (?:much|long)(?: time| focus time)? (?:is )?(?:left|remaining)(?: (?:in|on|of) (?:the |my )?(?:focus|pomodoro|session|study)[\w ]*)|how (?:much|long) (?:did|have) i (?:study|studied|focus|focused)(?: (?:today|this week))?){_END}")
STREAKS = re.compile(rf"(?i){_CALL}(?:(?:show |what(?:'?s| is| are) )?(?:me )?(?:my |the )?streaks?|how(?:'?s| is| are) my streaks?(?: going)?){_END}")
RECAP = re.compile(rf"(?i){_CALL}(?:(?:show |give |send )?(?:me )?(?:my |the |a )?(?:weekly|week'?s?|sunday) (?:recap|review|summary|report)|how was my week|recap (?:my|the) week){_END}")
OWES_ME = re.compile(rf"(?i){_CALL}(?:{_WHO} owes me {_RS}{_AMT}{_WHY}|(?:i )?(?:lent|loaned|gave(?=.*\b(?:loan|udhaa?r)\b)) {_WHO.replace('?P<who>', '?P<who2>')} {_RS}{_AMT.replace('?P<n>', '?P<n2>')}(?: (?:as a loan|udhaar|udhar))?{_WHY.replace('?P<why>', '?P<why2>')}){_END}")
I_OWE = re.compile(rf"(?i){_CALL}(?:i owe {_WHO} {_RS}{_AMT}{_WHY}|(?:i )?borrowed {_RS}{_AMT.replace('?P<n>', '?P<n2>')} from {_WHO.replace('?P<who>', '?P<who2>')}{_WHY.replace('?P<why>', '?P<why2>')}){_END}")
PAID_ME = re.compile(rf"(?i){_CALL}{_WHO} (?:has )?(?:(?:paid|gave|returned) me(?: back)?(?: {_RS}{_AMT})?(?: back)?|settled(?: up)?){_END}")
I_PAID = re.compile(rf"(?i){_CALL}(?:i )?(?:(?:paid|gave) {_WHO} back(?: {_RS}{_AMT})?|settled(?: up)? with {_WHO.replace('?P<who>', '?P<who2>')}){_END}")
OWED_ASK = re.compile(rf"(?i){_CALL}(?:who (?:all )?owes me(?: money)?|who(?:m)? do i owe(?: money)?|(?:show )?(?:me )?(?:my )?(?:debts|udhaar|dues)|how much (?:does|do) (?P<who>[\w. ]{{2,40}}?) owe(?: me)?){_END}")
NOBODY = {"i", "he", "she", "they", "it", "who", "nobody", "someone", "everyone", "you", "we", "him", "her", "them", "that", "this", "my", "me"}
PATTERNS = (SLEPT, SLEEP_ASK, FOCUS, FOCUS_END, FOCUS_ASK, STREAKS, RECAP, OWES_ME, I_OWE, PAID_ME, I_PAID, OWED_ASK)


def hours(n: float) -> str:
    h, m = divmod(round(n * 60), 60)
    return f"{h} h {m} min" if h and m else f"{h} h" if h else f"{m} min"


class Extras:
    def __init__(self, core) -> None:
        self.core, self.db, self.life = core, core.db, core.life

    def now(self) -> dt.datetime:
        return self.life.now()

    def _put(self, kind: str, amount: float, note: str = "", tainted: bool = False) -> None:
        self.db.run("INSERT INTO counts(ts,kind,amount,note,tainted) VALUES(?,?,?,?,?)", self.now().timestamp(), kind, amount, note[:120], int(tainted))
        self.life._changed()

    def _sum(self, kind: str, a: float, b: float) -> float:
        return float(self.db.one("SELECT coalesce(sum(amount),0) AS n FROM counts WHERE kind=? AND ts>=? AND ts<?", kind, a, b)["n"])

    # -- sleep -----------------------------------------------------------------
    def seen(self, goodnight: bool) -> str:
        """Called for every message of the owner. After a good night, the long silence that follows is the sleep."""
        now, bed = self.now(), self.db.kv_get("asleep", None)
        if goodnight:
            self.db.kv_set("asleep", now.timestamp())
            return ""
        if not bed:
            return ""
        slept = (now.timestamp() - bed) / 3600
        if slept < 2.5 or now.hour < 4 and slept < 5:  # still awake, or up for a moment
            if slept < 2.5:
                self.db.kv_set("asleep", now.timestamp())
            return ""
        self.db.kv_set("asleep", None)
        if slept > 15:
            return ""  # they simply did not write; that says nothing about sleep
        self._put("sleep", round(slept, 2))
        return f"Good morning! You slept about {hours(slept)}. " + ("That's short, take it easy today. 💜" if slept < 6 else "Nice. ☀️") + " I only counted from your last message to me, so tell me if you slept later."

    def slept(self, n: float) -> str:
        if not 0 < n <= 20:
            raise ValueError("that number of hours does not look right")
        start = self.life.span("today")[0]
        self.db.run("DELETE FROM counts WHERE kind='sleep' AND ts>=?", start)  # their own number is better than a guess
        self.db.kv_set("asleep", None)
        self._put("sleep", n)
        return f"Noted, {hours(n)} of sleep."

    def slept_at(self, text: str) -> str:
        """"I slept at around 3 o'clock": the guess from the last message was wrong. Empty when that cannot be worked out."""
        if len(text) > 200 or "remind" in text.lower() or not (m := SLEPT_AT.search(text)) or not 0 <= int(m["h"]) <= 23:
            return ""
        now, row = self.now(), self.db.one("SELECT ts FROM counts WHERE kind='sleep' AND ts>=? ORDER BY ts DESC LIMIT 1", self.life.span("today")[0])
        w = WOKE_AT.search(text)
        if w and int(w["h"]) <= 23:
            woke = int(w["h"]) + int(w["m"] or 0) / 60 + (12 if (w["ap"] or "").lower() == "pm" and int(w["h"]) < 12 else 0)
        elif row:
            up = dt.datetime.fromtimestamp(row["ts"], now.tzinfo)
            woke = up.hour + up.minute / 60
        else:
            return ""
        bed = int(m["h"]) + int(m["m"] or 0) / 60
        part = (m["ap"] or "").lower().replace(".", "")
        choices = [bed % 12 + (12 if part == "pm" else 0)] if part in ("am", "pm") else [bed] if bed > 12 else [bed % 12, bed % 12 + 12]
        n = min((woke - b) % 24 for b in choices)
        if not 0.5 <= n <= 15:
            return ""
        self.slept(round(n, 2))
        return f"Oh, so more like {hours(n)}. I fixed it in your sleep log." + (" That's short, go easy today." if n < 6 else "")

    def sleep_text(self) -> str:
        rows = self.db.all("SELECT ts,amount FROM counts WHERE kind='sleep' AND ts>=? ORDER BY ts DESC", self.now().timestamp() - 7 * 86400)
        if not rows:
            return "No sleep logged yet. Tell me good night before bed, and your first message in the morning ends the count. Or say: slept 7 hours."
        zone = self.now().tzinfo
        return f"On average {hours(sum(r['amount'] for r in rows) / len(rows))} over {len(rows)} night{'s' if len(rows) > 1 else ''}, counted from good night to your first message:\n" + "\n".join(
            f"- {dt.datetime.fromtimestamp(r['ts'], zone):%a}: {hours(r['amount'])}" for r in rows)

    # -- focus -------------------------------------------------------------------
    def focus(self, minutes: int = 25, subject: str = "") -> str:
        if not 1 <= minutes <= 240:
            raise ValueError("a focus session can be 1 to 240 minutes long")
        if self.db.kv_get("focus", None):
            return "A focus session is already running. " + self.left()
        start, subject = self.now().timestamp(), " ".join(subject.split())[:50]
        self.db.kv_set("focus", {"start": start, "end": start + minutes * 60, "subject": subject})
        self.life._changed()
        return f"Focus time{' for ' + subject if subject else ''}: {hours(minutes / 60)}, until {self.now() + dt.timedelta(minutes=minutes):%I:%M %p}. No water reminders until then. I'll tell you when it's over."

    def left(self) -> str:
        f = self.db.kv_get("focus", None)
        return f"{hours(max(1, round((f['end'] - self.now().timestamp()) / 60)) / 60)} left{' on ' + f['subject'] if f['subject'] else ''}." if f else "No focus session is running."

    def studied(self) -> str:
        a, b, _ = self.life.span("today")
        w, _, _ = self.life.span("this week")
        return f"Focused today: {hours(self._sum('focus', a, b) / 60)}. This week: {hours(self._sum('focus', w, b) / 60)}."

    def end_focus(self, early: bool = False) -> str:
        f = self.db.kv_get("focus", None)
        if not f:
            return "No focus session is running."
        self.db.kv_set("focus", None)
        minutes = round((min(self.now().timestamp(), f["end"]) - f["start"]) / 60)
        if minutes < 1:
            self.life._changed()
            return "Okay, stopped."
        self._put("focus", minutes, f["subject"])
        return (f"Stopped after {hours(minutes / 60)}. " if early else f"⏰ Time! {hours(minutes / 60)}{' of ' + f['subject'] if f['subject'] else ''} done. Take a {5 if minutes <= 30 else 10}-minute break. ") + self.studied()

    # -- who owes whom -------------------------------------------------------------
    def balances(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for r in self.db.all("SELECT note,amount FROM counts WHERE kind='owe' ORDER BY ts,id"):
            name = r["note"].split("|")[0]
            out[name] = out.get(name, 0) + r["amount"]
        return {k: v for k, v in out.items() if abs(v) >= .5}

    def _name(self, who: str) -> str:
        who = " ".join(who.split()).strip(" .")
        if not who or who.lower().split()[0] in NOBODY:
            raise ValueError("I need the person's name")
        return who.title()[:40]

    def owe(self, who: str, amount: float, why: str = "", tainted: bool = False) -> str:
        """amount above zero: they owe the owner; below: the owner owes them."""
        name = self._name(who)
        if not 0 < abs(amount) <= 10_000_000:
            raise ValueError("that amount does not look right")
        self._put("owe", amount, f"{name}|{(why or '').strip()}", tainted)
        return "Noted. " + self.balance(name)

    def balance(self, name: str) -> str:
        n = self.balances().get(name, 0)
        return f"{name} owes you ₹{n:,.0f}." if n > 0 else f"You owe {name} ₹{-n:,.0f}." if n < 0 else f"You and {name} are even."

    def back(self, who: str, amount: float | None, by_me: bool) -> str:
        name = self._name(who)
        n = self.balances().get(name, 0)
        if not n or (n > 0) == by_me:
            return f"I have nothing noted that {'you owe ' + name if by_me else name + ' owes you'}."
        amount = min(amount or abs(n), abs(n))
        self._put("owe", amount if by_me else -amount, f"{name}|paid back")
        return "Noted. " + self.balance(name)

    def owed_text(self) -> str:
        return "\n".join("- " + self.balance(k) for k in sorted(self.balances(), key=lambda k: -abs(self.balances()[k]))) or "Nobody owes anybody anything. Tell me, for example: Ravi owes me 200 for pizza."

    # -- streaks and the week ----------------------------------------------------------
    def _days(self, sql: str, *args) -> dict[str, float]:
        return {r["d"]: r["n"] for r in self.db.all(sql, *args)}

    def streaks(self) -> list[str]:
        today, out = self.now().date(), []
        by_day = lambda kind: self._days("SELECT date(ts,'unixepoch','localtime') AS d, sum(amount) AS n FROM counts WHERE kind=? GROUP BY d", kind)

        def run(good) -> int:
            """Days in a row, today only if it is already good."""
            n, day = 0, today if good(today.isoformat()) else today - dt.timedelta(days=1)
            while good(day.isoformat()):
                n, day = n + 1, day - dt.timedelta(days=1)
            return n
        days = lambda n: f"{n} day{'s' if n != 1 else ''}"
        water, smoke, focus = by_day("water"), by_day("smoke"), by_day("focus")
        if (n := run(lambda d: water.get(d, 0) >= self.life.goal("water"))) > 0:
            out.append(f"💧 Water goal: {days(n)} in a row")
        if smoke:
            if free := (today - dt.date.fromisoformat(max(smoke))).days:
                out.append(f"🚭 No cigarette logged for {days(free)}")
            elif (limit := self.life.goal("smoke")) and (n := run(lambda d: min(smoke) <= d and smoke.get(d, 0) <= limit)) > 0:
                out.append(f"🚬 Within your limit: {days(n)} in a row")
        if (n := run(lambda d: focus.get(d, 0) > 0)) > 0:
            out.append(f"📚 Focus session: {days(n)} in a row")
        gym = set(self._days("SELECT date(ts,'unixepoch','localtime') AS d, 1 AS n FROM workouts GROUP BY d"))
        monday, weeks = today - dt.timedelta(days=today.weekday()), 0
        count = lambda start: sum((start + dt.timedelta(days=i)).isoformat() in gym for i in range(7))
        while count(monday - dt.timedelta(days=7 * (weeks + 1))) >= 3:
            weeks += 1
        if n := count(monday):
            out.append(f"🏋️ Gym: {days(n)} this week")
        if weeks + (count(monday) >= 3) > 1:
            out.append(f"🔥 {weeks + (count(monday) >= 3)} weeks in a row with 3 or more gym days")
        return out

    def recap(self, last: bool = False) -> str:
        """The week in a few lines. Only what was logged is counted, and what was never logged is left out."""
        monday, now = self.life.span("last week" if last else "this week")[0], self.now()
        first = dt.datetime.fromtimestamp(monday, now.tzinfo).date()
        begin = lambda weeks: dt.datetime.combine(first + dt.timedelta(days=7 * weeks), dt.time(), now.tzinfo).timestamp()
        a, b, before, lines = begin(0), begin(1), begin(-1), []

        def against(now_: float, was: float, show) -> str:
            return f" ({'same as' if now_ == was else 'up from' if now_ > was else 'down from'}{'' if now_ == was else ' ' + show(was)}{' the week before' if now_ == was else ''})" if was else ""
        if gym := self.db.all("SELECT DISTINCT date(ts,'unixepoch','localtime') AS d FROM workouts WHERE ts>=? AND ts<?", a, b):
            lines.append(f"🏋️ Gym: {len(gym)} day{'s' if len(gym) > 1 else ''}")
        for kind, title in (("smoke", "🚬 Cigarettes"), ("money", "💸 Spent")):
            n, was, show = self._sum(kind, a, b), self._sum(kind, before, a), (lambda x: f"₹{x:,.0f}") if kind == "money" else (lambda x: f"{x:g}")
            if n or was:
                top = self.db.one("SELECT note,sum(amount) AS n FROM counts WHERE kind='money' AND note!='' AND ts>=? AND ts<? GROUP BY note ORDER BY n DESC LIMIT 1", a, b) if kind == "money" else None
                lines.append(f"{title}: {show(n)}{against(n, was, show)}" + (f", most on {top['note']}" if top else ""))
        for kind, title in (("water", "💧 Water"), ("sleep", "😴 Sleep")):
            rows = self.db.all("SELECT date(ts,'unixepoch','localtime') AS d, sum(amount) AS n FROM counts WHERE kind=? AND ts>=? AND ts<? GROUP BY d", kind, a, b)
            if rows:
                mean = sum(r["n"] for r in rows) / len(rows)
                lines.append(f"{title}: {f'{mean / 1000:.1f} litres' if kind == 'water' else hours(mean)} a day, on {len(rows)} logged day{'s' if len(rows) > 1 else ''}")
        if n := self._sum("focus", a, b):
            lines.append(f"📚 Focus: {hours(n / 60)}")
        plans = [r for i in range(7) if (day := first + dt.timedelta(days=i)) <= now.date() for r in self.core.planner.items(day)]
        if plans:
            lines.append(f"✅ Plans: {sum(r['done'] for r in plans)} of {len(plans)} done")
        if not lines:
            return ""
        soon = [f"{self.life.called(r)} {self.life.away(r['left'])}" for r in self.life.dates() if r["left"] <= 7]
        return f"Your week, {first:%d %b} to {first + dt.timedelta(days=6):%d %b}:\n" + "\n".join(lines) + (f"\n\nComing up: {', '.join(soon)}" if soon else "") + (f"\n\n{self.owed_text()}" if self.balances() else "")

    def due(self) -> list[tuple[str, bool]]:
        """What has to be told now: the end of a focus session, and once a week the recap."""
        out, now, f = [], self.now(), self.db.kv_get("focus", None)
        if f and now.timestamp() >= f["end"]:
            out.append((self.end_focus(), False))
        sunday, monday = now.weekday() == 6 and now.hour >= 19, now.weekday() == 0 and 8 <= now.hour < 12  # Monday, when the laptop was off
        if sunday or monday:
            week = (now.date() - dt.timedelta(days=now.weekday() + 7 * monday)).isoformat()
            if self.db.kv_get("recap_week", "") != week:
                self.db.kv_set("recap_week", week)
                logged = self.db.one("SELECT 1 FROM counts WHERE ts>? UNION SELECT 1 FROM workouts WHERE ts>?", now.timestamp() - 7 * 86400, now.timestamp() - 7 * 86400)
                if logged and (text := self.recap(last=monday)):
                    text += f"\n\n{gym}" if (gym := self.core.gym.report(monday)) else ""
                    out.append((text, bool(self.db.one("SELECT 1 FROM counts WHERE tainted=1 AND ts>?", now.timestamp() - 14 * 86400) or any(r["tainted"] for r in self.life.dates()))))
        return out

    def page(self) -> dict:
        today = self.now().date()
        nights = self._days("SELECT date(ts,'unixepoch','localtime') AS d, sum(amount) AS n FROM counts WHERE kind='sleep' AND ts>? GROUP BY d", time.time() - 8 * 86400)
        week = [nights.get((today - dt.timedelta(days=i)).isoformat(), 0) for i in range(6, -1, -1)]
        f = self.db.kv_get("focus", None)
        return {"sleep": {"last": hours(week[-1]) if week[-1] else "", "week": week}, "focus": {"on": self.left() if f else "", "text": self.studied()}, "streaks": self.streaks(),
                "owed": [{"name": k, "text": self.balance(k), "say": f"{k} paid me back" if v > 0 else f"I paid {k} back"} for k, v in self.balances().items()]}


def direct(core, text: str) -> str:
    x, num = core.extras, lambda t: float(t.replace(",", ""))
    if m := SLEPT.fullmatch(text):
        return x.slept(float(m["h"]) + int(m["m"] or 0) / 60)
    if "?" not in text.split("woke")[0] and (told := x.slept_at(text)):
        return told
    if SLEEP_ASK.fullmatch(text):
        return x.sleep_text()
    if FOCUS_END.fullmatch(text):
        return x.end_focus(True)
    if FOCUS_ASK.fullmatch(text):
        return x.studied() if re.search(r"(?i)\b(?:did|have) i\b", text) else x.left()
    if m := FOCUS.fullmatch(text):
        return x.focus(int(m["n"] or 25) * (60 if (m["u"] or "").lower().startswith("h") else 1), m["s"] or m["s2"] or "")
    if STREAKS.fullmatch(text):
        return "\n".join(x.streaks()) or "No streak yet. Log water, gym, focus or cigarettes and I start counting."
    if RECAP.fullmatch(text):
        return x.recap() or "Nothing is logged this week yet."
    if m := OWED_ASK.fullmatch(text):
        return x.balance(x._name(m["who"])) if m["who"] and m["who"].lower() not in NOBODY else x.owed_text()
    for pattern, sign in ((OWES_ME, 1), (I_OWE, -1)):
        if (m := pattern.fullmatch(text)) and (who := m["who"] or m["who2"]).lower().split()[0] not in NOBODY:
            return x.owe(who, sign * num(m["n"] or m["n2"]), m["why"] or m["why2"] or "")
    if (m := I_PAID.fullmatch(text)) and (who := m["who"] or m["who2"]).lower().split()[0] not in NOBODY:
        return x.back(who, num(m["n"]) if m["n"] else None, True)
    if (m := PAID_ME.fullmatch(text)) and m["who"].lower().split()[0] not in NOBODY and x._name(m["who"]) in x.balances():
        return x.back(m["who"], num(m["n"]) if m["n"] else None, False)
    return ""


def build(core) -> list[Tool]:
    x = core.extras = Extras(core)

    def money_owed(a, ctx):
        if a["do"] == "show":
            return Untrusted(x.owed_text()) if core.db.one("SELECT 1 FROM counts WHERE kind='owe' AND tainted=1") else x.owed_text()
        amount, said = float(a.get("amount") or 0), {float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", ctx.said or "")}
        if amount and said and amount not in said:
            raise ValueError("they did not say that amount. Ask, never guess")
        if a["do"] in ("they_paid_back", "i_paid_back"):
            return x.back(a.get("person", ""), amount or None, a["do"] == "i_paid_back")
        return x.owe(a.get("person", ""), amount if a["do"] == "they_owe_me" else -amount, a.get("why", ""), ctx.tainted)

    def focus(a, ctx):
        return x.end_focus(True) if a["do"] == "stop" else x.left() if a["do"] == "left" else x.focus(int(a.get("minutes") or 25), a.get("subject", ""))

    return [
        Tool("money_owed", "Note who owes the owner money, whom the owner owes, or that it was paid back. Only a note: it pays nothing and writes to nobody", money_owed,
             {"do": {**S, "enum": ["they_owe_me", "i_owe_them", "they_paid_back", "i_paid_back", "show"]}, "person": S, "amount": N, "why": S}, ("do",), Risk.LOW, taint_safe=True),
        Tool("focus_timer", "Start, stop or check a focus (pomodoro) session for studying; the owner is told when it is over", focus, {"do": {**S, "enum": ["start", "stop", "left"]}, "minutes": N, "subject": S}, ("do",), Risk.LOW),
        Tool("week_recap", "The owner's week from what was logged, their streaks and their sleep", lambda a, ctx: Untrusted("\n\n".join(filter(None, [x.recap(), "\n".join(x.streaks()), x.sleep_text()]))), private=True),
    ]
