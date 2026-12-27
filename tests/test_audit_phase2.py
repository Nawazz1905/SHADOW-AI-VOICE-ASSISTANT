"""One test for each medium and low finding of the v0.1.0 audit."""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import aiohttp
import pytest

from shadow import tools_pc
from shadow.actions import Context, Risk, Tool
from shadow.backup import Backups
from shadow.config import ROOT, data_dir
from shadow.gateway import Gateway, NoProvider
from shadow.memory import Memory
from shadow.security import redact
from shadow.server import Server
from shadow.vault import Vault
from shadow.voice import Voice
from test_audit_fixes import ask, make, serve  # noqa: F401
from test_core import Bot, call, drain, msg, press

SECRET = "zebra-quartz-0451"


def approve(core, out):
    return asyncio.run(core.approve(out.action_id, "desktop", core.engine.get(out.action_id)["args_hash"]))


# -- M3 ----------------------------------------------------------------------
@pytest.mark.parametrize("name", [".git-credentials", "token.json", "passwords.txt", "my passwords 2026.xlsx", ".npmrc", ".pypirc", "client_secret_123.json", "wallet.dat", "recovery-codes.txt", "api_keys.txt", "work.ppk"])
def test_m3_more_credential_files_are_closed(make, name):
    core = make()
    (core.folder / name).write_text(SECRET)
    out = ask(core, "read_file", path=str(core.folder / name))
    assert out.status == "failed" and SECRET not in out.text
    assert name not in ask(core, "search_files", query=name[:6]).text


def test_m3_ordinary_files_stay_open_and_git_config_is_closed(make):
    core = make()
    for name in ("passwords.py", "tokenizer.json", "design-tokens.json", "secretary.txt", "notes.md", "monkey.txt"):
        (core.folder / name).write_text("ok")
        assert ask(core, "read_file", path=str(core.folder / name)).status == "done", name
    (core.folder / ".git").mkdir()
    (core.folder / ".git/config").write_text(f"url = https://me:{SECRET}@example.com")
    assert ask(core, "read_file", path=str(core.folder / ".git/config")).status == "failed"


def test_m3_folders_that_are_too_wide_are_refused(make):
    core = make()
    core.auth.set_pin("482913")
    home = Path.home()

    async def s(server, api):
        for bad in ("C:\\", str(home.parent), str(home), str(home.parent / "Public"), str(ROOT.parent), str(ROOT), str(home / "AppData/Local"), "C:\\Windows", "C:\\Program Files", "C:\\ProgramData"):
            assert not (await api("folder", path=bad, pin="482913"))["ok"], bad
    serve(core, s)
    assert tools_pc.folder_problem(ROOT / "docs") and not any(tools_pc.folder_problem(p) for p in (home / "Documents", home / "Downloads") if p.is_dir())


# -- M4 ----------------------------------------------------------------------
def test_m4_the_whole_change_is_shown(make):
    core, text = make(), "\n".join(f"line {n}" for n in range(3000)) + "\nLAST LINE"
    new = ask(core, "write_file", path=str(core.folder / "run.py"), content=text)
    assert "LAST LINE" in core.engine.get(new.action_id)["preview"]
    (core.folder / "a.txt").write_text("old")
    old = ask(core, "write_file", path=str(core.folder / "a.txt"), content=text)
    assert "LAST LINE" in core.engine.get(old.action_id)["preview"]


