"""Small windows over everything else, as a program of its own: the box for circle and ask, and the line with subtitles.

It talks to SHADOW only through its own input and output, one JSON object a line. It keeps nothing and sends nothing anywhere."""
from __future__ import annotations

import base64
import ctypes
import io
import json
import sys
import threading
import tkinter as tk

DARK, FIELD, INK, SOFT, PURPLE = "#150a26", "#24123f", "#f3efff", "#bfaee0", "#a855f7"


def say(**data) -> None:
    sys.stdout.write(json.dumps(data) + "\n")
    sys.stdout.flush()


def listen(root: tk.Tk, heard) -> None:
    """Lines from SHADOW arrive on another thread; Tk is only touched on its own. End of input means the end."""
    def go() -> None:
        for line in sys.stdin:
            try:
                data = json.loads(line)
            except ValueError:
                continue
            root.after(0, heard, data)
        root.after(0, root.destroy)
    threading.Thread(target=go, daemon=True).start()


def box(x0: int, y0: int, x1: int, y1: int, wide: int, high: int) -> tuple[int, int, int, int] | None:
    """The chosen part, whichever way it was drawn. None for a click without a box."""
    a, b, c, d = max(0, min(x0, x1)), max(0, min(y0, y1)), min(wide, max(x0, x1)), min(high, max(y0, y1))
    return (a, b, c, d) if c - a >= 12 and d - b >= 12 else None


def place(part: tuple[int, int, int, int], card: tuple[int, int], wide: int, high: int) -> tuple[int, int]:
    """Beside the chosen part where there is room, so that it does not cover it."""
    a, b, c, d = part
    w, h = card
    for x, y in ((c + 14, b), (a - w - 14, b), (a, d + 14), (a, b - h - 14)):
        if 0 <= x <= wide - w and 0 <= y <= high - h:
            return x, y
    return max(0, min(c + 14, wide - w)), max(0, min(b, high - h))


