"""Files, commands, applications, windows, system health, security and Git."""
from __future__ import annotations

import asyncio
import ctypes
import difflib
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import time
import winreg
from ctypes import wintypes
from pathlib import Path
from urllib.parse import urlparse

import psutil

from . import winaudio
from .actions import Context, Risk, Tool
from .config import ROOT, data_dir
from .tools_web import named

S, I, N = {"type": "string"}, {"type": "integer"}, {"type": "number"}
NO_WINDOW = subprocess.CREATE_NO_WINDOW
MAX_READ = 200_000
_PRIVATE_PARTS = {".ssh", ".aws", ".gnupg", ".azure", ".kube", ".docker", ".gcloud", ".password-store", ".mozilla", ".thunderbird", "appdata", "programdata", "$recycle.bin", "system volume information"}
_PRIVATE_NAMES = re.compile(r"(?i)^(\.env(\..*)?|id_(rsa|ed25519|ecdsa).*|.*\.(pem|pfx|p12|kdbx?|key|ppk|jks|keystore|ovpn|rdp|gpg|asc)|\.?(git-)?credentials?(\.\w+)?|vault\.(bin|bak)"
                            r"|[._](netrc|npmrc|pypirc|pgpass|my\.cnf|htpasswd|dockercfg)|((auth|access|refresh|oauth|bearer|session|api|bot|git|github)[-_. ]?)?(tokens?|secrets?|api[-_ ]?keys?|client[-_]secret.*|service[-_]account.*)\.(json|txt|ya?ml|toml|ini|cfg|env)"
                            r"|.*(passwords?|passwd|passphrases?|recovery[-_ ]?codes?|backup[-_ ]?codes|seed[-_ ]?phrase)[^.]*(\.(txt|md|csv|tsv|json|ya?ml|ini|docx?|xlsx?|odt|ods|rtf|pdf))?"
                            r"|wallet\.dat|login data|cookies(\.sqlite|\.txt)?|key[34]\.db|logins\.json)$")
# New files of these kinds are created without asking. Everything else might be run by some program.
_INERT = {".txt", ".md", ".rst", ".csv", ".tsv", ".srt", ".log"}
_NOT_INERT = re.compile(r"(?i)^(requirements|constraints|cmakelists|robots).*\.txt$")
# Settings inside a repository that make Git start a program.
_GIT_RUNS = re.compile(r"^(filter\..*\.(clean|smudge|process)|diff\.(.*\.)?(textconv|command|external)|merge\..*\.driver|core\.(sshcommand|askpass|gitproxy|worktree)"
                       r"|credential\.(.*\.)?helper|gpg\.(.*\.)?program|remote\..*\.(uploadpack|receivepack|vcs))$")
_SKIP = {"node_modules", ".git", ".venv", "venv", "__pycache__", "dist", "build", ".next", "target"}


