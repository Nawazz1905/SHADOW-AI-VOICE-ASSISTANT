"""Small always-on-top SHADOW core: a soft violet glow. Drag to move, click for the window, right-click for more."""
from __future__ import annotations

import ctypes
import json
import math
import os
import subprocess
import threading
import time
import tkinter as tk
import urllib.request
from ctypes import wintypes

import numpy as np

from .config import data_dir

# (glow, light) of each mode
COLOURS = {"base": ((147, 51, 234), (216, 166, 255)), "danger": ((255, 42, 61), (255, 160, 130)), "guest": ((205, 165, 255), (245, 230, 255)), "lockdown": ((255, 42, 61), (255, 160, 130)), "offline": ((90, 84, 110), (150, 145, 165))}
SIZE = 60  # with its glow; the dark disc in it is 26 wide


class Layer:
    """A window drawn with real transparency per pixel, so its edges can be soft. Tk alone only knows on or off."""

    def __init__(self, window: int, size: int) -> None:
        self.window, self.size = window, size
        self.user, self.gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        P, I = ctypes.c_void_p, ctypes.c_int
        for lib, name, back, args in ((self.user, "GetDC", P, [P]), (self.gdi, "CreateCompatibleDC", P, [P]), (self.gdi, "SelectObject", P, [P, P]), (self.gdi, "CreateDIBSection", P, [P, P, wintypes.UINT, P, P, wintypes.DWORD]),
                                      (self.user, "GetWindowLongW", ctypes.c_long, [P, I]), (self.user, "SetWindowLongW", ctypes.c_long, [P, I, ctypes.c_long]),
                                      (self.user, "UpdateLayeredWindow", wintypes.BOOL, [P, P, P, P, P, P, wintypes.DWORD, P, wintypes.DWORD])):
            getattr(lib, name).restype, getattr(lib, name).argtypes = back, args
        self.user.SetWindowLongW(window, -20, self.user.GetWindowLongW(window, -20) | 0x80000 | 0x80)  # layered, not in the task bar
        header = (ctypes.c_uint32 * 11)(40, size, (-size) & 0xFFFFFFFF, 1 | 32 << 16)
        bits = P()
        self.dc = self.gdi.CreateCompatibleDC(None)
        self.gdi.SelectObject(self.dc, self.gdi.CreateDIBSection(self.dc, header, 0, ctypes.byref(bits), None, 0))
        self.pixels = np.ctypeslib.as_array((ctypes.c_uint8 * (size * size * 4)).from_address(bits.value)).reshape(size, size, 4)

    def show(self, rgb: np.ndarray, alpha: np.ndarray) -> bool:
        """rgb already multiplied by alpha, both 0 to 1."""
        self.pixels[..., :3] = (np.minimum(rgb, alpha[..., None]) * 255)[..., ::-1]
        self.pixels[..., 3] = alpha * 255
        size, zero, blend = wintypes.SIZE(self.size, self.size), wintypes.POINT(0, 0), (ctypes.c_uint8 * 4)(0, 0, 255, 1)
        return bool(self.user.UpdateLayeredWindow(self.window, None, None, ctypes.byref(size), self.dc, ctypes.byref(zero), 0, ctypes.byref(blend), 2))