class Circle:
    """The screen stands still and gets darker; what is inside the drawn box goes to SHADOW, nothing else."""

    def __init__(self) -> None:
        from PIL import ImageEnhance, ImageGrab, ImageTk
        user = ctypes.windll.user32
        left, top = user.GetSystemMetrics(76), user.GetSystemMetrics(77)
        self.image = ImageGrab.grab(all_screens=True).convert("RGB")
        self.wide, self.high = self.image.size
        root = self.root = tk.Tk()
        root.withdraw()
        root.title("Shadow, circle and ask")
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.geometry(f"{self.wide}x{self.high}{left:+d}{top:+d}")
        self.tk_image = ImageTk
        self.dark = ImageTk.PhotoImage(ImageEnhance.Brightness(self.image).enhance(.45))
        self.canvas = tk.Canvas(root, width=self.wide, height=self.high, highlightthickness=0, cursor="crosshair", bg="black")
        self.canvas.pack()
        self.canvas.create_image(0, 0, image=self.dark, anchor="nw")
        middle = (user.GetSystemMetrics(0) // 2 - left, 46 - top)
        self.hint = self.canvas.create_text(*middle, text="Draw a box around it. Esc to leave.", fill=INK, font=("Segoe UI Semibold", 15))
        self.start = self.part = self.card = self.bright = None
        self.canvas.bind("<ButtonPress-1>", self.press)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        root.bind("<Escape>", lambda _: root.destroy())
        root.bind("<Button-3>", lambda _: root.destroy())
        listen(root, self.heard)
        root.deiconify()
        root.update()
        root.focus_force()

    def press(self, event) -> None:
        if self.card:
            self.card.destroy()
            self.card = None
        self.start = (event.x, event.y)

    def drag(self, event) -> None:
        if not self.start:
            return
        self.canvas.delete("part")
        if part := box(*self.start, event.x, event.y, self.wide, self.high):
            self.bright = self.tk_image.PhotoImage(self.image.crop(part))
            self.canvas.create_image(part[0], part[1], image=self.bright, anchor="nw", tags="part")
            self.canvas.create_rectangle(*part, outline=PURPLE, width=3, tags="part")

    def release(self, event) -> None:
        if not self.start:
            return
        self.part, self.start = box(*self.start, event.x, event.y, self.wide, self.high), None
        if not self.part:
            return
        self.canvas.itemconfigure(self.hint, text="")
        buffer = io.BytesIO()
        self.image.crop(self.part).save(buffer, "PNG")
        say(image=base64.b64encode(buffer.getvalue()).decode())
        self.ask()

    def ask(self) -> None:
        w, h = 460, 250
        x, y = place(self.part, (w, h), self.wide, self.high)
        card = self.card = tk.Frame(self.canvas, bg=DARK, highlightbackground=PURPLE, highlightthickness=1, padx=14, pady=12)
        self.canvas.create_window(x, y, window=card, anchor="nw", width=w, height=h)
        self.entry = tk.Entry(card, bg=FIELD, fg=INK, insertbackground="white", relief="flat", font=("Segoe UI", 12))
        self.entry.pack(fill="x", ipady=6)
        row = tk.Frame(card, bg=DARK)
        row.pack(fill="x", pady=(8, 0))
        for label in ("Explain", "Solve", "Translate", "Copy text"):
            tk.Button(row, text=label, command=lambda t=label: self.send(t), bg=FIELD, fg=INK, activebackground=PURPLE, activeforeground="white", relief="flat", bd=0, padx=10, pady=3, font=("Segoe UI", 9), cursor="hand2").pack(side="left", padx=(0, 6))
        self.answer = tk.Text(card, bg=DARK, fg=SOFT, relief="flat", wrap="word", font=("Segoe UI", 11), height=6, cursor="arrow", highlightthickness=0)
        self.answer.pack(fill="both", expand=True, pady=(8, 0))
        self.write("Type a question and press Enter, or say it to me. Esc closes this.")
        self.entry.bind("<Return>", lambda _: self.send(self.entry.get().strip() or "Explain"))
        self.entry.focus_force()

    def write(self, text: str) -> None:
        self.answer.config(state="normal")
        self.answer.delete("1.0", "end")
        self.answer.insert("1.0", text)
        self.answer.config(state="disabled")
        self.answer.yview_moveto(0)

    def send(self, question: str) -> None:
        self.write("Looking...")
        self.entry.delete(0, "end")
        say(question=question[:600])

    def heard(self, data: dict) -> None:
        if data.get("close"):
            self.root.destroy()
        elif self.card and data.get("answer"):
            if data.get("copy"):
                self.root.clipboard_clear()
                self.root.clipboard_append(data["copy"])
                self.root.update()
            self.write(str(data["answer"])[:4000])


class Subtitles:
    """Two lines at the bottom. Clicks go through it, and it never takes the keyboard from the video."""

    def __init__(self) -> None:
        root = self.root = tk.Tk()
        root.withdraw()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.attributes("-alpha", .86)
        root.configure(bg="#0b0615")
        wide, self.high = root.winfo_screenwidth(), root.winfo_screenheight()
        self.width, self.middle, self.last, self.clear = round(wide * .72), wide // 2, "", None
        self.label = tk.Label(root, bg="#0b0615", fg="white", font=("Segoe UI Semibold", 19), wraplength=self.width - 40, justify="center", padx=20, pady=8)
        self.label.pack()
        root.update_idletasks()
        window = int(root.frame(), 16)
        style = ctypes.windll.user32.GetWindowLongW(window, -20)
        ctypes.windll.user32.SetWindowLongW(window, -20, style | 0x80000 | 0x20 | 0x80 | 0x08000000)  # layered, click-through, no task bar button, never active
        listen(root, self.heard)

    def heard(self, data: dict) -> None:
        text = str(data.get("text") or "")[:400]
        if self.clear:
            self.root.after_cancel(self.clear)
        if not text:
            self.root.withdraw()
            return
        self.label.config(text=text, fg=SOFT if data.get("note") else "white")
        self.root.update_idletasks()
        w, h = self.label.winfo_reqwidth(), self.label.winfo_reqheight()
        self.root.geometry(f"{w}x{h}+{self.middle - w // 2}+{self.high - h - round(self.high * .1)}")
        self.root.deiconify()
        self.root.attributes("-topmost", True)
        self.clear = self.root.after(max(3500, 70 * len(text)), self.root.withdraw)


def main(kind: str) -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2 if kind == "circle" else 1)
    except OSError:
        pass
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    window = Circle() if kind == "circle" else Subtitles()
    say(ready=True)
    window.root.mainloop()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
