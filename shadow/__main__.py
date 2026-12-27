"""Start SHADOW, or talk to the copy that is already running: run, open, stop."""
from __future__ import annotations

import asyncio
import ctypes
import json
import logging
import logging.handlers
import subprocess
import sys
import time
import urllib.error
import urllib.request

from .backup import apply_pending_restore
from .config import ROOT, data_dir
from .recovery import database_problem, recover
from .security import redact


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def setup_logging() -> None:
    handler = logging.handlers.RotatingFileHandler(data_dir() / "shadow.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    for noisy in ("primp", "ddgs", "comtypes"):
        logging.getLogger(noisy).setLevel(logging.ERROR)


def ipc(cmd: str) -> bool:
    try:
        info = json.loads((data_dir() / "ipc.json").read_text("utf-8"))
        request = urllib.request.Request(f"http://127.0.0.1:{info['port']}/ipc", json.dumps({"cmd": cmd}).encode(), {"X-Shadow": info["key"], "Content-Type": "application/json"})
        urllib.request.urlopen(request, timeout=8).read()
        return True
    except (OSError, ValueError, KeyError, urllib.error.URLError):
        return False


KERNEL = ctypes.WinDLL("kernel32", use_last_error=True)
KERNEL.CreateMutexW.restype = ctypes.c_void_p
KERNEL.CloseHandle.argtypes = [ctypes.c_void_p]


def claim() -> tuple[int | None, bool]:
    """Take the name that only one running copy may hold. Returns the handle, and whether another copy has it."""
    ctypes.set_last_error(0)
    handle = KERNEL.CreateMutexW(None, False, f"Local\\SHADOW-{str(data_dir()).lower().replace(chr(92), chr(95))}")
    return handle, ctypes.get_last_error() == 183


def running() -> bool:
    handle, taken = claim()
    if handle:
        KERNEL.CloseHandle(handle)
    return taken


async def main(widget: bool = True) -> None:
    from .core import Core
    from .server import Server
    from .telegram import Telegram
    from .voice import Voice
    core = Core()
    core.loop = asyncio.get_running_loop()
    core.loop.set_exception_handler(lambda loop, about: None if isinstance(about.get("exception"), ConnectionResetError) else loop.default_exception_handler(about))  # a closed window, not an error
    core.voice = Voice(core)
    telegram = Telegram(core)
    server = Server(core, telegram, core.voice)
    runner = await server.serve()
    await core.start()
    core.spawn(telegram.run())
    core.spawn(telegram.watch())
    core.spawn(core.voice.run())
    core.spawn(core.eyes.run())
    core.spawn(core.popups.run())
    floating = subprocess.Popen([sys.executable, "-m", "shadow.widget"], cwd=ROOT) if widget else None
    try:
        await server.stopping.wait()
    finally:
        if floating:
            floating.terminate()
        core.voice.interrupt()
        await runner.cleanup()
        await core.stop()
        (data_dir() / "ipc.json").unlink(missing_ok=True)


def cli() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd in ("open", "stop"):
        if ipc(cmd):
            for _ in range(150 if cmd == "stop" else 0):  # wait until it has really stopped, so it can be started again
                if not running():
                    break
                time.sleep(0.1)
            return 0
        if cmd == "stop":
            return 1
        subprocess.Popen([sys.executable, "-m", "shadow", "run", "--open"], cwd=ROOT, creationflags=subprocess.CREATE_NO_WINDOW)
        return 0
    # One copy only: a named mutex also covers a copy that is still starting.
    for _ in range(100):
        mutex, taken = claim()
        if mutex and not taken:
            break
        if mutex:
            KERNEL.CloseHandle(mutex)
        if ipc("open"):
            return 0
        time.sleep(0.2)  # the other copy is starting or stopping
    else:
        return 0
    setup_logging()
    log = logging.getLogger("shadow")
    try:
        apply_pending_restore()
    except OSError:
        log.exception("the restore is not finished; it continues at the next start")
        return 1
    if problem := database_problem():
        log.error("the database cannot be used: %s", problem)
        if not recover(problem):
            return 1
    if "--open" in sys.argv:
        import threading
        threading.Timer(4, ipc, ("open",)).start()
    try:
        import faulthandler
        faulthandler.enable(open(data_dir() / "crash.log", "a", encoding="utf-8"))  # noqa: SIM115 - open as long as it runs; names the place when a library crashes
    except (OSError, RuntimeError):
        log.warning("no crash record this time")
    try:
        asyncio.run(main("--no-widget" not in sys.argv))
    except Exception:
        log.exception("SHADOW stopped")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(cli())
