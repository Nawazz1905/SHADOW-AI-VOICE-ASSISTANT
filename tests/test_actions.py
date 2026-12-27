import asyncio
import json
import time

import pytest

from shadow.actions import Context, Denied, Risk, Tool

S = {"type": "string"}


def setup(env, **kw):
    ran = []
    kw = {"risk": Risk.ASK, **kw}
    env.engine.register(Tool("t", "test", lambda a, c: ran.append(a) or "ok", {"x": S}, ("x",), **kw))
    env.engine.allow("a", {"t"})
    return ran


def ask(env, ctx=None, x="1"):
    return asyncio.run(env.engine.request("t", {"x": x}, ctx or Context("a")))


def ok(env, aid, channel="desktop", **kw):
    return asyncio.run(env.engine.approve_and_run(aid, "owner", channel, env.engine.get(aid)["args_hash"], **kw))


def test_ask_waits_then_runs_exactly_once(env):
    ran = setup(env)
    out = ask(env)
    assert out.status == "waiting" and ran == []
    assert ok(env, out.action_id).status == "done" and ran == [{"x": "1"}]
    with pytest.raises(Denied):
        ok(env, out.action_id)
    assert len(ran) == 1


def test_rejection_prevents_execution(env):
    ran = setup(env)
    out = ask(env)
    env.engine.reject(out.action_id, "owner", "telegram")
    with pytest.raises(Denied):
        ok(env, out.action_id)
    assert ran == []


def test_expired_approval_is_refused(env):
    ran = setup(env)
    out = ask(env)
    env.db.run("UPDATE actions SET expires=? WHERE id=?", time.time() - 1, out.action_id)
    with pytest.raises(Denied, match="expired"):
        ok(env, out.action_id)
    assert ran == []


def test_approval_is_bound_to_shown_arguments(env):
    ran = setup(env)
    out = ask(env)
    with pytest.raises(Denied, match="changed"):
        env.engine.approve(out.action_id, "owner", "desktop", "different")
    env.db.run("UPDATE actions SET args=? WHERE id=?", json.dumps({"x": "evil"}), out.action_id)
    assert ok(env, out.action_id).status == "failed" and ran == []


def test_once_blocks_repeat_across_tasks(env):
    ran = setup(env, once=True)
    out = ask(env, Context("a", task_id="1"))
    assert ask(env, Context("a", task_id="2")).action_id == out.action_id
    ok(env, out.action_id)
    assert ask(env, Context("a", task_id="3")).status == "duplicate" and len(ran) == 1


def test_least_privilege_guest_paused_never(env):
    setup(env, risk=Risk.READ)
    assert ask(env, Context("other")).status == "denied"
    assert ask(env, Context("a", principal="guest")).status == "denied"
    env.settings.set("paused_agents", ["a"])
    assert ask(env).status == "denied"
    env.settings.set("paused_agents", [])
    env.engine.tools["t"].risk = Risk.NEVER
    assert ask(env).status == "denied"


def test_arguments_are_validated(env):
    setup(env, risk=Risk.READ)
    for bad in ({}, {"x": 1}, {"x": "a", "y": "b"}, "x"):
        assert asyncio.run(env.engine.request("t", bad, Context("a"))).status == "denied"


def test_lockdown_stops_everything_even_approved_work(env):
    ran = setup(env)
    out = ask(env)
    env.engine.lock("owner")
    with pytest.raises(Denied):
        ok(env, out.action_id)
    assert ask(env).status == "denied" and ran == []
    env.engine.unlock("owner")
    assert ok(env, out.action_id).status == "done"


def test_untrusted_content_raises_the_bar(env):
    setup(env, risk=Risk.LOW)
    assert ask(env).status == "done"
    assert ask(env, Context("a", tainted=True), "2").status == "waiting"


def test_private_plus_untrusted_cannot_leave(env):
    setup(env, risk=Risk.READ, network=True)
    assert ask(env, Context("a", tainted=True)).status == "done"
    assert ask(env, Context("a", tainted=True, private=True)).status == "waiting"


def test_untrusted_output_is_fenced_and_taints(env):
    setup(env, risk=Risk.READ, untrusted=True)
    ctx = Context("a")
    out = ask(env, ctx)
    assert ctx.tainted and out.text.startswith("[UNTRUSTED ")


def test_remote_limits(env):
    setup(env, sensitive=True)
    out = ask(env)
    with pytest.raises(Denied, match="PIN"):
        ok(env, out.action_id, "telegram")
    env.engine.tools["t"].local_only = True
    local = ask(env, Context("a", task_id="z"), "9")
    with pytest.raises(Denied, match="laptop"):
        ok(env, local.action_id, "telegram", verified=True)
    assert ok(env, out.action_id, "telegram", verified=True).status == "done"


def test_grants_cover_only_the_named_action(env):
    setup(env, grantable=True)
    gid = env.engine.grant("a", "t", {"x": "build*"}, "owner")
    assert ask(env, x="build app").status == "done"
    assert ask(env, x="delete app").status == "waiting"
    assert ask(env, Context("a", tainted=True), "build 2").status == "waiting"
    env.engine.revoke(gid, "owner")
    assert ask(env, x="build again").status == "waiting"
    env.engine.tools["t"].grantable = False
    with pytest.raises(Denied):
        env.engine.grant("a", "t", {"x": "*"}, "owner")


def test_youtube_exception_is_limited_to_one_agent(env):
    ran = setup(env, autonomous_agent="youtube")
    env.engine.allow("youtube", {"t"})
    assert ask(env, Context("youtube", tainted=True)).status == "done"
    assert ask(env, Context("a"), "2").status == "waiting" and len(ran) == 1


def test_crash_recovery_never_repeats(env):
    ran = setup(env)
    first, second = ask(env), ask(env, x="2")
    env.db.run("UPDATE actions SET status='executing' WHERE id=?", first.action_id)
    env.engine.approve(second.action_id, "owner", "desktop", env.engine.get(second.action_id)["args_hash"])
    asyncio.run(env.engine.recover())
    assert env.engine.get(first.action_id)["status"] == "uncertain"
    assert env.engine.get(second.action_id)["status"] == "expired" and ran == []


def test_recovery_verifies_completed_action(env):
    setup(env, verify=lambda a, r: True)
    out = ask(env)
    env.db.run("UPDATE actions SET status='executing' WHERE id=?", out.action_id)
    asyncio.run(env.engine.recover())
    assert env.engine.get(out.action_id)["status"] == "done"


def test_timeout_is_uncertain(env):
    async def slow(a, c):
        await asyncio.sleep(5)
    setup(env, risk=Risk.LOW, timeout=0.05)
    env.engine.tools["t"].fn = slow
    assert ask(env).status == "uncertain"


def test_reminder_once(env):
    setup(env)
    out = ask(env)
    assert env.engine.due_reminders() == []
    env.db.run("UPDATE actions SET created=created-1200 WHERE id=?", out.action_id)
    assert len(env.engine.due_reminders()) == 1 and env.engine.due_reminders() == []


def test_audit_detects_tampering(env):
    setup(env)
    ask(env)
    ask(env, x="2")
    assert env.audit.verify() is None
    env.db.run("UPDATE audit SET actor='nobody' WHERE seq=1")
    assert env.audit.verify() == 1
