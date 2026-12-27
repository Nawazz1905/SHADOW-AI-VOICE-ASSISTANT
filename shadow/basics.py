"""Everyday things that need no AI: sums, units, lists, dice, clocks around the world and the keys everybody uses."""
from __future__ import annotations

import ast
import asyncio
import datetime as dt
import math
import operator
import random
import re
import time
from zoneinfo import ZoneInfo

from .hands import BROWSERS, closed

_LEAD = r"\W*(?:(?:hey |ok(?:ay)? )?shadow\W+)?(?:(?:please|pls|can you|could you|now|just)\W+)*"
_END = r"(?:\s+(?:please|pls|now|rn|for me|yaar|bro))*\W*"
COIN = re.compile(rf"(?i){_LEAD}(?:flip|toss)(?: me)?(?: a| the)? coin{_END}")
DICE = re.compile(rf"(?i){_LEAD}(?:roll|throw)(?: me)?(?: (?P<n>\d|a|the|two|three))? (?:dice|die){_END}")
RAND = re.compile(rf"(?i){_LEAD}(?:give me |pick |choose |tell me )?(?:a )?random number(?: (?:between|from) (?P<a>\d{{1,9}}) (?:and|to) (?P<b>\d{{1,9}}))?{_END}")
PICK = re.compile(rf"(?i){_LEAD}(?:pick|choose|decide)(?: one)?(?: for me)?(?: between| from)?:? (?P<a>.+? or .+?){_END}")
WORLD = re.compile(rf"(?i){_LEAD}(?:what(?:'s| is)? (?:the )?)?(?:current )?time (?:is it )?(?:right now )?in (?P<c>[a-z .]{{3,25}}?)(?: right now)?{_END}")
DATE = re.compile(rf"(?i){_LEAD}(?:what(?:'s| is)? (?:the |today'?s )?(?:date|day)(?: today| is it(?: today)?)?|what day is (?:it|today)|today'?s date|aaj (?:kya|kaunsa) (?:date|din|tareekh)(?: hai)?){_END}")
DAYS = re.compile(rf"(?i){_LEAD}(?:how many )?days (?:left )?(?:until|till|to) (?P<d>\d{{1,2}}(?:st|nd|rd|th)? [a-z]+|[a-z]+ \d{{1,2}}(?:st|nd|rd|th)?|christmas|new year(?:'?s?)?|diwali)(?: (?P<y>\d{{4}}))?{_END}")
_NUM = r"-?\d[\d,]*(?:\.\d+)?"
PERCENT = re.compile(rf"(?i){_LEAD}(?:what(?:'s| is) |calculate )?(?P<a>{_NUM}) ?(?:%|percent) of (?:₹|rs\.? ?)?(?P<b>{_NUM}){_END}")
SUM = re.compile(rf"(?i){_LEAD}(?:what(?:'s| is) |calculate |solve |how much is )?(?P<x>[\d(.\-][\d\s().,+\-*/x×÷^]*(?:(?:plus|minus|times|divided by|multiplied by|into)[\d\s().,+\-*/x×÷^]+)*)(?: ?=)?(?: equals)?{_END}")
CONVERT = re.compile(rf"(?i){_LEAD}(?:convert |what(?:'s| is) |how (?:much|many) is )?(?P<n>{_NUM}) ?(?P<a>[a-z°]+(?: per hour)?) (?:in|to|into|=) (?P<b>[a-z°]+(?: per hour)?){_END}")
_LIST = r"(?:(?:my |the )?(?P<l>shopping|grocery|wish|packing|movie|movies|watch)(?: ?list)?)"
LADD = re.compile(rf"(?i){_LEAD}(?:add|put) (?P<w>.+?) (?:to|on|in) {_LIST}{_END}")
LSHOW = re.compile(rf"(?i){_LEAD}(?:show(?: me)?|read(?: me)?|what(?:'s| is) (?:on|in)|open|check) {_LIST}{_END}")
LDROP = re.compile(rf"(?i){_LEAD}(?:remove|delete|take|cross|tick) (?:off )?(?P<w>.+?) (?:from|off|on) {_LIST}{_END}")
LCLEAR = re.compile(rf"(?i){_LEAD}(?:clear|empty) {_LIST}{_END}")
CTRL, SHIFT, ALT, WIN = 0x11, 0x10, 0x12, 0x5B
# words -> (keys, only in a browser, answer)
KEYS = [(re.compile(rf"(?i){_LEAD}(?:{p}){_END}"), k, b, a) for p, k, b, a in (
    (r"(?:show|go to) (?:me )?(?:the |my )?desktop|minimi[sz]e (?:everything|all(?: windows)?)", (WIN, 0x44), False, "Here's your desktop."),
    (r"(?:switch|change|next) (?:the )?window|alt ?tab", (ALT, 0x09), False, "Switched."),
    (r"(?:open )?(?:a )?new tab", (CTRL, 0x54), True, "New tab."), (r"(?:reopen|bring back|open)(?: the)? (?:last |closed |last closed )tab", (CTRL, SHIFT, 0x54), True, "It's back."),
    (r"next tab|switch tabs?", (CTRL, 0x09), True, "Next tab."), (r"(?:previous|last) tab", (CTRL, SHIFT, 0x09), True, "Previous tab."),
    (r"(?:refresh|reload)(?: (?:the |this )?(?:page|tab|it))?", (CTRL, 0x52), True, "Refreshed."), (r"go back(?: a page)?|previous page", (ALT, 0x25), True, "Back."), (r"go forward", (ALT, 0x27), True, "Forward."),
    (r"(?:go |make it |open )?full ?screen(?: mode)?|exit full ?screen", (0x7A,), True, "Done, full screen switched."),
    (r"zoom in", (CTRL, 0xBB), True, "Bigger."), (r"zoom out", (CTRL, 0xBD), True, "Smaller."), (r"(?:reset|normal) zoom", (CTRL, 0x30), True, "Normal size."),
    (r"(?:scroll|page) down", (0x22,), False, "Scrolled down."), (r"(?:scroll|page) up", (0x21,), False, "Scrolled up."), (r"(?:scroll|go) to (?:the )?top", (CTRL, 0x24), False, "At the top."), (r"(?:scroll|go) to (?:the )?(?:bottom|end)", (CTRL, 0x23), False, "At the end."),
    (r"open task manager", (CTRL, SHIFT, 0x1B), False, "Task Manager is open."), (r"open (?:the )?(?:clipboard history|emoji)", (WIN, 0x56), False, "Here."))]
