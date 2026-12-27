"""Owner PIN and Telegram device pairing."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time

from .audit import Audit
from .db import Database


class Auth:
    def __init__(self, db: Database, audit: Audit) -> None:
        self.db, self.audit = db, audit

    @staticmethod
    def _derive(pin: str, salt: str) -> str:
        return hashlib.scrypt(pin.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()

    @property
    def has_pin(self) -> bool:
        return self.db.kv_get("pin") is not None

    def set_pin(self, new: str, current: str = "") -> None:
        if self.has_pin and not self.check_pin(current, "desktop"):
            raise PermissionError("the current PIN is wrong")
        if not (new.isdigit() and 6 <= len(new) <= 12) or len(set(new)) < 3:
            raise ValueError("use 6 to 12 digits that are not all alike")
        salt = secrets.token_hex(16)
        self.db.kv_set("pin", {"salt": salt, "hash": self._derive(new, salt)})
        self.audit.log("owner", "pin.set")

    def check_pin(self, pin: str, channel: str) -> bool:
        """Constant-time check; five wrong tries lock PIN entry for 15 minutes."""
        stored, tries = self.db.kv_get("pin"), self.db.kv_get("pin_tries", {"count": 0, "until": 0})
        if not stored or time.time() < tries["until"]:
            return False
        if hmac.compare_digest(self._derive(pin, stored["salt"]), stored["hash"]):
            self.db.kv_set("pin_tries", {"count": 0, "until": 0})
            return True
        count = tries["count"] + 1
        self.db.kv_set("pin_tries", {"count": count % 5, "until": time.time() + 900 if count >= 5 else 0})
        self.audit.log("unknown", "pin.wrong", channel=channel)
        return False

    def locked_out(self) -> bool:
        return time.time() < self.db.kv_get("pin_tries", {"until": 0})["until"]

    def new_pairing_code(self) -> str:
        code = f"{secrets.randbelow(10**8):08d}"
        self.db.kv_set("pairing", {"hash": hashlib.sha256(code.encode()).hexdigest(), "until": time.time() + 600, "tries": 0})
        return code

    def pair(self, code: str, device: str, name: str) -> bool:
        pairing = self.db.kv_get("pairing")
        if not pairing or time.time() > pairing["until"] or pairing["tries"] >= 5:
            return False
        if not hmac.compare_digest(hashlib.sha256(code.encode()).hexdigest(), pairing["hash"]):
            self.db.kv_set("pairing", pairing | {"tries": pairing["tries"] + 1})
            return False
        self.db.kv_set("pairing", None)
        self.db.run("INSERT INTO devices VALUES(?,?,?,?,NULL) ON CONFLICT(id) DO UPDATE SET name=excluded.name, added=excluded.added, revoked=NULL",
                    device, "telegram", name[:60], time.time())
        self.audit.log("owner", "device.paired", device=device)
        return True

    def trusted(self, device: str) -> bool:
        return self.db.one("SELECT 1 FROM devices WHERE id=? AND revoked IS NULL", device) is not None

    def devices(self) -> list[dict]:
        return self.db.all("SELECT * FROM devices WHERE revoked IS NULL")

    def revoke(self, device: str | None, by: str) -> None:
        if device:
            self.db.run("UPDATE devices SET revoked=? WHERE id=?", time.time(), device)
        else:
            self.db.run("UPDATE devices SET revoked=? WHERE revoked IS NULL", time.time())
        self.audit.log(by, "device.revoked", device=device or "all")