# -- M5 ----------------------------------------------------------------------
def test_m5_nothing_is_deleted_that_the_bin_cannot_hold(make, monkeypatch):
    core, path = make(), None
    path = core.folder / "big.txt"
    path.write_text("x" * 2000)
    values = {"MaxCapacity": 0, "NukeOnDelete": 0}
    monkeypatch.setattr(tools_pc, "winreg", SimpleNamespace(HKEY_CURRENT_USER=0, OpenKey=lambda *a: __import__("contextlib").nullcontext(0), QueryValueEx=lambda k, n: (values[n], 4)), raising=False)
    monkeypatch.setattr(tools_pc.ctypes.windll.shell32, "SHFileOperationW", lambda op: path.unlink() or 0)  # would delete for good
    for values_now in ({"MaxCapacity": 0, "NukeOnDelete": 0}, {"MaxCapacity": 500, "NukeOnDelete": 1}):
        values.update(values_now)
        out = approve(core, asyncio.run(_direct(core, "delete_file", path=str(path))))
        assert out.status == "failed" and "permanently" in out.text and path.exists()


async def _direct(core, tool, **args):
    core.engine.agent_tools["coding"].add(tool)
    return await core.engine.request(tool, args, Context("coding"))


# -- M6 ----------------------------------------------------------------------
def test_m6_wiping_credentials_also_ends_google_access(make, monkeypatch):
    core, revoked = make(), []
    core.gateway = Gateway(core.db, core.settings, core.vault, core.audit)
    google = core.google
    core.vault.set("google.client", json.dumps({"id": "x", "secret": "y"}))
    core.vault.set("gmail.refresh", "refresh-1")
    google._access["gmail"] = ("live-token", time.time() + 3000)
    core.auth.set_pin("482913")

    async def revoke(token):
        revoked.append(token)
        return len(revoked) > 1
    monkeypatch.setattr(google, "_revoke", revoke, raising=False)

    async def s(server, api):
        assert "myaccount.google.com" in (await api("wipe_credentials", pin="482913"))["data"]  # Google did not confirm, so it says so
        with pytest.raises(ConnectionError):
            await google.token("gmail")
        assert revoked == ["refresh-1"] and core.vault.names() == []
        # A renewal that was already under way must not bring access back.
        core.vault.set("gmail.refresh", "refresh-2")

        async def slow(form):
            await api("wipe_credentials", pin="482913")
            return {"access_token": "late", "expires_in": 3000}
        monkeypatch.setattr(google, "_token", slow)
        with pytest.raises(ConnectionError):
            await google.token("gmail")
        assert not google._access
    serve(core, s)


# -- M7 ----------------------------------------------------------------------
def on_disk(word=SECRET):
    """Which data files hold this text?"""
    return sorted(p.relative_to(data_dir()).as_posix() for p in data_dir().rglob("*") if p.is_file() and word.encode() in p.read_bytes())


def test_m7_a_forgotten_memory_is_gone_from_the_file(make):
    core = make()
    for n in range(50):
        core.memory.remember(f"filler {n}", f"words {n} " * 30)
    out = asyncio.run(core.engine.request("remember", {"title": "Locker", "content": f"the locker is {SECRET}"}, Context("core")))
    assert out.status == "done" and on_disk()
    core.memory.forget(next(m["id"] for m in core.memory.list() if m["title"] == "Locker"))
    assert on_disk() == [] and core.memory.search("zebra") == [] and len(core.memory.list()) == 50


def test_m7_conversations_can_be_deleted_and_chat_goes_on(make):
    core = make("It is noted.", "Hello again.", "Third.")
    asyncio.run(core.handle(f"my locker is {SECRET}"))
    asyncio.run(core.handle("new topic"))
    done = core.tasks.create(f"check {SECRET}", "coding", status="done")
    core.tasks.step(done, "coding", "model", SECRET)
    own = core.tasks.create("buy milk", "owner", status="paused")
    core.memory.remember("Keep", "this memory")
    assert core.memory.erase_history() == 4
    assert on_disk() == [] and core.tasks.get(own) and not core.tasks.get(done) and core.memory.list()
    asyncio.run(core.handle("hello"))
    asyncio.run(core.handle("and now?"))
    assert "Hello again." in json.dumps(core.gateway.seen[-1].messages)  # new messages are still remembered