def picture(size: int, phase: float, colours, busy: float = 0.0, mic: bool = False, looked: bool = False, waiting: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """One frame of a small eclipse. Everything fades out smoothly; there is no hard edge anywhere."""
    glow, light = (np.array(c, np.float32) / 255 for c in colours)
    y, x = np.mgrid[0:size, 0:size].astype(np.float32)
    x, y = (x - size / 2 + .5) / size * 60, (y - size / 2 + .5) / size * 60  # drawn on a 60 by 60 sheet
    r, a = np.hypot(x, y), np.arctan2(y, x)
    ring = 13 + .35 * math.sin(phase)
    out = np.clip(r - ring, 0, None)
    wave = 1 + .28 * np.sin(2 * a + phase) + .2 * np.sin(3 * a - 1.3 * phase)
    halo = np.exp(-out / (4.6 * wave)) * (.62 + .1 * math.sin(phase * .8) + .25 * busy) * np.clip((29 - r) / 9, 0, 1)
    disc = np.clip(ring - r + .5, 0, 1)
    rim = np.exp(-((r - ring) / 1.15) ** 2) * (.55 + .45 * np.cos(a - phase * .7))
    alpha = np.maximum(disc * .94, halo)
    rgb = halo[..., None] * glow * (1 - disc[..., None]) + disc[..., None] * np.array([.045, .02, .09], np.float32) + rim[..., None] * light
    alpha = np.maximum(alpha, rim * .95)
    for on, px, py, size_, colour in ((mic, 0, 19.5, 1.9, (.45, 1, .75)), (looked, -17, -17, 5, (1, .16, .24)), (waiting, 17, -17, 4, (1, .74, .3))):
        if on:
            spot = np.clip(size_ - np.hypot(x - px, y - py) + .5, 0, 1)
            rgb = rgb * (1 - spot[..., None]) + spot[..., None] * np.array(colour, np.float32)
            alpha = np.maximum(alpha, spot)
    return np.clip(rgb, 0, 1), np.clip(alpha, 0, 1)


def refused(exc: Exception) -> bool:
    """Nobody answers at that door any more; a slow answer is something else."""
    return isinstance(exc, ConnectionRefusedError) or isinstance(getattr(exc, "reason", None), ConnectionRefusedError)


def crashed() -> bool:
    """SHADOW takes ipc.json away when it is stopped on purpose. Still there without anybody answering: it fell over."""
    return (data_dir() / "ipc.json").exists()


def may_restart(most: int = 3, within: float = 1800) -> bool:
    """Not again and again when it cannot run at all."""
    path = data_dir() / "restarts.json"
    try:
        past = [t for t in json.loads(path.read_text("utf-8")) if time.time() - t < within]
    except (OSError, ValueError, TypeError):
        past = []
    if len(past) >= most:
        return False
    path.write_text(json.dumps([*past, time.time()]), "utf-8")
    return True


class Widget:
    def __init__(self) -> None:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # otherwise Windows enlarges it and it looks rough
        except OSError:
            pass
        self.state, self.phase = {"mode": "offline"}, 0.0
        self.colours = [np.array(c, np.float32) for c in COLOURS["offline"]]
        root = self.root = tk.Tk()
        self.size = round(SIZE * root.winfo_fpixels("1i") / 96)
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.geometry(f"{self.size}x{self.size}+{root.winfo_screenwidth() - round(self.size * 1.25)}+{root.winfo_screenheight() - round(self.size * 2.4)}")
        root.configure(cursor="hand2")
        root.bind("<ButtonPress-1>", self.press)
        root.bind("<B1-Motion>", self.drag)
        root.bind("<ButtonRelease-1>", self.release)
        root.bind("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))
        self.menu = tk.Menu(root, tearoff=0, bg="#150a26", fg="#eadcff", activebackground="#7c3aed", activeforeground="white", bd=0, font=("Segoe UI", 10))
        for label, action in (("Open SHADOW", lambda: self.send("open")), ("Quick message", self.quick), ("Circle and ask (Ctrl+Alt+A)", lambda: self.send("circle")), ("Wake word on or off", lambda: self.send("wake")),
                              ("Stop speaking", lambda: self.send("say_stop")), ("Quit SHADOW", lambda: self.send("stop"))):
            self.menu.add_command(label=label, command=action)
        root.update()
        self.layer = Layer(int(root.frame(), 16), self.size)
        threading.Thread(target=self.watch, daemon=True).start()
        threading.Thread(target=self.hotkey, daemon=True).start()
        self.draw()

    def call(self, cmd: str, **data):
        info = json.loads((data_dir() / "ipc.json").read_text("utf-8"))
        request = urllib.request.Request(f"http://127.0.0.1:{info['port']}/ipc", json.dumps({"cmd": cmd, **data}).encode(), {"X-Shadow": info["key"], "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.load(response)

    def send(self, cmd: str) -> None:
        def go():
            try:
                self.call(cmd)
            except OSError:
                pass
        threading.Thread(target=go, daemon=True).start()

    def watch(self) -> None:
        gone = 0
        while True:
            try:
                self.state, gone = self.call("state"), 0
            except (OSError, ValueError) as exc:
                self.state = {"mode": "offline"}
                gone = gone + 1 if refused(exc) else 0
                if gone >= 3 and crashed() and may_restart():
                    if subprocess.run(["schtasks", "/run", "/tn", "SHADOW"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW).returncode == 0:
                        os._exit(0)  # the new one brings its own orb
            time.sleep(4)

    def hotkey(self) -> None:
        """Ctrl+Alt+A anywhere: draw a box and ask. Windows sends only this one combination here; no other key is seen."""
        user, message = ctypes.windll.user32, wintypes.MSG()
        if not user.RegisterHotKey(None, 1, 0x4003, 0x41):  # Ctrl, Alt, no repeat
            return  # another program has it; the menu and her voice still work
        while user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == 0x0312:
                self.send("circle")

    def press(self, event) -> None:
        self.start, self.moved = (event.x, event.y), False

    def drag(self, event) -> None:
        if self.moved or abs(event.x - self.start[0]) + abs(event.y - self.start[1]) > 5:
            self.moved = True
            self.root.geometry(f"+{event.x_root - self.start[0]}+{event.y_root - self.start[1]}")

    def release(self, event) -> None:
        if not self.moved:
            self.send("open")

    def quick(self) -> None:
        box = tk.Toplevel(self.root, bg="#150a26", padx=14, pady=12)
        box.title("SHADOW")
        box.attributes("-topmost", True)
        box.geometry(f"440x210+{max(0, self.root.winfo_x() - 420)}+{max(0, self.root.winfo_y() - 110)}")
        entry = tk.Entry(box, bg="#24123f", fg="white", insertbackground="white", relief="flat", font=("Segoe UI", 12))
        entry.pack(fill="x", ipady=6)
        answer = tk.Message(box, bg="#150a26", fg="#d9c8ff", font=("Segoe UI", 10), width=370, anchor="nw", text="Ask me anything, then press Enter.")
        answer.pack(fill="both", expand=True, pady=8)
        entry.focus_force()

        def ask(_=None):
            text = entry.get().strip()
            if not text:
                return
            entry.delete(0, "end")
            answer.config(text="Thinking...")

            def go():
                try:
                    reply = self.call("chat", text=text)
                except (OSError, ValueError):
                    reply = "SHADOW did not answer."
                self.root.after(0, lambda: answer.winfo_exists() and answer.config(text=str(reply)[:900]))
            threading.Thread(target=go, daemon=True).start()
        entry.bind("<Return>", ask)
        box.bind("<Escape>", lambda _: box.destroy())

    def draw(self) -> None:
        for now, goal in zip(self.colours, COLOURS.get(self.state.get("mode"), COLOURS["base"])):
            now += (np.array(goal, np.float32) - now) * .12
        voice = self.state.get("voice", {})
        talking = voice.get("state") in ("speaking", "thinking", "hearing", "transcribing")
        self.phase += .16 if talking else .07
        self.layer.show(*picture(self.size, self.phase, self.colours, float(talking), voice.get("state") not in (None, "off"), bool(self.state.get("looked")), bool(self.state.get("approvals"))))
        self.root.after(70 if talking else 110, self.draw)


if __name__ == "__main__":
    Widget().root.mainloop()
