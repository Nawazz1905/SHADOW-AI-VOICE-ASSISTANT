"""Opens when the database cannot be used, because the normal restore screen needs the database."""
from __future__ import annotations

import os
from pathlib import Path

from .backup import Backups, apply_pending_restore
from .config import data_dir
from .db import Database


def database_problem() -> str | None:
    """None when SHADOW can start."""
    try:
        db = Database()
    except Exception as exc:
        return str(exc)
    try:
        result = db.check()
        return None if result == "ok" else result
    except Exception as exc:
        return str(exc)
    finally:
        db.close()


def choices() -> list[Path]:
    """Backups that pass their own check, newest first."""
    backups = Backups(None, data_dir() / "settings.json")
    return [p for p in backups.list() if backups.validate(p) is None]


def restore(folder: Path) -> str | None:
    """Restore now and return the remaining problem, if any. The damaged files are kept."""
    Backups(None, data_dir() / "settings.json").stage_restore(folder)
    apply_pending_restore()
    return database_problem()


class Window:
    def __init__(self, problem: str) -> None:
        import tkinter as tk
        self.tk, self.fixed = tk, False
        root = self.root = tk.Tk()
        root.title("SHADOW recovery")
        root.configure(bg="#0b0713", padx=20, pady=16)
        root.attributes("-topmost", True)
        text = lambda value, size=10, colour="#d9c8ff": tk.Label(root, text=value, bg="#0b0713", fg=colour, font=("Segoe UI", size), wraplength=460, justify="left", anchor="w")
        text("SHADOW cannot open its database", 14, "white").pack(fill="x")
        text(f"Reason: {problem[:200]}").pack(fill="x", pady=(4, 10))
        self.found = choices()
        self.message = text("Choose a backup to restore. The damaged files are kept in a separate folder; nothing is deleted." if self.found else
                            f"No usable backup was found in {data_dir() / 'backups'}. Nothing has been changed.")
        self.message.pack(fill="x")
        self.list = tk.Listbox(root, height=min(8, max(1, len(self.found))), bg="#160d26", fg="white", selectbackground="#5b21b6", relief="flat", font=("Segoe UI", 11), exportselection=False)
        for path in self.found:
            self.list.insert("end", f"{path.name[6:8]}-{path.name[4:6]}-{path.name[:4]}  {path.name[9:11]}:{path.name[11:13]}")
        row = tk.Frame(root, bg="#0b0713")
        if self.found:
            self.list.selection_set(0)
            self.list.pack(fill="x", pady=10)
            tk.Button(row, text="Restore this backup", command=self.go, bg="#5b21b6", fg="white", relief="flat", padx=12, pady=5).pack(side="left")
        tk.Button(row, text="Close", command=root.destroy, bg="#160d26", fg="white", relief="flat", padx=12, pady=5).pack(side="left", padx=8)
        row.pack(fill="x", pady=(6, 0))

    def go(self) -> None:
        try:
            problem = restore(self.found[self.list.curselection()[0]])
        except Exception as exc:
            problem = str(exc)
        if problem:
            self.message.config(text=f"That did not work: {problem[:300]}. Try another backup.")
        else:
            self.fixed = True
            self.root.destroy()


def recover(problem: str) -> bool:
    """Let the owner choose a backup. True when SHADOW can now start."""
    if os.environ.get("SHADOW_NO_WINDOW"):  # automated tests
        return False
    window = Window(problem)
    window.root.mainloop()
    return window.fixed