def test_m7_retention_runs_daily_and_only_when_chosen(make, monkeypatch):
    core = make()

    async def online():
        return True
    core._reachable = online
    monkeypatch.setattr(core, "_watch_health", lambda: asyncio.sleep(0))
    core.db.run("INSERT INTO messages(ts,channel,principal,role,content) VALUES(?,'desktop','owner','user','old one')", time.time() - 40 * 86400)
    core.memory.add_message("desktop", "owner", "user", "new one")
    kept = lambda: [m["content"] for m in core.memory.history("owner") if m["channel"] == "desktop"]
    asyncio.run(core.tick())
    assert kept() == ["old one", "new one"]
    core.settings.set("retention_days", 30)
    core.db.kv_set("last_backup", "")
    asyncio.run(core.tick())
    assert kept() == ["new one"]


def test_m7_old_copies_can_be_replaced_by_one_fresh_backup(env):
    m, b = Memory(env.db), Backups(env.db, env.settings.path)
    mid = m.remember("Locker", SECRET)
    b.create(__import__("datetime").datetime(2026, 1, 1))
    m.forget(mid)
    (data_dir() / "pre-migration-v1-1.db").write_text(SECRET)
    (data_dir() / "before-restore-x").mkdir()
    (data_dir() / "before-restore-x/shadow.db").write_text(SECRET)
    (data_dir() / "keep.txt").write_text("mine")
    assert b.purge() == 3 and on_disk() == [] and len(b.list()) == 1 and b.validate(b.list()[0]) is None and (data_dir() / "keep.txt").exists()


# -- M8, and the check of commands ---------------------------------------------
@pytest.fixture
def clone(make, monkeypatch):
    """A small stand-in for SHADOW's own repository."""
    core = make()
    root = core.folder.parent / "own"
    (root / "shadow").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "check.py").write_text("import sys, pathlib, time\nt = pathlib.Path('shadow/x.py').read_text()\ntime.sleep(60 if 'slow' in t else 0)\nsys.exit('bad' in t)\n")
    (root / "shadow/x.py").write_text("a = 1\n")
    (root / ".venv/Scripts").mkdir(parents=True)
    (root / ".gitignore").write_text(".venv\n")
    core.git = lambda *a: subprocess.run(["git", "-C", str(root), *a], check=True, capture_output=True, text=True).stdout.strip()
    core.git("init", "-q")
    core.git("config", "user.name", "t")
    core.git("config", "user.email", "t@example.com")
    core.git("add", ".")
    core.git("commit", "-qm", "x")
    monkeypatch.setattr(tools_pc, "ROOT", root)
    real = tools_pc.run_process

    async def run(args, *a, **k):
        if "python.exe" in args[0]:
            k["timeout"] = 3
            args = [sys.executable, *args[1:]] if args[1] == "check.py" else [sys.executable, "check.py"]
        return await real(args, *a, **k)
    monkeypatch.setattr(tools_pc, "run_process", run)
    core.root = root
    return core


def test_m8_a_change_is_applied_only_after_its_tests_pass(clone):
    copies = lambda: set(Path(tempfile.gettempdir()).glob("shadow-self-test-*"))
    others = copies()
    core, file, before = clone, clone.root / "shadow/x.py", clone.git("rev-parse", "HEAD")
    for text in ("bad", "slow"):
        out = approve(core, asyncio.run(_direct(core, "propose_self_change", path="shadow/x.py", content=text, explanation="t")))
        assert out.status in ("failed", "uncertain") and file.read_text() == "a = 1\n" and core.git("status", "--porcelain") == "", text
        assert core.git("rev-parse", "HEAD") == before
    out = approve(core, asyncio.run(_direct(core, "propose_self_change", path="shadow/x.py", content="a = 2\n", explanation="t")))
    assert out.status == "done" and file.read_text() == "a = 2\n" and core.git("status", "--porcelain") == "" and core.git("rev-parse", "HEAD") != before
    assert copies() <= others