def folder_problem(path: Path) -> str | None:
    """Why a folder is too broad or too sensitive to be opened to agents. None when it is fine."""
    system = [Path(os.environ[k]).resolve() for k in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData") if os.environ.get(k)]
    if not path.is_dir() or str(path).startswith("\\\\"):
        return "choose a folder on this laptop"
    if path == Path(path.anchor) or path.parent == Path.home().parent or any(own.is_relative_to(path) for own in (Path.home(), ROOT, data_dir().resolve())):
        return "this folder is too wide: it holds a whole drive, a whole user account or SHADOW itself"
    if any(path.is_relative_to(s) for s in system) or path.is_relative_to(ROOT) or path.is_relative_to(data_dir().resolve()):
        return "this is a system folder or belongs to SHADOW"
    if any(p.lower() in _PRIVATE_PARTS for p in path.parts):
        return "programs keep passwords and keys here"
    return None


class PathGuard:
    def __init__(self, settings) -> None:
        self.settings = settings

    def check(self, raw: str) -> Path:
        """Resolve links first, then require an authorised, non-secret location."""
        if raw.startswith(("\\\\", "//")) or ":" in raw[2:]:
            raise PermissionError("network paths and alternate streams are not allowed")
        path = Path(raw).expanduser()
        if not path.is_absolute():
            raise PermissionError("use a full path")
        path = path.resolve()
        folders = [Path(f).resolve() for f in self.settings.get("authorised_folders", [])]
        home = next((f for f in folders if path.is_relative_to(f)), None)
        if home is None:
            raise PermissionError(f"{path} is outside the folders the owner allowed; call allow_folder with this path now, which asks them to add it")
        if path.is_relative_to(ROOT) or path.is_relative_to(data_dir().resolve()):
            raise PermissionError("SHADOW's own files cannot be touched by agents")
        if any(p.lower() in _PRIVATE_PARTS for p in path.relative_to(home).parts) or _PRIVATE_NAMES.match(path.name) or (path.parent.name.lower() == ".git" and path.name.lower() == "config"):
            raise PermissionError("this looks like a credential or system file")
        return path

    def walk(self, limit_seconds: float = 8):
        stop = time.monotonic() + limit_seconds
        for folder in self.settings.get("authorised_folders", []):
            for base, dirs, files in os.walk(folder):
                if time.monotonic() > stop:
                    return
                here = Path(base)
                dirs[:] = [d for d in dirs if d not in _SKIP and d.lower() not in _PRIVATE_PARTS and (here / d).resolve() != ROOT]
                yield here, dirs, files


async def run_process(args: list[str], cwd: str | None = None, timeout: float = 60, limit: int = 20_000, extra: dict[str, str] | None = None) -> tuple[int, str]:
    """Run without a shell window, with a clean environment; kill the whole tree on timeout or cancel."""
    env = {k: v for k, v in os.environ.items() if not re.search(r"(?i)key|token|secret|passw|credential", k)} | (extra or {})
    process = await asyncio.create_subprocess_exec(*args, cwd=cwd, env=env, stdin=asyncio.subprocess.DEVNULL,
                                                   stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, creationflags=NO_WINDOW)
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout)
    except BaseException:
        try:
            parent = psutil.Process(process.pid)
            for child in parent.children(recursive=True):
                child.kill()
            parent.kill()
        except psutil.Error:
            pass
        raise
    text = output.decode("utf-8", "replace")
    return process.returncode or 0, text if len(text) <= limit else text[:limit // 2] + "\n... cut ...\n" + text[-limit // 2:]


async def powershell(script: str, timeout: float = 30, env_args: dict[str, str] | None = None) -> str:
    """Run a fixed script. Values go in through JSON on the command line, never spliced into code."""
    if env_args:
        packed = json.dumps(env_args).replace("'", "''")
        script = f"$a = ConvertFrom-Json '{packed}'; {script}"
    code, text = await run_process(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                                    "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + script], timeout=timeout)
    if code:
        raise RuntimeError(text.strip()[:500] or f"PowerShell exit code {code}")
    return text.strip()


async def screen_brightness() -> int:
    return int(await powershell("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness | Select-Object -First 1).CurrentBrightness"))


def runnable(path: Path) -> bool:
    """Could some program execute this file, or read it as instructions for what to run?"""
    return path.suffix.lower() not in _INERT or bool(_NOT_INERT.match(path.name)) or any(p.startswith(".") for p in path.parts)


def project_state(folder: Path) -> str:
    """A fingerprint of everything in a project that can influence what a command does."""
    rows, digest = [], hashlib.sha256()
    for base, dirs, files in os.walk(folder):
        here = Path(base)
        dirs[:] = sorted(d for d in dirs if d not in _SKIP and d != ".pytest_cache")
        if (here / ".git").is_dir():
            rows += [here / ".git/config", *sorted((here / ".git/hooks").glob("*"))]
        rows += [here / name for name in sorted(files) if runnable(Path(name))]
        if len(rows) > 20_000:
            raise PermissionError("this project is too large for a standing permission")
    for path in rows:
        try:
            info = path.stat()
        except OSError:
            continue
        digest.update(f"{path}|{info.st_size}|{info.st_mtime_ns}\n".encode())
    return digest.hexdigest()


def touches_shadow(command: str, folder: Path) -> bool:
    """Does a command name SHADOW's own files? It catches the usual ways of writing a path, not every trick;
    the owner's approval is the real protection."""
    text = re.sub(r"[`^\"']", "", command.replace("/", "\\"))
    text = re.sub(r"(?i)\$\{?env:(\w+)\}?|%(\w+)%", lambda m: os.environ.get(m[1] or m[2], ""), text)
    text = re.sub(r"(?i)\$home\b|(?<![\w~])~(?=\\|\s|$)", lambda m: str(Path.home()), text)
    own = (ROOT, data_dir().resolve())
    if any(str(p).lower() in text.lower() for p in own):
        return True
    for word in re.split(r"[\s;|&(){}<>=,]+", text):
        try:
            path = (folder / word).resolve()
        except (OSError, ValueError):
            continue
        if word and any(path.is_relative_to(p) for p in own):
            return True
    return False


# Forms that keep the owner from seeing what a command will really do.
_HIDDEN = re.compile(r"(?i)\s-e(nc?|ncodedcommand)?\s+[A-Za-z0-9+/=]{16,}|frombase64string|invoke-expression|\biex\b|\[char|downloadstring|-join|-f\s*['\"]")


def recycle_problem(path: Path) -> str | None:
    """Why Windows would delete this for good instead of keeping it in the Recycle Bin. None when it will be kept."""
    kernel, drive = ctypes.windll.kernel32, path.anchor
    if kernel.GetDriveTypeW(drive) != 3:
        return "this drive has no Recycle Bin"
    volume = ctypes.create_unicode_buffer(64)
    if not kernel.GetVolumeNameForVolumeMountPointW(drive, volume, 64):
        return "the drive could not be identified"
    limit, off = 1024, 0  # a careful guess in MB when Windows has not stored a size yet
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\BitBucket\\Volume\\" + volume.value[10:].strip("\\")) as key:
            limit, off = winreg.QueryValueEx(key, "MaxCapacity")[0], winreg.QueryValueEx(key, "NukeOnDelete")[0]
    except FileNotFoundError:
        pass
    if off:
        return "the Recycle Bin is switched off for this drive"
    size = path.stat().st_size if path.is_file() else sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    return f"it is larger than the Recycle Bin ({limit} MB)" if size >= limit * 2**20 else None


def recycle(path: Path) -> None:
    if problem := recycle_problem(path):
        raise OSError(f"not deleted, because Windows would delete it permanently: {problem}")
    class Op(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("func", wintypes.UINT), ("src", wintypes.LPCWSTR), ("dst", wintypes.LPCWSTR),
                    ("flags", ctypes.c_ushort), ("aborted", wintypes.BOOL), ("maps", ctypes.c_void_p), ("title", wintypes.LPCWSTR)]
    # With undo and without dialogs, except that Windows must ask before deleting anything permanently (0x4000).
    op = Op(None, 3, str(path) + "\0", None, 0x40 | 0x10 | 0x400 | 0x4 | 0x4000, False, None, None)
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if code or op.aborted or path.exists():
        raise OSError(f"could not move {path} to the Recycle Bin (code {code})")


def system_snapshot() -> dict:
    memory, disk, battery = psutil.virtual_memory(), psutil.disk_usage("C:\\"), psutil.sensors_battery()
    net = psutil.net_if_stats()
    return {"cpu_percent": psutil.cpu_percent(None), "ram_percent": memory.percent, "ram_free_mb": memory.available // 2**20,
            "disk_free_gb": round(disk.free / 1e9, 1), "disk_percent": disk.percent,
            "battery_percent": battery.percent if battery else None, "charging": battery.power_plugged if battery else None,
            "network_up": any(s.isup for n, s in net.items() if "loopback" not in n.lower()),
            "uptime_hours": round((time.time() - psutil.boot_time()) / 3600, 1),
            "shadow_mb": psutil.Process().memory_info().rss // 2**20}


def place(raw: str) -> str:
    """Turns "movies" or "downloads" into the real folder, wherever Windows keeps it."""
    value = {"desktop": "Desktop", "documents": "Personal", "downloads": "{374DE290-123F-4565-9164-39C4925E467B}", "pictures": "My Pictures", "photos": "My Pictures",
             "movies": "My Video", "videos": "My Video", "music": "My Music"}.get(re.sub(r"(?i)^(my|the)\s+|\s+folder$", "", re.split(r"[\\/]", raw.strip().rstrip("\\/"))[-1]).lower())
    if not value or re.search(r"[\\/]", raw) and Path(raw).exists():  # a guessed path such as C:\\Users\\User\\Movies still finds the real folder
        return raw
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
        return os.path.expandvars(winreg.QueryValueEx(key, value)[0])


def open_windows() -> list[str]:
    """program: title, front window first."""
    out = []
    for handle, title in _windows():
        pid = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
        try:
            name = psutil.Process(pid.value).name().removesuffix(".exe")
        except psutil.Error:
            name = "?"
        if title not in ("Program Manager", "Windows Input Experience") and name not in ("TextInputHost", "ApplicationFrameHost"):
            out.append(f"{name}: {title}")
    return out


def _browser_profile(app: str, want: str) -> tuple[str, str, str]:
    """(program, profile folder, profile name). Only the names are read."""
    import winreg
    exe, where = next(((e, w) for key, e, w in (("chrome", "chrome.exe", "Google/Chrome"), ("edge", "msedge.exe", "Microsoft/Edge"), ("brave", "brave.exe", "BraveSoftware/Brave-Browser")) if key in app.lower()), ("", ""))
    if not exe:
        raise LookupError("only Chrome, Edge and Brave have profiles I can open")
    known = json.loads((Path(os.environ["LOCALAPPDATA"]) / where / "User Data/Local State").read_text("utf-8"))["profile"]["info_cache"]
    names, want = {folder: str(p.get("name", folder)) for folder, p in known.items()}, want.lower().strip()
    hits = [f for f, n in names.items() if n.lower() == want] or [f for f, n in names.items() if want in n.lower() or want in str(known[f].get("gaia_name", "")).lower()]
    if len(hits) != 1:
        raise LookupError(f"{'several profiles match' if hits else 'no profile matches'} '{want}'. The profiles are: {', '.join(sorted(names.values()))}")
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            return winreg.QueryValue(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}").strip('"'), hits[0], names[hits[0]]
        except OSError:
            continue
    raise LookupError(f"{app} was not found")


def _windows() -> list[tuple[int, str]]:
    user, found = ctypes.windll.user32, []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(handle, _):
        if user.IsWindowVisible(handle) and (size := user.GetWindowTextLengthW(handle)):
            text = ctypes.create_unicode_buffer(size + 1)
            user.GetWindowTextW(handle, text, size + 1)
            found.append((handle, text.value))
        return True
    user.EnumWindows(visit, 0)
    return found


def _program(handle: int) -> str:
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
    try:
        return psutil.Process(pid.value).name().lower()
    except psutil.Error:
        return ""


def windows_of(exe: str) -> list[tuple[int, str]]:
    """The windows of a program, the front one first. SHADOW's own window is a browser window too and never counts."""
    return [(h, t) for h, t in _windows() if t != "SHADOW" and _program(h) == exe]


def show_new(exe: str, before: list[tuple[int, str]], seconds: float = 8) -> bool:
    """A program was just started. Wait for its window and bring it to the front, because Windows often leaves it behind."""
    user, end, old = ctypes.windll.user32, time.time() + seconds, dict(before)
    while time.time() < end:
        time.sleep(.4)
        if not user.GetForegroundWindow():
            return False  # locked
        now = windows_of(exe)
        fresh = [h for h, t in now if old.get(h) != t]
        if fresh or now and time.time() > end - seconds + 2:
            handle = (fresh or [now[0][0]])[0]
            return user.GetForegroundWindow() == handle or _to_front(handle)
    return False


def show_app(name: str, before: list[tuple[int, str]], seconds: float = 9) -> bool:
    """The same for any program: its window has a word of the name in the title or in the file name. A new window in front counts too."""
    user, start, old = ctypes.windll.user32, time.time(), dict(before)
    names = [w for w in re.findall(r"\w{3,}", name.lower()) if w not in ("microsoft", "google", "the", "app")] or [name.lower()]
    ours = lambda h, t: any(n in t.lower() or n in _program(h) for n in names)
    while time.time() < start + seconds:
        time.sleep(.4)
        if not (front := user.GetForegroundWindow()):
            return False
        now = [(h, t) for h, t in _windows() if t not in ("SHADOW", "Program Manager", "Windows Input Experience")]
        mine = [h for h, t in now if ours(h, t)]
        fresh = [h for h in mine if h not in old]
        if fresh or mine and time.time() > start + 2:
            handle = front if front in mine and not fresh else (fresh or mine)[0]
            return user.GetForegroundWindow() == handle or _to_front(handle)
        if time.time() > start + 3 and any(h == front and h not in old for h, _ in now):
            return True
    return False


def browser_to_front(services) -> bool:
    from .browser import program
    found = windows_of(BROWSER_EXE.get(program(services.settings)[0], "chrome.exe"))
    return bool(found) and _to_front(found[0][0])


BROWSER_EXE = {"google chrome": "chrome.exe", "microsoft edge": "msedge.exe", "brave": "brave.exe", "chrome": "chrome.exe", "edge": "msedge.exe"}


def _to_front(handle: int) -> bool:
    user = ctypes.windll.user32
    if user.IsIconic(handle):
        user.ShowWindow(handle, 9)
    user.keybd_event(0x12, 0, 0, 0)  # Windows lets a program change the front window only after a key press
    user.SetForegroundWindow(handle)
    user.keybd_event(0x12, 0, 2, 0)
    time.sleep(.25)
    if user.GetForegroundWindow() == handle:
        return True
    # Windows refused. Joined to the thread of the window in front, the same request counts as coming from there.
    mine, theirs = ctypes.windll.kernel32.GetCurrentThreadId(), user.GetWindowThreadProcessId(user.GetForegroundWindow(), None)
    joined = theirs and theirs != mine and user.AttachThreadInput(mine, theirs, True)
    try:
        user.BringWindowToTop(handle)
        user.SetForegroundWindow(handle)
    finally:
        if joined:
            user.AttachThreadInput(mine, theirs, False)
    time.sleep(.25)
    if user.GetForegroundWindow() != handle:
        full = user.IsZoomed(handle)
        user.ShowWindow(handle, 6)  # a window that is restored is always put in front
        time.sleep(.3)
        user.ShowWindow(handle, 3 if full else 9)
        time.sleep(.5)
    return user.GetForegroundWindow() == handle


def window_picture(name: str | int):
    """A picture of one program's window, also when it is behind others. None if it is not open or cannot be drawn."""
    from PIL import Image
    user, gdi = ctypes.windll.user32, ctypes.windll.gdi32
    want = "" if isinstance(name, int) else name.lower().strip()

    def program(handle) -> str:
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(handle, ctypes.byref(pid))
        try:
            return psutil.Process(pid.value).name().lower()
        except psutil.Error:
            return ""
    found = ([(name, "")] if user.IsWindow(name) and not user.IsIconic(name) else []) if isinstance(name, int) else [(h, t) for h, t in _windows() if len(want) > 2 and not user.IsIconic(h) and (want in t.lower() or want in program(h))]
    if not found:
        return None
    handle = max(found, key=lambda w: want in program(w[0]))[0]  # the program itself before a page that mentions it
    box = wintypes.RECT()
    user.GetWindowRect(handle, ctypes.byref(box))
    width, height = box.right - box.left, box.bottom - box.top
    if width < 100 or height < 100:
        return None
    user.GetWindowDC.restype = gdi.CreateCompatibleDC.restype = gdi.CreateCompatibleBitmap.restype = gdi.SelectObject.restype = ctypes.c_void_p
    source = ctypes.c_void_p(user.GetWindowDC(handle))
    memory, bitmap = ctypes.c_void_p(gdi.CreateCompatibleDC(source)), ctypes.c_void_p(gdi.CreateCompatibleBitmap(source, width, height))
    old = ctypes.c_void_p(gdi.SelectObject(memory, bitmap))
    try:
        drawn = user.PrintWindow(handle, memory, 2)  # 2: also what the graphics card draws
        header = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        data = ctypes.create_string_buffer(width * height * 4)
        gdi.SelectObject(memory, old)
        gdi.GetDIBits(memory, bitmap, 0, height, data, header, 0)
    finally:
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(memory)
        user.ReleaseDC(handle, source)
    image = Image.frombuffer("RGB", (width, height), data, "raw", "BGRX", 0, 1)
    return image if drawn and any(low != high for low, high in image.getextrema()) else None


def build(services) -> list[Tool]:
    guard = PathGuard(services.settings)
    apps_cache: dict[str, str] = {}

    # -- files -------------------------------------------------------------
    def search_files(a, ctx):
        needle, hits = a["query"].lower(), []
        for here, dirs, files in guard.walk():
            hits += [str(here / n) for n in dirs + files if needle in n.lower() and not _PRIVATE_NAMES.match(n)]
            if len(hits) >= 60:
                break
        return hits[:60] or "No matching file or folder names in the authorised folders."

    def list_folder(a, ctx):
        path = guard.check(place(a["path"]))
        return [f"{'[dir] ' if e.is_dir() else ''}{e.name}" for e in sorted(path.iterdir())[:300]]

    async def read_file(a, ctx):
        path = guard.check(a["path"])
        if path.stat().st_size > 20_000_000:
            raise ValueError("file is too large to read")
        if path.suffix.lower() in (".pdf", ".docx", ".xlsx", ".xlsm", ".pptx"):
            text, about = await services.inbox.read(path)
            return f"{path.name} ({about})\n\n{text[:MAX_READ // 4]}"
        raw = path.read_bytes()[:MAX_READ]
        if b"\0" in raw[:4000]:
            raise ValueError("this is a binary file")
        return raw.decode("utf-8", "replace")

    def write_risk(a):
        path = guard.check(a["path"])
        return Risk.ASK if path.exists() or runnable(path.relative_to(path.anchor)) else Risk.LOW

    def write_preview(a):
        path = guard.check(a["path"])
        if not path.exists():
            return f"New file {path}\n\n{a['content']}"
        old = path.read_text("utf-8", "replace").splitlines()
        return f"Overwrite {path}\n\n" + "\n".join(difflib.unified_diff(old, a["content"].splitlines(), "current", "new", lineterm=""))

    def write_file(a, ctx):
        path = guard.check(a["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        if not ctx.approved:
            with path.open("x", encoding="utf-8", newline="") as handle:  # refuses to overwrite
                handle.write(a["content"])
            return f"Created {path}"
        saved = ""
        if path.exists():
            folder = data_dir() / "file-checkpoints"
            folder.mkdir(exist_ok=True)
            copy = folder / f"{int(time.time())}-{hashlib.sha1(str(path).encode()).hexdigest()[:8]}-{path.name}"
            shutil.copy2(path, copy)
            saved = f" The previous version is saved as {copy.name}."
        tmp = path.with_name(path.name + ".shadow-tmp")
        tmp.write_text(a["content"], "utf-8", newline="")
        os.replace(tmp, path)
        return f"Wrote {path}.{saved}"

    def move_file(a, ctx):
        source, target = guard.check(a["path"]), guard.check(a["to"])
        if target.exists():
            raise FileExistsError(f"{target} already exists")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(source, target)
        return f"Moved to {target}"

    def delete_file(a, ctx):
        recycle(guard.check(a["path"]))
        return "Moved to the Recycle Bin."

    def find_duplicates(a, ctx):
        sizes: dict[int, list[Path]] = {}
        for here, _, files in guard.walk(15):
            for name in files:
                try:
                    size = (here / name).stat().st_size
                except OSError:
                    continue
                if size > 100_000:
                    sizes.setdefault(size, []).append(here / name)
        groups: dict[str, list[str]] = {}
        stop = time.monotonic() + 30
        for size, paths in sorted(sizes.items(), reverse=True):
            if len(paths) < 2 or time.monotonic() > stop:
                continue
            for path in paths:
                with path.open("rb") as handle:
                    groups.setdefault(hashlib.file_digest(handle, "sha256").hexdigest(), []).append(str(path))
        return [g for g in groups.values() if len(g) > 1][:30] or "No duplicates over 100 KB found."

    # -- commands ----------------------------------------------------------
    def command_risk(a):
        if touches_shadow(a["command"], guard.check(a["folder"])):
            raise PermissionError("commands may not touch SHADOW's own files")
        return Risk.ASK

    def command_preview(a):
        warning = "WARNING: part of this command is hidden or put together while it runs. Reject it unless you know exactly what it does.\n\n" if _HIDDEN.search(a["command"]) else ""
        return f"{warning}In {a['folder']}, PowerShell runs exactly this:\n\n{a['command']}"

    async def run_command(a, ctx):
        code, text = await run_process(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", a["command"]],
                                       cwd=str(guard.check(a["folder"])), timeout=280)
        return f"exit code {code}\n{text}"

    # -- applications ------------------------------------------------------
    async def _apps() -> dict[str, str]:
        if not apps_cache:
            for line in json.loads(await powershell("Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress")):
                apps_cache[line["Name"]] = line["AppID"]
        return apps_cache

    async def open_app(a, ctx):
        apps, want = await _apps(), a["name"].lower().strip()
        want = {"browser": f"{services.settings.get('browser', 'chrome')}", "the browser": f"{services.settings.get('browser', 'chrome')}"}.get(want, want)
        want = {"vs code": "visual studio code", "vscode": "visual studio code", "edge": "microsoft edge", "chrome": "google chrome"}.get(want, want)
        match = (next((n for n in apps if n.lower() == want), None) or next((n for n in apps if n.lower().startswith(want)), None)
                 or next((n for n in apps if want in n.lower()), None))
        if not match and len(want) > 3:  # "whats app", "spotifi"
            flat = {re.sub(r"\W", "", n.lower()): n for n in apps}
            near = difflib.get_close_matches(re.sub(r"\W", "", want), flat, 1, 0.82)
            match = flat[near[0]] if near else None
        if not match:
            raise LookupError(f"no installed application matches '{a['name']}'")
        if a.get("profile") and a["profile"].strip().lower() not in ("default", "main"):
            program, folder, name = _browser_profile(match, a["profile"])
            subprocess.Popen([program, f"--profile-directory={folder}"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
            return f"Opened {match} with the profile {name}."
        exe = BROWSER_EXE.get(match.lower())
        before = windows_of(exe) if exe else _windows()
        await run_process(["explorer.exe", f"shell:AppsFolder\\{apps[match]}"], timeout=15)
        if not await asyncio.to_thread(*((show_new, exe, before) if exe else (show_app, match, before))):
            raise RuntimeError(f"I started {match}, but I don't see its window. The laptop may be locked, or it is still loading")
        return f"{match} is open and in front."

    def website(a) -> str:
        url = a["url"].strip()
        url = url if re.match(r"(?i)https?://", url) else f"https://{url}"
        parts = urlparse(url)
        if not parts.hostname or "." not in parts.hostname or parts.username or re.search(r"[\s\"<>|^`]", url):
            raise ValueError("that is not a web address")
        return url

    def website_risk(a, ctx) -> Risk:
        from .orders import known as known_site
        return Risk.LOW if not (ctx.tainted and ctx.private) or named(website(a), ctx) or ctx.agent == "core" and ctx.said and not ctx.fed and known_site(website(a)) else Risk.ASK

    def open_website(a, ctx):
        from .browser import program
        exe = BROWSER_EXE.get(program(services.settings)[0], "chrome.exe")
        before = windows_of(exe)
        args = [str(program(services.settings)[1]), website(a)]
        if a.get("profile") and a["profile"].strip().lower() not in ("default", "main"):
            args.insert(1, f"--profile-directory={_browser_profile({'chrome': 'Google Chrome', 'edge': 'Microsoft Edge', 'brave': 'Brave'}[program(services.settings)[0]], a['profile'])[1]}")
        subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        seen = show_new(exe, before)
        return f"Opened {args[-1]} on the laptop, in the owner's own browser." + ("" if seen else " Its window is not in front, though: the laptop is locked or another window stayed on top.")

    async def open_folder(a, ctx):
        path = guard.check(place(a["path"]))
        if not path.is_dir():
            raise NotADirectoryError(f"{path} is not a folder")
        inside = [e.is_dir() for e in path.iterdir()]
        os.startfile(str(path))
        return f"Opened {path} on the laptop. It holds {inside.count(False)} files and {inside.count(True)} folders."

    def allow_target(a) -> Path:
        path = Path(place(a["path"])).expanduser().resolve(strict=True)
        if problem := folder_problem(path):
            raise PermissionError(f"not allowed: {problem}")
        return path

    def allow_folder(a, ctx):
        path = allow_target(a)
        services.settings.set("authorised_folders", sorted({*services.settings.get("authorised_folders", []), str(path)}))
        services.audit.log("owner", "folders.changed", added=str(path), channel=ctx.channel)
        return f"{path} is now one of the allowed folders."

    async def open_project(a, ctx):
        path, found = guard.check(a["path"]), shutil.which("code")
        # The program itself, not its .cmd starter: cmd.exe would run parts of a folder's name.
        code = Path(found).resolve().parent.parent / "Code.exe" if found else None
        if not path.is_dir() or not code or not code.exists():
            raise FileNotFoundError("project folder or VS Code not found")
        subprocess.Popen([str(code), str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        return f"Opened {path} in VS Code."

    def focus_window(a, ctx):
        match = next(((h, t) for h, t in _windows() if a["title"].lower() in t.lower()), None)
        if not match:
            raise LookupError("no such window")
        if not _to_front(match[0]):
            raise RuntimeError(f"Windows did not allow switching to {match[1]}")
        return f"Switched to {match[1]}"

    def resize_window(a, ctx):
        want = a["title"].lower().strip()
        found = [(h, t) for h, t in _windows() if t != "Program Manager" and (want in ("all", "everything") or want in t.lower())]
        if not found:
            raise LookupError(f"no open window has '{a['title']}' in its title. Open: {', '.join(t[:40] for _, t in _windows())[:400]}")
        user = ctypes.windll.user32
        for handle, _ in found if want in ("all", "everything") else found[:1]:
            user.ShowWindow(handle, {"minimize": 6, "maximize": 3, "restore": 9}[a["to"]])
        time.sleep(.4)
        if a["to"] == "minimize" and not user.IsIconic(found[0][0]):
            raise RuntimeError(f"{found[0][1]} did not minimize")
        return f"{a['to'].capitalize()}d: {', '.join(t for _, t in found[:1 if want not in ('all', 'everything') else 9])}"

    def close_window(a, ctx):
        """Ask windows to close, exactly like their X button, so a program can still ask about unsaved work."""
        user, want = ctypes.windll.user32, a["name"].lower().strip()
        exe = {"chrome": "chrome.exe", "google chrome": "chrome.exe", "edge": "msedge.exe", "microsoft edge": "msedge.exe", "brave": "brave.exe"}.get(want)

        def fits(handle, title) -> bool:
            pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(handle, ctypes.byref(pid))
            try:
                program = psutil.Process(pid.value).name().lower()
            except psutil.Error:
                return False
            if title in ("Program Manager", "SHADOW") or pid.value == os.getpid():
                return False
            return program == exe if exe else want in title.lower() or want == program.removesuffix(".exe")
        if re.fullmatch(r"(?:the )?claude(?: (?:app|desktop|code|window))?", want):
            raise PermissionError("Claude may still be working for the owner, so it is never closed. resize_window with Claude and minimize puts it away")
        if len(want) < 3:
            raise ValueError("name the program or part of its window title")
        found = [(h, t) for h, t in _windows() if fits(h, t)]
        if not found:
            raise LookupError(f"no open window matches '{a['name']}'")
        if a.get("only_tab"):
            if not _to_front(found[0][0]):
                raise RuntimeError("Windows did not let me bring it to the front, so nothing was closed")
            for key, up in ((0x11, 0), (0x57, 0), (0x57, 2), (0x11, 2)):
                user.keybd_event(key, 0, up, 0)
            return f"Closed one tab: {found[0][1]}"
        for handle, _ in found:
            user.PostMessageW(handle, 0x0010, 0, 0)
        end = time.time() + 4
        while time.time() < end and any(user.IsWindow(h) and user.IsWindowVisible(h) for h, _ in found):
            time.sleep(.1)
        left = [t for h, t in found if user.IsWindow(h) and user.IsWindowVisible(h)]
        done = len(found) - len(left)
        return f"Closed {done} window{'s' * (done != 1)}." + (f" Still open, probably asking about unsaved work: {', '.join(left)}" if left else "")

    def volume(a, ctx):
        now, change, by = winaudio.speakers(), a.get("change"), max(1, min(100, a.get("by") or 10)) / 100
        if not now:
            raise RuntimeError("Windows reports no speakers")
        if change in ("mute", "unmute"):
            return "Sound is off." if winaudio.speakers(mute=change == "mute")["muted"] else "Sound is on."
        if "percent" in a:
            level = a["percent"] / 100
        elif change:
            level = now["volume"] + (by if change == "up" else -by)
        else:
            raise ValueError("say up, down, mute, unmute or a percentage")
        return f"Volume is at {round(winaudio.speakers(level, False)['volume'] * 100)}%"

    async def brightness(a, ctx):
        if "percent" not in a and not a.get("change"):
            raise ValueError("say up, down or a percentage")
        by = max(1, min(100, a.get("by") or 20))
        level = max(5, min(100, a["percent"] if "percent" in a else await screen_brightness() + (by if a["change"] == "up" else -by)))
        await powershell("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | Select-Object -First 1) | "
                         "Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{Timeout=1;Brightness=[byte]$a.level} | Out-Null", env_args={"level": str(level)})
        await asyncio.sleep(0.3)
        if abs((now := await screen_brightness()) - level) > 5:
            raise RuntimeError(f"the screen stayed at {now}%")
        return f"Brightness is at {now}%"

    def _mine(handle: int, title: str) -> None:
        """The same windows are out of reach here as for use_laptop: Claude, SHADOW, passwords, security and money."""
        from .hands import closed
        pid = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
        try:
            program = psutil.Process(pid.value).name().lower().removesuffix(".exe")
        except psutil.Error:
            program = "consent"  # an unknown owner is treated like a security window
        if why := closed(program, title):
            raise PermissionError(f"nothing was done: {why}")

    def type_text(a, ctx):
        front = ctypes.windll.user32.GetForegroundWindow()
        title = dict(_windows()).get(front, "")
        if a["window"].lower() not in title.lower():
            raise RuntimeError(f"the active window is '{title}', not '{a['window']}'; nothing was typed")
        _mine(front, title)
        _send_text(a["text"])
        return f"Typed into {title}"

    def click_at(a, ctx):
        front = ctypes.windll.user32.GetForegroundWindow()
        title = dict(_windows()).get(front, "")
        if a["window"].lower() not in title.lower():
            raise RuntimeError(f"the active window is '{title}', not '{a['window']}'; nothing was clicked")
        _mine(front, title)
        ctypes.windll.user32.SetCursorPos(a["x"], a["y"])
        ctypes.windll.user32.mouse_event(2, 0, 0, 0, 0)
        ctypes.windll.user32.mouse_event(4, 0, 0, 0, 0)
        return f"Clicked at {a['x']}, {a['y']} in {title}"

    # -- system and security ----------------------------------------------
    def top_processes(a, ctx):
        rows = [p.info for p in psutil.process_iter(["pid", "name", "memory_info"]) if p.info["memory_info"]]
        rows.sort(key=lambda r: r["memory_info"].rss, reverse=True)
        return [{"pid": r["pid"], "name": r["name"], "ram_mb": r["memory_info"].rss // 2**20} for r in rows[:20]]

    def stop_preview(a):
        process = psutil.Process(a["pid"])
        if process.name().lower() != a["name"].lower():
            raise ValueError("that process number now belongs to another program")
        return f"Stop {process.name()} (process {a['pid']}), using {process.memory_info().rss // 2**20} MB. Unsaved work in it is lost."

    def stop_process(a, ctx):
        stop_preview(a)
        psutil.Process(a["pid"]).terminate()
        return f"Asked {a['name']} to stop."

    async def health_check(a, ctx):
        disks = await powershell("Get-PhysicalDisk | Select-Object FriendlyName,MediaType,HealthStatus | ConvertTo-Json -Compress")
        crashes = await powershell("@(Get-WinEvent -FilterHashtable @{LogName='Application';ProviderName='Application Error';StartTime=(Get-Date).AddDays(-3)} "
                                   "-MaxEvents 10 -ErrorAction SilentlyContinue | ForEach-Object {\"$($_.TimeCreated) $($_.Properties[0].Value)\"}) -join \"`n\"")
        return {**system_snapshot(), "drives": disks, "recent_crashes": crashes or "none in 3 days",
                "temperature": "not exposed by this laptop's Windows drivers without administrator tools"}

    async def startup_entries(a, ctx):
        return await powershell("Get-CimInstance Win32_StartupCommand | Select-Object Name,Command,Location | ConvertTo-Json -Compress")

    async def security_overview(a, ctx):
        return await powershell("$d=Get-MpComputerStatus; $f=Get-NetFirewallProfile | Select-Object Name,Enabled; "
                                "[pscustomobject]@{Antivirus=$d.AntivirusEnabled;RealTime=$d.RealTimeProtectionEnabled;Signatures=\"$($d.AntivirusSignatureLastUpdated)\";"
                                "Firewall=$f;Threats=@(Get-MpThreatDetection -ErrorAction SilentlyContinue | Select-Object -First 5 ThreatID,InitialDetectionTime)} | ConvertTo-Json -Depth 4 -Compress")

    async def scan_file(a, ctx):
        path = guard.check(a["path"])
        with path.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        signature = await powershell("(Get-AuthenticodeSignature -LiteralPath $a.p).Status.ToString()", env_args={"p": str(path)})
        root = Path(os.environ.get("ProgramFiles", "C:\\Program Files")) / "Windows Defender" / "MpCmdRun.exe"
        # -DisableRemediation reports without quarantining: the owner decides.
        code, text = await run_process([str(root), "-Scan", "-ScanType", "3", "-File", str(path), "-DisableRemediation"], timeout=110)
        verdict = {0: "no threat found", 2: "THREAT FOUND or scan problem"}.get(code, f"scan returned {code}")
        return {"file": path.name, "sha256": digest, "signature": signature, "defender": verdict, "detail": text[-600:], "note": "A clean scan is not proof that a file is safe."}

    def connections(a, ctx):
        rows, names = [], {}
        for c in psutil.net_connections("tcp"):
            if c.status == "ESTABLISHED" and c.raddr and not c.raddr.ip.startswith(("127.", "::1")):
                if c.pid not in names:
                    try:
                        names[c.pid] = psutil.Process(c.pid).name()
                    except psutil.Error:
                        names[c.pid] = "unknown"
                rows.append({"program": names[c.pid], "to": f"{c.raddr.ip}:{c.raddr.port}"})
        return rows[:80]

    # -- git and projects --------------------------------------------------
    async def git(path: Path, *args: str, timeout: float = 60) -> str:
        # Repository config can run programs. Hooks and helpers are switched off; a repository that names its own filters is refused.
        safe = ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=NUL", "-c", "log.showSignature=false", "-c", "diff.ignoreSubmodules=all", "-c", "submodule.recurse=false",
                "-c", "safe.bareRepository=explicit", "-c", "protocol.ext.allow=never", "-c", "push.followTags=false", "-C", str(path)]
        code, text = await run_process([*safe, "config", "--list", "--show-scope", "--name-only", "--includes"], timeout=20, limit=1_000_000)
        if code:
            raise RuntimeError(text.strip()[:600])
        for line in text.splitlines():
            scope, _, key = line.partition("\t")
            if scope in ("local", "worktree") and _GIT_RUNS.match(key.lower()):
                raise PermissionError(f"this repository's own settings start a program ({key}), so I did not open it with Git. Check .git/config yourself first.")
        code, text = await run_process([*safe, *args], timeout=timeout)
        if code:
            raise RuntimeError(text.strip()[:600])
        return text

    async def git_status(a, ctx):
        path = guard.check(a["path"])
        return (await git(path, "status", "--short", "--branch", "--ignore-submodules=all")) + "\n" + (await git(path, "log", "--oneline", "-10")) + "\n" + (await git(path, "diff", "--no-ext-diff", "--no-textconv", "--ignore-submodules=all", "--stat"))

    async def git_checkpoint(a, ctx):
        """Save tracked changes to a side reference without touching branch, index or files."""
        path = guard.check(a["path"])
        commit = (await git(path, "stash", "create", "SHADOW checkpoint")).strip()
        if not commit:
            return "Nothing to save: there are no changes to tracked files."
        ref = f"refs/shadow/{int(time.time())}"
        await git(path, "update-ref", ref, commit)
        return f"Checkpoint {ref} saved. New untracked files are not included."

    async def push_plan(path: Path) -> dict:
        """Exactly what a push would send, and where."""
        async def setting(key: str) -> str:
            try:
                return (await git(path, "config", "--get", key)).strip()
            except RuntimeError:  # not set
                return ""
        branch = (await git(path, "symbolic-ref", "--short", "HEAD")).strip()
        upstream, merge = await setting(f"branch.{branch}.remote"), await setting(f"branch.{branch}.merge")
        remote = await setting(f"branch.{branch}.pushRemote") or await setting("remote.pushDefault") or upstream
        if not remote or not merge:
            raise RuntimeError(f"branch {branch} has no remote branch yet; push it once yourself with: git push -u origin {branch}")
        return {"remote": remote, "to": (await git(path, "remote", "get-url", "--push", "--all", "--", remote)).split(), "branch": branch,
                "ref": merge if remote == upstream else f"refs/heads/{branch}", "commit": (await git(path, "rev-parse", "HEAD")).strip()}

    async def git_push_preview(a):
        path = guard.check(a["path"])
        plan = await push_plan(path)
        new = await git(path, "log", "--oneline", plan["commit"], "--not", f"--remotes={plan['remote']}")
        return f"Push branch {plan['branch']} to {plan['ref'].removeprefix('refs/heads/')} at\n" + "\n".join(plan["to"]) + f"\n\nCommits the remote does not have yet:\n{new.strip() or 'none'}"

    async def push_state(a, ctx) -> str:
        return json.dumps(await push_plan(guard.check(a["path"])))

    async def git_push(a, ctx):
        path = guard.check(a["path"])
        if await push_state(a, ctx) != ctx.bound:
            raise RuntimeError("the destination or the commits changed after you were asked, so nothing was pushed")
        plan = json.loads(ctx.bound)
        return await git(path, "push", "--no-recurse-submodules", "--", plan["remote"], f"{plan['commit']}:{plan['ref']}", timeout=100)

    def discover_projects(a, ctx):
        markers = {"package.json": "Node.js", "pyproject.toml": "Python", "requirements.txt": "Python", "pom.xml": "Java", "build.gradle": "Java",
                   "Cargo.toml": "Rust", "go.mod": "Go", "CMakeLists.txt": "C/C++", "pubspec.yaml": "Flutter"}
        found = []
        for here, dirs, files in guard.walk(12):
            tech = sorted({markers[f] for f in files if f in markers} | ({"Jupyter"} if any(f.endswith(".ipynb") for f in files) else set()))
            is_git = (here / ".git").exists()
            if not tech and not is_git:
                continue
            dirs.clear()
            readme = next((here / f for f in files if f.lower().startswith("readme")), None)
            summary = readme.read_text("utf-8", "replace")[:600] if readme else ""
            services.db.run("INSERT INTO projects VALUES(?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET tech=excluded.tech, summary=excluded.summary, scanned=excluded.scanned",
                            str(here), here.name, ", ".join(tech), "", summary, time.time())
            for name in tech:
                services.memory.link("project", here.name, "technology", name, "uses")
            found.append({"name": here.name, "path": str(here), "tech": tech, "git": is_git})
        return found or "No projects found in the authorised folders."

    def self_change_preview(a):
        path = (ROOT / a["path"]).resolve()
        if not path.is_relative_to(ROOT / "shadow") and not path.is_relative_to(ROOT / "tests"):
            raise PermissionError("only SHADOW's source and tests can be proposed for change")
        old = path.read_text("utf-8").splitlines() if path.exists() else []
        return a["explanation"] + "\n\n" + "\n".join(difflib.unified_diff(old, a["content"].splitlines(), "current", "new", lineterm=""))

    async def self_change(a, ctx):
        self_change_preview(a)
        path = (ROOT / a["path"]).resolve()

        async def clean_head() -> str:
            if (await git(ROOT, "status", "--porcelain", "--untracked-files=no")).strip():
                raise RuntimeError("SHADOW's source has unsaved changes; commit them first")
            return (await git(ROOT, "rev-parse", "HEAD")).strip()
        before = await clean_head()
        # The tests run in a separate copy, so a failure, a timeout or a crash leaves SHADOW itself untouched.
        code, text = await self_test(path.relative_to(ROOT), a["content"])
        if code:
            raise RuntimeError(f"tests failed, so nothing was changed (still at {before[:8]}):\n{text[-1500:]}")
        if await clean_head() != before:
            raise RuntimeError("SHADOW's source changed during the tests; nothing was applied")
        services.backups.create()
        old = path.read_bytes() if path.exists() else None
        try:
            path.write_text(a["content"], "utf-8")
            await git(ROOT, "add", "--", str(path))
            await git(ROOT, "commit", "-m", f"Self-change approved by owner: {a['explanation'][:60]}")
        except BaseException:
            here = ["git", "-C", str(ROOT)]
            if subprocess.run([*here, "rev-parse", "HEAD"], capture_output=True, text=True, creationflags=NO_WINDOW).stdout.strip() == before:
                path.write_bytes(old) if old is not None else path.unlink(missing_ok=True)
                subprocess.run([*here, "reset", "-q", "--", str(path)], capture_output=True, creationflags=NO_WINDOW)
            raise
        return f"Applied and tests passed. Previous version: {before[:8]}. Restart SHADOW to use it."

    path = {"path": {**S, "description": "Full Windows path"}}
    return [
        Tool("search_files", "Find files and folders by name in authorised folders", search_files, {"query": S}, ("query",), private=True),
        Tool("list_folder", "List a folder", list_folder, path, ("path",), private=True),
        Tool("read_file", "Read a text file, PDF, Word, Excel or PowerPoint file", read_file, path, ("path",), private=True, untrusted=True, timeout=150),
        Tool("write_file", "Create a file. Replacing one, or creating one that could be run, needs approval", write_file, {**path, "content": S}, ("path", "content"), write_risk, phone_ok=lambda a: not runnable(Path(a["path"])),
             preview=write_preview, verify=lambda a, r: guard.check(a["path"]).read_text("utf-8").replace("\r\n", "\n") == a["content"].replace("\r\n", "\n"),
             consequence="An existing file is replaced; its old version is kept as a checkpoint."),
        Tool("move_file", "Move or rename a file or folder", move_file, {**path, "to": S}, ("path", "to"), Risk.ASK, verify=lambda a, r: Path(a["to"]).exists()),
        Tool("delete_file", "Move a file or folder to the Recycle Bin", delete_file, path, ("path",), Risk.ASK, sensitive=True,
             verify=lambda a, r: not Path(a["path"]).exists(), consequence="It can be restored from the Recycle Bin until that is emptied."),
        Tool("find_duplicates", "Find identical large files", find_duplicates, private=True),
        Tool("run_command", "Run a PowerShell command in a project folder", run_command, {"folder": S, "command": S}, ("folder", "command"), command_risk, preview=command_preview,
             untrusted=True, private=True, grantable=True, state=lambda a: project_state(guard.check(a["folder"])), sensitive=True, timeout=300, consequence="Runs with your Windows permissions; it is not sandboxed."),
        Tool("open_website", "Open a website for the owner in their own browser on the laptop, such as https://www.youtube.com/results?search_query=lofi", open_website, {"url": S, "profile": {**S, "description": "only if they named a browser profile"}}, ("url",), website_risk, needs_ctx=True, taint_safe=True, preview=lambda a, ctx: f"Open {website(a)}"),
        Tool("open_app", "Open an installed application by name; for Chrome, Edge or Brave optionally with one of the owner's browser profiles", open_app, {"name": S, "profile": S}, ("name",), Risk.LOW, taint_safe=True),
        Tool("open_folder", "Open a folder on the laptop's screen in File Explorer and count what is in it; takes a full path or desktop, documents, downloads, pictures, movies, music", open_folder, path, ("path",), Risk.LOW, taint_safe=True),
        Tool("allow_folder", "Let SHADOW use one more folder; full path or a name such as movies", allow_folder, path, ("path",), Risk.ASK, sensitive=True, always_pin=True,
             preview=lambda a: f"Allow SHADOW to see, change and send files in\n{allow_target(a)}\nand all folders inside it."),
        Tool("open_project", "Open a project folder in VS Code", open_project, path, ("path",), Risk.LOW),
        Tool("list_windows", "List open window titles", lambda a, c: [t for _, t in _windows()], private=True, untrusted=True),
        Tool("close_window", "Close a program or window on the laptop, such as chrome (all its windows and tabs), or with only_tab just the tab in front of a browser", close_window, {"name": S, "only_tab": {"type": "boolean"}}, ("name",), Risk.LOW, taint_safe=True),
        Tool("resize_window", "Minimize, maximize or restore a window; title all means every window", resize_window, {"title": {**S, "description": "part of its title, such as Claude or Chrome"}, "to": {**S, "enum": ["minimize", "maximize", "restore"]}}, ("title", "to"), Risk.LOW, taint_safe=True),
        Tool("focus_window", "Bring a window to the front", focus_window, {"title": S}, ("title",), Risk.LOW, taint_safe=True),
        Tool("volume", "Change the volume: up or down (by, in percent), mute, unmute, or an exact percent", volume, {"change": {**S, "enum": ["up", "down", "mute", "unmute"]}, "percent": I, "by": I}, (), Risk.LOW, taint_safe=True),
        Tool("brightness", "Screen brightness: up or down (by, in percent), or an exact percent", brightness, {"change": {**S, "enum": ["up", "down"]}, "percent": I, "by": I}, (), Risk.LOW, taint_safe=True),
        Tool("type_text", "Type into the active window", type_text, {"window": S, "text": S}, ("window", "text"), Risk.ASK, sensitive=True),
        Tool("click_at", "Click at a screen position in the active window", click_at, {"window": S, "x": I, "y": I}, ("window", "x", "y"), Risk.ASK, sensitive=True),
        Tool("system_status", "CPU, memory, disk, battery and network", lambda a, c: system_snapshot()),
        Tool("health_check", "Drive health and recent application crashes", health_check),
        Tool("top_processes", "Programs using the most memory", top_processes),
        Tool("stop_process", "Stop a running program", stop_process, {"pid": I, "name": S}, ("pid", "name"), Risk.ASK, preview=stop_preview, sensitive=True),
        Tool("startup_entries", "Programs that start with Windows", startup_entries),
        Tool("security_overview", "Defender, firewall and recent detections", security_overview),
        Tool("scan_file", "Check a file with Microsoft Defender, its signature and hash", scan_file, path, ("path",)),
        Tool("network_connections", "Programs with open internet connections", connections, private=True),
        Tool("git_status", "Branch, recent commits and changes of a repository", git_status, path, ("path",), private=True, untrusted=True),
        Tool("git_checkpoint", "Save a recoverable snapshot of tracked changes", git_checkpoint, path, ("path",), Risk.LOW, taint_safe=True),
        Tool("git_push", "Push commits to the remote", git_push, path, ("path",), Risk.ASK, preview=git_push_preview, snapshot=push_state, sensitive=True),
        Tool("discover_projects", "Find projects in authorised folders (read-only)", discover_projects, private=True, untrusted=True),
        Tool("propose_self_change", "Propose a change to SHADOW's own source code", self_change, {"path": S, "content": S, "explanation": S},
             ("path", "content", "explanation"), Risk.ASK, preview=self_change_preview, local_only=True, timeout=330,
             consequence="All tests run on a separate copy first. Only if they pass, a backup is made and the change is applied."),
    ]


async def self_test(changed: Path, content: str) -> tuple[int, str]:
    """Run all tests on a temporary copy of the source that has the change."""
    copy = Path(tempfile.mkdtemp(prefix="shadow-self-test-"))
    try:
        for name in ("shadow", "tests"):
            await asyncio.to_thread(shutil.copytree, ROOT / name, copy / name, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(ROOT / "check.py", copy)
        (copy / changed).parent.mkdir(parents=True, exist_ok=True)
        (copy / changed).write_text(content, "utf-8")
        return await run_process([str(ROOT / ".venv/Scripts/python.exe"), "check.py"], cwd=str(copy), timeout=270,
                                 extra={"SHADOW_MODELS": str(ROOT / "runtime/models"), "PYTHONDONTWRITEBYTECODE": "1"})
    finally:
        for _ in range(10):  # a program that was just stopped can hold its folder for a moment
            await asyncio.to_thread(shutil.rmtree, copy, True)
            if not copy.exists():
                break
            await asyncio.sleep(.5)


def _send_text(text: str) -> None:
    class Key(ctypes.Structure):
        _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

    class Union(ctypes.Union):
        _fields_ = [("key", Key), ("pad", ctypes.c_byte * 32)]

    class Input(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", Union)]
    raw = text.encode("utf-16-le")
    units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
    events = (Input * (2 * len(units)))()
    for index, unit in enumerate(units):
        for offset, flags in ((0, 4), (1, 6)):
            events[2 * index + offset] = Input(1, Union(key=Key(0, unit, flags, 0, 0)))
    sent = ctypes.windll.user32.SendInput(len(events), events, ctypes.sizeof(Input))
    if sent != len(events):
        raise OSError("Windows blocked the keyboard input")