CITIES = {"new york": "America/New_York", "usa": "America/New_York", "us": "America/New_York", "america": "America/New_York", "california": "America/Los_Angeles", "los angeles": "America/Los_Angeles", "san francisco": "America/Los_Angeles", "chicago": "America/Chicago",
          "texas": "America/Chicago", "toronto": "America/Toronto", "canada": "America/Toronto", "london": "Europe/London", "uk": "Europe/London", "england": "Europe/London", "paris": "Europe/Paris", "germany": "Europe/Berlin", "berlin": "Europe/Berlin", "italy": "Europe/Rome",
          "dubai": "Asia/Dubai", "uae": "Asia/Dubai", "saudi": "Asia/Riyadh", "saudi arabia": "Asia/Riyadh", "qatar": "Asia/Qatar", "singapore": "Asia/Singapore", "tokyo": "Asia/Tokyo", "japan": "Asia/Tokyo", "korea": "Asia/Seoul", "seoul": "Asia/Seoul", "china": "Asia/Shanghai",
          "hong kong": "Asia/Hong_Kong", "sydney": "Australia/Sydney", "melbourne": "Australia/Melbourne", "australia": "Australia/Sydney", "russia": "Europe/Moscow", "moscow": "Europe/Moscow", "india": "Asia/Kolkata", "pakistan": "Asia/Karachi", "nepal": "Asia/Kathmandu"}
_U = {"km": ("d", 1000), "kilometers": ("d", 1000), "kilometres": ("d", 1000), "m": ("d", 1), "meters": ("d", 1), "metres": ("d", 1), "cm": ("d", .01), "mm": ("d", .001), "miles": ("d", 1609.344), "mile": ("d", 1609.344), "feet": ("d", .3048), "foot": ("d", .3048), "ft": ("d", .3048),
      "inches": ("d", .0254), "inch": ("d", .0254), "kg": ("w", 1), "kgs": ("w", 1), "kilos": ("w", 1), "g": ("w", .001), "grams": ("w", .001), "lb": ("w", .45359237), "lbs": ("w", .45359237), "pounds": ("w", .45359237), "ounces": ("w", .028349523), "oz": ("w", .028349523),
      "l": ("v", 1), "litres": ("v", 1), "liters": ("v", 1), "ml": ("v", .001), "gallons": ("v", 3.785411784), "kmh": ("s", 1), "kmph": ("s", 1), "mph": ("s", 1.609344), "hours": ("t", 3600), "minutes": ("t", 60), "seconds": ("t", 1), "days": ("t", 86400), "weeks": ("t", 604800),
      "kb": ("b", 1), "mb": ("b", 1024), "gb": ("b", 1024 ** 2), "tb": ("b", 1024 ** 3), "acres": ("a", 4046.8564224), "hectares": ("a", 10000)}
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos}


