"""The real program in a real process: start, crash, restart, recover, single copy, stop."""
import json
import os
import sqlite3
import subprocess
import sys
import time

import psutil

from shadow.config import ROOT


def start(env_vars):
    began = time.monotonic()
    process = subprocess.Popen([sys.executable, "-m", "shadow", "run", "--no-widget"], cwd=ROOT, env=env_vars, creationflags=subprocess.CREATE_NO_WINDOW)
    return process, began


def wait_for(check, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.1)
    return False


def test_crash_and_recovery(tmp_path, request):
    (tmp_path / "settings.json").write_text(json.dumps({"port": 18799, "limits": {"max_tasks": 2, "min_free_mb": 1, "resume_free_mb": 2}}))
    env_vars = {**os.environ, "SHADOW_DATA": str(tmp_path), "SHADOW_NO_WINDOW": "1"}
    query = lambda sql: sqlite3.connect(tmp_path / "shadow.db", timeout=5).execute(sql).fetchall()
    process, began = start(env_vars)
    assert wait_for(lambda: (tmp_path / "ipc.json").exists())
    assert wait_for(lambda: query("SELECT 1 FROM audit WHERE event='started'"))
    print(f"ready in {time.monotonic() - began:.1f} s")
    second, _ = start(env_vars)
    assert second.wait(20) == 0 and process.poll() is None  # only one copy runs

    now = time.time()
    db = sqlite3.connect(tmp_path / "shadow.db", timeout=5)
    db.execute("INSERT INTO tasks(id,title,agent,status,created,updated) VALUES('tsk_x','Half done','coding','running',?,?)", (now, now))
    db.execute("INSERT INTO actions(id,idem_key,agent,tool,args,args_hash,description,risk,status,created) VALUES('act_x','k','email','email_send','{}','h','Send an email','ask','executing',?)", (now,))
    db.commit()
    db.close()
    for child in psutil.Process(process.pid).children(recursive=True):
        child.kill()
    process.kill()
    process.wait(10)

    process, _ = start(env_vars)
    request.addfinalizer(lambda: subprocess.run([sys.executable, "-m", "shadow", "stop"], cwd=ROOT, env=env_vars) if process.poll() is None else None)  # also when a check below fails
    assert wait_for(lambda: len(query("SELECT 1 FROM audit WHERE event='started'")) == 2)
    assert query("SELECT status FROM actions WHERE id='act_x'") == [("uncertain",)]
    assert wait_for(lambda: query("SELECT status,attempts FROM tasks WHERE id='tsk_x'") == [("waiting_provider", 1)])  # resumed; no AI key here
    assert any("I will not repeat them: Send an email" in text for text, in query("SELECT content FROM messages"))  # a report due at this hour may come first
    subprocess.run([sys.executable, "-m", "shadow", "stop"], cwd=ROOT, env=env_vars, check=True)
    assert process.wait(20) == 0 and query("SELECT event FROM audit ORDER BY seq DESC LIMIT 1") == [("stopped",)]
