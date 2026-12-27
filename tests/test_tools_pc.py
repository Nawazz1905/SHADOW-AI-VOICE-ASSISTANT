import asyncio
import os
import subprocess
from types import SimpleNamespace

import pytest

from shadow import tools_pc, tools_web
from shadow.actions import Context
from shadow.config import ROOT
from shadow.memory import Memory


@pytest.fixture
def pc(env):
    folder = env.tmp / "work"
    folder.mkdir()
    env.settings.set("authorised_folders", [str(folder)])
    env.memory = Memory(env.db)
    env.engine.register(*tools_pc.build(env))
    env.engine.allow("a", set(env.engine.tools))
    env.folder = folder
    env.call = lambda name, **kw: asyncio.run(env.engine.request(name, kw, Context("a")))
    env.ok = lambda o: asyncio.run(env.engine.approve_and_run(o.action_id, "owner", "desktop", env.engine.get(o.action_id)["args_hash"]))
    return env


def test_new_file_runs_overwrite_asks_and_keeps_old(pc):
    f = pc.folder / "a.txt"
    assert pc.call("write_file", path=str(f), content="one").status == "done"
    out = pc.call("write_file", path=str(f), content="two")
    assert out.status == "waiting" and f.read_text() == "one" and "-one" in pc.engine.get(out.action_id)["preview"]
    assert "verified" in pc.ok(out).text and f.read_text() == "two"
    saved = list((pc.tmp / "data/file-checkpoints").iterdir())
    assert saved[0].read_text() == "one"


def test_paths_outside_scope_are_denied(pc):
    outside = pc.tmp / "outside.txt"
    outside.write_text("x")
    (pc.folder / ".env").write_text("x")
    for path in (str(outside), str(pc.folder / "../outside.txt"), str(pc.folder / ".env"), "C:\\Windows\\win.ini", "\\\\server\\share\\x", "relative.txt", str(pc.folder / "a.txt:stream")):
        assert pc.call("read_file", path=path).status in ("failed", "denied"), path
        assert pc.call("write_file", path=path, content="y").status == "denied", path
    assert outside.read_text() == "x"


def test_junction_escape_is_denied(pc):
    target = pc.tmp / "secret"
    target.mkdir()
    (target / "s.txt").write_text("hidden")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(pc.folder / "link"), str(target)], check=True, capture_output=True)
    assert pc.call("read_file", path=str(pc.folder / "link" / "s.txt")).status == "failed"


def test_own_source_is_off_limits(pc):
    pc.settings.set("authorised_folders", [str(ROOT)])
    assert pc.call("write_file", path=str(ROOT / "shadow/new.py"), content="x").status == "denied"
    pc.settings.set("authorised_folders", [str(pc.folder)])
    assert pc.call("run_command", folder=str(pc.folder), command=f"del {ROOT}\\shadow\\db.py").status == "denied"
    out = pc.call("propose_self_change", path="shadow/x.py", content="x=1", explanation="test")
    assert out.status == "waiting" and pc.engine.get(out.action_id)["local_only"] == 1
    assert pc.call("propose_self_change", path="data/x.py", content="x", explanation="t").status == "denied"


def test_command_needs_approval_then_really_runs(pc, monkeypatch):
    monkeypatch.setenv("MY_API_KEY", "leakme")
    out = pc.call("run_command", folder=str(pc.folder), command="'done' | Out-File r.txt; \"key=$env:MY_API_KEY.\"")
    assert out.status == "waiting" and not (pc.folder / "r.txt").exists()
    result = pc.ok(out)
    assert (pc.folder / "r.txt").exists() and "leakme" not in result.text and "exit code 0" in result.text


def test_delete_goes_to_recycle_bin_after_approval(pc):
    f = pc.folder / "shadow-test-delete.txt"
    f.write_text("x")
    out = pc.call("delete_file", path=str(f))
    assert out.status == "waiting" and f.exists()
    assert pc.ok(out).status == "done" and not f.exists()


def test_project_discovery_and_git_checkpoint(pc):
    p = pc.folder / "demo"
    p.mkdir()
    run = lambda *a: subprocess.run(["git", "-C", str(p), "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True, capture_output=True, text=True).stdout
    run("init", "-q")
    (p / "package.json").write_text("{}")
    run("add", ".")
    run("commit", "-qm", "first")
    (p / "package.json").write_text('{"a":1}')
    before = run("status", "--porcelain")
    assert "Node.js" in pc.call("discover_projects").text
    assert "refs/shadow/" in pc.call("git_checkpoint", path=str(p)).text
    assert run("status", "--porcelain") == before
    assert "first" in pc.call("git_status", path=str(p)).text


def test_system_reads(pc):
    assert "ram_free_mb" in pc.call("system_status").text
    assert pc.call("top_processes").status == "done"
    assert pc.call("list_windows").status == "done"


def test_link_warnings():
    assert tools_web.url_risks("http://paypal.com.secure-login.xyz/a")
    assert tools_web.url_risks("https://www.google.com/search") == []