@pytest.mark.parametrize("command", ["del {root}\\shadow\\db.py", "del {slash}/shadow/db.py", "del '{quoted}'", "del ..\\own\\shadow\\x.py", "cd ..; cd own"])
def test_low_commands_naming_shadow_are_refused(clone, command):
    root = str(clone.root)
    command = command.format(root=root, slash=root.replace("\\", "/"), quoted=root[:-2] + "`" + root[-2:])
    out = ask(clone, "run_command", folder=str(clone.folder), command=command)
    if command.startswith("cd"):  # built up step by step: not detectable, so the owner's approval is what protects
        assert out.status == "waiting"
    else:
        assert out.status == "denied", command


def test_low_hidden_commands_carry_a_warning(make):
    core = make()
    preview = lambda c: core.engine.get(ask(core, "run_command", folder=str(core.folder), command=c).action_id)["preview"]
    assert "WARNING" in preview("powershell -enc SQBFAFgAIAAoAE4AZQB3AC0A") and "WARNING" in preview("iex $x")
    assert "WARNING" not in preview("npm run build") and "npm run build" in preview("npm run build ")


# -- M9 ----------------------------------------------------------------------
def test_m9_telegram_gets_no_details_unless_asked(make):
    core = make()
    bot = Bot(core)
    core.db.run("INSERT INTO devices VALUES('tg:7','telegram','O',0,NULL)")
    core.vault.set("telegram.bot", "1:x")

    async def go():
        await core.notify(f"Done: {SECRET}", tainted=True, brief="A task is done.")
        await core.notify("Battery is low.", True, brief=core.PLAIN)
        out = await core.engine.request("run_command", {"folder": str(core.folder), "command": f"echo {SECRET}"}, Context("coding"), reason=SECRET)
        await asyncio.gather(*core._jobs)
        await bot.flush(True)  # notices that can wait are collected
        assert SECRET not in json.dumps(bot.out, default=str) and any("Battery is low." in t for t in bot.said()) and any("A task is done." in t for t in bot.said())
        row = core.engine.get(out.action_id)
        await bot.on_update(press(f"see:{row['id']}:{row['args_hash'][:24]}"))
        assert SECRET in bot.said()[-1] and "Approve" in json.dumps(bot.out[-1], default=str)
        mid = core.db.one("SELECT id FROM messages WHERE content LIKE 'Done:%'")["id"]
        await bot.on_update(press(f"msg:{mid}"))
        assert SECRET in bot.said()[-1]
        core.memory.add_message("desktop", "owner", "user", "typed at the laptop")
        await bot.on_update(press(f"msg:{core.db.one('SELECT max(id) AS id FROM messages')['id']}"))
        assert "no longer exists" in bot.said()[-1]  # only notifications can be fetched this way
    asyncio.run(go())


def test_m9_full_details_need_the_pin(make):
    core = make()
    core.auth.set_pin("482913")

    async def s(server, api):
        assert (await api("telegram_details", on=True))["need_pin"] and not core.settings.get("telegram_details")
        assert (await api("telegram_details", on=True, pin="482913"))["ok"] and core.settings.get("telegram_details")
    serve(core, s)


# -- M10 ---------------------------------------------------------------------
@pytest.mark.parametrize("text,secret", [
    ("the wifi password is Tiger#22 ok?", "Tiger#22"), ("my password is sunshine", "sunshine"), ("My Gmail password is sunshine.", "sunshine"), ("passcode for the office: 44821", "44821"),
    ("pwd=abc123", "abc123"), ("PIN is 4821", "4821"), ("cvv: 123", "123"), ("your verification code is 662190", "662190"),
    ("card 4111 1111 1111 1111 exp 12/29", "4111 1111 1111 1111"), ("5500-0000-0000-0004", "5500-0000-0000-0004"), ("amex 378282246310005", "378282246310005"),
    ("GOCSPX-abcdefghijklmnopqrstuvwx", "GOCSPX-abc"), ("postgres://me:hunter22@db.example/x", "hunter22")])