def show(n: float) -> str:
    return f"{n:,.0f}" if abs(n - round(n)) < 1e-9 else f"{n:,.4f}".rstrip("0").rstrip(".") if abs(n) >= 0.001 else f"{n:.3g}"


def work_out(text: str) -> float:
    """Only numbers and signs; nothing here can run code."""
    def go(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            a, b = go(node.left), go(node.right)
            if isinstance(node.op, ast.Pow) and (abs(b) > 100 or abs(a) > 1e6):
                raise ValueError("too large")
            return _OPS[type(node.op)](a, b)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](go(node.operand))
        raise ValueError("not a sum")
    text = re.sub(r"(?i)multiplied by|times|into|(?<=[\d)\s])x(?=[\d(\s])|×", "*", text)
    text = re.sub(r"(?i)divided by|÷", "/", text).replace(",", "").replace("^", "**")
    text = re.sub(r"(?i)plus", "+", re.sub(r"(?i)minus", "-", text))
    value = float(go(ast.parse(text.strip(), mode="eval").body))
    if not math.isfinite(value):
        raise ValueError("too large")
    return value


class Basics:
    def __init__(self, core) -> None:
        self.core, self.db = core, core.db

    def now(self) -> dt.datetime:
        return dt.datetime.now(ZoneInfo(self.core.settings.get("timezone")))

    # -- lists ---------------------------------------------------------------------
    @staticmethod
    def _name(word: str) -> str:
        word = word.lower().replace("-", "")
        return {"grocery": "shopping", "movie": "movies", "watch": "movies"}.get(word, word)

    def lists(self, name: str) -> list[str]:
        return (self.db.kv_get("lists", {}) or {}).get(name, [])

    def _save(self, name: str, rows: list[str]) -> None:
        self.db.kv_set("lists", {**(self.db.kv_get("lists", {}) or {}), name: rows[-100:]})
        self.core.life._changed()

    def list_text(self, name: str) -> str:
        return f"{name.capitalize()} list:\n" + "\n".join(f"- {r}" for r in rows) if (rows := self.lists(name)) else f"Your {name} list is empty."

    def add(self, name: str, what: str) -> str:
        new = [w.strip(" .") for w in re.split(r",|\band\b|\baur\b", what) if w.strip(" .")]
        have = self.lists(name)
        self._save(name, have + [w for w in new if w.lower() not in {h.lower() for h in have}])
        return f"Added {', '.join(new)}. {len(self.lists(name))} on your {name} list."

    def drop(self, name: str, what: str) -> str:
        have = self.lists(name)
        keep = [h for h in have if what.lower().strip() not in h.lower()]
        self._save(name, keep)
        return f"Off the list: {', '.join(h for h in have if h not in keep)}." if len(keep) < len(have) else f"{what} isn't on your {name} list."

    # -- keys ------------------------------------------------------------------------
    async def key(self, codes: tuple, browser: bool, reply: str) -> str:
        hands = self.core.hands
        handle, program, title = await asyncio.to_thread(hands.front)
        if not handle:
            return "The laptop is locked, so I can't do that."
        if codes[0] != WIN and closed(program, title):
            return "The window in front is one I must not control, so I pressed nothing."
        if browser and (program not in BROWSERS or title == "SHADOW"):  # her own window is a browser window too
            return "Your browser isn't in front, so I pressed nothing."
        await asyncio.to_thread(hands.press, *codes)
        return reply

    async def answer(self, text: str) -> str | None:
        if len(text) > 200:
            return None
        if COIN.fullmatch(text):
            return random.choice(("Heads.", "Tails."))
        if m := DICE.fullmatch(text):
            n = {"two": 2, "three": 3}.get((m["n"] or "").lower()) or (int(m["n"]) if (m["n"] or "").isdigit() else 1)
            rolls = [random.randint(1, 6) for _ in range(max(1, min(9, n)))]
            return f"🎲 {', '.join(map(str, rolls))}" + (f", {sum(rolls)} in all." if len(rolls) > 1 else ".")
        if m := RAND.fullmatch(text):
            a, b = sorted((int(m["a"] or 1), int(m["b"] or 100)))
            return f"{random.randint(a, b)}."
        if m := PICK.fullmatch(text):
            return f"{random.choice([p.strip(' ,?') for p in re.split(r'(?i),| or ', m['a']) if p.strip(' ,?')])}. Go with that."
        if DATE.fullmatch(text):
            return f"{self.now():%A, %d %B %Y}."
        if (m := WORLD.fullmatch(text)) and (zone := CITIES.get(m["c"].lower().strip(" ."))):
            there = dt.datetime.now(ZoneInfo(zone))
            return f"{there:%I:%M %p}".lstrip("0") + f", {there:%A}, in {m['c'].strip().title() if len(m['c'].strip()) > 3 else m['c'].strip().upper()}."
        if (m := DAYS.fullmatch(text)) and (days := self._until(m["d"], m["y"])):
            return days
        for pattern, keys, browser, reply in KEYS:
            if pattern.fullmatch(text):
                return await self.key(keys, browser, reply)
        if m := LADD.fullmatch(text):
            return self.add(self._name(m["l"]), m["w"])
        if m := LSHOW.fullmatch(text):
            return self.list_text(self._name(m["l"]))
        if m := LDROP.fullmatch(text):
            return self.drop(self._name(m["l"]), m["w"])
        if m := LCLEAR.fullmatch(text):
            was = self.lists(name := self._name(m["l"]))
            self._save(name, [])
            return f"Your {name} list is empty now." + (f" It had: {', '.join(was)}." if was else "")
        if m := PERCENT.fullmatch(text):
            a, b = (float(m[k].replace(",", "")) for k in "ab")
            return f"{show(a * b / 100)}."
        if m := CONVERT.fullmatch(text):
            return self._convert(float(m["n"].replace(",", "")), m["a"].lower(), m["b"].lower())
        if (m := SUM.fullmatch(text)) and self._is_sum(text, m["x"].strip()):
            try:
                return f"{show(work_out(m['x']))}."
            except ZeroDivisionError:
                return "You can't divide by zero."
            except (ValueError, SyntaxError, OverflowError):
                return None
        return None

    @staticmethod
    def _is_sum(text: str, x: str) -> bool:
        """"24/7", "12/3", a phone number or "3x8" at the gym are no sums, unless a sum is asked for."""
        if not re.search(r"(?i)[\d)]\s*(?:[+*/x×÷^-]|plus|minus|times|divided by|multiplied by|into)\s*[\d(.\-]", x):
            return False
        return bool(re.search(r"(?i)what|calculate|solve|how much|=|equals", text) or re.search(r"[+*×÷^()]|\s[-/x]\s|[a-z]{4}", x))

    def _until(self, word: str, year: str | None) -> str | None:
        today, word = self.now().date(), word.lower().strip()
        word = {"christmas": "25 december"}.get(word, "1 january" if word.startswith("new year") else word)
        nums, name = re.findall(r"\d+", word), re.sub(r"\d+(?:st|nd|rd|th)?", "", word).strip()
        months = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
        if not nums or name[:3] not in months:
            return None
        try:
            day = dt.date(int(year or today.year), months.index(name[:3]) + 1, int(nums[0]))
            day = day.replace(year=day.year + 1) if not year and day < today else day
        except ValueError:
            return None
        n = (day - today).days
        return f"{n} day{'s' if n != 1 else ''}, it's a {day:%A}." if n > 0 else "That's today!" if n == 0 else f"That was {-n} days ago."

    @staticmethod
    def _convert(n: float, a: str, b: str) -> str | None:
        short = lambda u: {"kilometers per hour": "kmh", "miles per hour": "mph", "kilometer": "km", "kilogram": "kg", "kilograms": "kg", "gram": "g", "pound": "lb", "litre": "l", "liter": "l", "meter": "m", "metre": "m", "hour": "hours", "minute": "minutes", "day": "days", "week": "weeks"}.get(u, u)
        heat = {"c": "c", "celsius": "c", "°c": "c", "f": "f", "fahrenheit": "f", "°f": "f"}
        if a in heat and b in heat and heat[a] != heat[b]:
            return f"{show(round(n * 9 / 5 + 32, 1))}°F." if heat[a] == "c" else f"{show(round((n - 32) * 5 / 9, 1))}°C."
        one, two = _U.get(short(a)), _U.get(short(b))
        return f"{show(round(n * one[1] / two[1], 4))} {b}." if one and two and one[0] == two[0] and a != b else None


def build(core) -> list:
    core.basics = Basics(core)
    return []
