"""The bunny of the event calendar: her name, and outfits that open with streaks."""
from __future__ import annotations

import datetime as dt
import re

OUTFITS = (("scarf", "Purple scarf", 0), ("flowers", "Flower crown", 3), ("headphones", "Headphones", 7), ("glasses", "Star glasses", 14), ("cape", "Hero cape", 21), ("crown", "Golden crown", 30))
NAME = re.compile(r"(?i)\W*(?:(?:hey |ok )?shadow\W+)?(?:(?:name|call) (?:the |my |your |our )?(?:bunny|rabbit)|(?:the |my )?(?:bunny|rabbit)(?:'?s)? name is)\s+(?P<n>[\w][\w '-]{0,18})\W*")
WEAR = re.compile(rf"(?i)\W*(?:(?:hey |ok )?shadow\W+)?(?:(?:put|dress|give) (?:the |my )?(?:bunny|rabbit)(?: (?:in|on|with))?|(?:bunny|rabbit)(?: should)? wears?) (?:the |a |her )?(?P<o>{'|'.join(sorted((x for i, n, _ in OUTFITS for x in (i, n.lower())), key=len, reverse=True))})\W*")


class Bunny:
    def __init__(self, core) -> None:
        self.core, self.db = core, core.db

    def best(self) -> int:
        """The longest streak ever of any habit or supplement, so what is open stays open."""
        days: dict[str, list] = {}
        for r in self.db.all("SELECT item,day FROM board_marks ORDER BY day"):
            days.setdefault(r["item"], []).append(dt.date.fromisoformat(r["day"]))
        top = 0
        for row in days.values():
            n, before = 0, None
            for d in row:
                n = n + 1 if before and (d - before).days == 1 else 1
                top, before = max(top, n), d
        return top

    def page(self) -> dict:
        have, best = self.db.kv_get("bunny", {}) or {}, self.best()
        return {"name": have.get("name", ""), "wear": have.get("wear", "scarf"), "best": best, "outfits": [{"id": i, "name": n, "days": d, "open": best >= d} for i, n, d in OUTFITS]}

    def call(self, name: str) -> str:
        name = re.sub(r"[^\w '-]", "", name).strip()[:18]
        if not name:
            raise ValueError("give her a name")
        self.db.kv_set("bunny", {**(self.db.kv_get("bunny", {}) or {}), "name": name})
        self.core.board._changed()
        self.core.emit("bunny", "joy")
        return f"She's {name} now, and she likes it 🐰"

    def wear(self, what: str) -> str:
        hit = next((o for o in OUTFITS if what.lower() in (o[0], o[1].lower())), None)
        if not hit:
            raise ValueError("she has no such outfit")
        if (best := self.best()) < hit[2]:
            return f"{hit[1]} opens with a {hit[2]}-day streak. Your best so far is {best} day{'' if best == 1 else 's'}."
        self.db.kv_set("bunny", {**(self.db.kv_get("bunny", {}) or {}), "wear": hit[0]})
        self.core.board._changed()
        self.core.emit("bunny", "joy")
        return f"{hit[1]} on 💜"


def direct(core, text: str) -> str:
    if len(text) > 80:
        return ""
    if m := NAME.fullmatch(text):
        return core.bunny.call(m["n"])
    if m := WEAR.fullmatch(text):
        return core.bunny.wear(m["o"])
    name = (core.db.kv_get("bunny", {}) or {}).get("name", "")
    if name and re.fullmatch(rf"(?i)\W*(?:hey |hi |hello |come here |here |good girl )?{re.escape(name)}\W*", text):
        core.emit("bunny", "joy")
        return f"{name} heard you 🐰"
    return ""


def build(core) -> list:
    core.bunny = Bunny(core)
    return []