def test_m10_more_secrets_are_removed(text, secret):
    assert secret not in redact(text) and "[REDACTED:" in redact(text) and redact(redact(text)) == redact(text)


@pytest.mark.parametrize("text", ["your password is required", "my password is not working", "the password was changed yesterday", "order 4111111111111112 shipped", "call +91 98765 43210", "time 1797928357123",
                                  "https://example.com:8080/a@b", "pinned items: 4 of 10", "the code is 40 lines long", "sensor 3.141592653589793"])
def test_m10_ordinary_text_is_left_alone(text):
    assert redact(text) == text


def test_m10_earlier_tool_calls_are_cleaned_too():
    out, _, hidden = Gateway._prepare([call("remember", content='my password is "Tiger#22"')], "groq")
    assert "Tiger#22" not in json.dumps(out) and hidden == 1 and json.loads(out[0]["tool_calls"][0]["function"]["arguments"])


# -- low ---------------------------------------------------------------------
def test_low_bad_provider_values_are_refused_and_ignored(env):
    g = Gateway(env.db, env.settings, Vault(), env.audit)
    for bad in ({"priority": "high"}, {"daily_cap": None}, {"daily_cap": -1}, {"allow_private": "yes"}, {"priority": True}):
        with pytest.raises(ValueError):
            g.configure("groq", **bad)
    env.settings.set("providers.groq", {"priority": "high", "daily_cap": None, "enabled": True})  # saved by an older version
    assert g.conf("groq")["daily_cap"] == 1000 and g.conf("groq")["enabled"]
    g._vault.set("provider.groq", "k" * 20)
    with pytest.raises(NoProvider):
        g._candidates("models", False)
    g.status()


@pytest.mark.parametrize("listing,usable", [
    ({"data": [{"id": "a:free", "pricing": {"prompt": "N/A"}}, {"id": "b:free", "pricing": {"prompt": "0", "completion": "0.0"}}, {"id": "c:free", "pricing": {"prompt": "0", "tiers": [{"x": 1}]}}, {"id": "d:free", "pricing": {"prompt": "nan"}}, {"pricing": {}}, None]}, ["b:free"]),
    ({"data": None}, []), ([1], [])])
def test_low_odd_model_lists_do_not_crash(env, listing, usable):
    g = Gateway(env.db, env.settings, Vault(), env.audit)

    async def answer(*a, **k):
        return listing
    g._call = answer
    assert asyncio.run(g._models("openrouter")) == usable


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_low_two_tasks_waiting_for_one_approval_both_go_on(make, decision):
    core = make(call("ship"), call("ship"), "first told", "OK", "second told", "OK")
    ran = []
    core.engine.register(Tool("ship", "Ship it", lambda a, c: ran.append(1) or "shipped", {}, risk=Risk.ASK, once=True))
    core.engine.agent_tools["coding"].add("ship")

    async def go():
        ids = [core.tasks.create(t, "coding") for t in ("one", "two")]
        await drain(core)
        assert {core.tasks.get(i)["status"] for i in ids} == {"waiting_approval"}
        [row] = core.engine.pending()
        if decision == "approve":
            await core.approve(row["id"], "desktop", row["args_hash"])
        else:
            core.engine.reject(row["id"], "owner", "desktop")
        await drain(core)
        assert [core.tasks.get(i)["status"] for i in ids] == ["done", "done"]
        assert len(ran) == (decision == "approve") and core.engine.pending() == []
        assert ("shipped" if decision == "approve" else "rejected") in json.dumps(core.gateway.seen[-2].messages)
    asyncio.run(go())


def test_low_git_push_shows_and_keeps_its_destination(make):
    core = make()
    repo, good, bad = core.folder / "repo", core.folder.parent / "good.git", core.folder.parent / "bad.git"
    for path in (good, bad):
        subprocess.run(["git", "init", "-q", "--bare", str(path)], check=True)
    repo.mkdir()
    git = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True, capture_output=True, text=True).stdout.strip()
    heads = lambda path: subprocess.run(["git", "-C", str(path), "log", "--all", "--oneline"], capture_output=True, text=True).stdout
    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "first")
    git("remote", "add", "origin", good.as_uri())
    git("push", "-q", "-u", "origin", "main")
    git("commit", "-q", "--allow-empty", "-m", "second")
    out = ask(core, "git_push", path=str(repo))
    shown = core.engine.get(out.action_id)["preview"]
    assert good.as_uri() in shown and "main" in shown and "second" in shown and "first" not in shown
    git("remote", "set-url", "--push", "origin", bad.as_uri())
    assert approve(core, out).status == "failed" and heads(bad) == ""
    git("remote", "set-url", "--push", "origin", good.as_uri())
    assert approve(core, ask(core, "git_push", path=str(repo))).status == "done" and "second" in heads(good)


def test_low_malformed_requests_are_refused_cleanly(make):
    core = make()
    core.auth.set_pin("482913")

    async def go():
        core.settings.set("port", 18767)
        core.loop, core.voice = asyncio.get_running_loop(), Voice(core)
        server = Server(core, SimpleNamespace(state="", name=""), core.voice)
        runner, url = await server.serve(), "http://127.0.0.1:18767"
        async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as web:
            await web.get(server.login_url())
            for data in (b"", b"{", b"[]", b"null", b'{"cmd": 5}', b"\xff\xfe", b"{}", b"[" * 5000):
                for path, head in (("/api", {"Origin": url}), ("/ipc", {"X-Shadow": server.ipc})):
                    assert (await web.post(url + path, data=data, headers=head)).status == 400, (path, data[:9])
            for body in ({"cmd": "approve"}, {"cmd": "approve", "id": [1], "hash": 2}, {"cmd": "task_steps", "id": {"a": 1}}, {"cmd": "memory_save", "title": 5, "content": None}, {"cmd": "routine", "agent": []}, {"cmd": "folder", "path": 7, "remove": 1}):
                r = await web.post(url + "/api", json=body, headers={"Origin": url})
                assert r.status == 200 and (await r.json())["ok"] is False, body
            assert (await web.post(url + "/ipc", json={"cmd": "stop"}, headers={"X-Shadow": "\u00e9"})).status == 403
        # An open HUD window must not hold up the shutdown.
        async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as web:
            await web.get(server.login_url())
            async with web.ws_connect(url + "/ws", headers={"Origin": url}):
                began = time.monotonic()
                await asyncio.wait_for(runner.cleanup(), 20)
                assert time.monotonic() - began < 4
    asyncio.run(go())


def test_low_starting_while_the_old_copy_is_stopping_works(env):
    """Uses the real program: start, stop, and start again at once."""
    folder = env.tmp / "live"
    folder.mkdir()
    (folder / "settings.json").write_text(json.dumps({"port": 18797}))
    variables = {**os.environ, "SHADOW_DATA": str(folder), "SHADOW_NO_WINDOW": "1"}
    run = lambda *a: subprocess.Popen([sys.executable, "-m", "shadow", *a], cwd=ROOT, env=variables, creationflags=subprocess.CREATE_NO_WINDOW)

    def up():
        for _ in range(200):
            if (folder / "ipc.json").exists():
                return True
            time.sleep(0.1)
    first = run("run", "--no-widget")
    assert up()
    time.sleep(1)
    stop, second = run("stop"), None
    try:
        first.wait(15)
        assert stop.wait(15) == 0
        second = run("run", "--no-widget")
        assert up() and second.poll() is None
    finally:
        run("stop").wait(20)
    assert second.wait(20) == 0
