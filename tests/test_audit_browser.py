"""Browser problems from the v0.1.0 audit, in real Edge on a local page."""
import asyncio

from aiohttp import web

from shadow.actions import Context
from shadow.browser import Browser, build

PAGE = """<title>Shop</title><body><a id=l href="/info">More info</a><form action="/sent"><input name=who placeholder=Name><input type=hidden name=amount value=5><button>Apply now</button></form>
<script>document.getElementById('l').addEventListener('click', e => { e.preventDefault(); fetch('/buy', {method: 'POST'}); });</script></body>"""


def test_h8_links_forms_and_tabs(env):
    hits = []

    async def go():
        async def page(r):
            hits.append((r.method, r.path_qs))
            return web.Response(text=PAGE, content_type="text/html")
        app = web.Application()
        app.router.add_route("*", "/{x:.*}", page)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        base = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"

        def check(url):
            if not url.startswith(base):
                raise ValueError("blocked")
        core = type("C", (), {})()
        env.engine.register(*build(core, Browser(headless=True, check=check)))
        for agent in ("one", "two"):
            env.engine.allow(agent, set(env.engine.tools))
        do = lambda agent, tool, **a: env.engine.request(tool, a, Context(agent))
        approve = lambda o: env.engine.approve_and_run(o.action_id, "owner", "desktop", env.engine.get(o.action_id)["args_hash"])
        try:
            await do("one", "browser_open", url=base + "/a")
            out = await do("one", "browser_click", element=0, label="More info", page=base + "/a")
            assert out.status == "done" and hits[-1] == ("GET", "/info") and ("POST", "/buy") not in hits  # went to the address; the script never ran

            await do("one", "browser_fill", element=1, text="Asha")
            await do("two", "browser_open", url=base + "/b")
            await do("two", "browser_fill", element=1, text="Someone else")  # another agent has its own tab
            asked = await do("one", "browser_click", element=2, label="Apply now", page=base + "/info")
            shown = env.engine.get(asked.action_id)["preview"]
            assert "who: Asha" in shown and "amount (hidden): 5" in shown and "Someone" not in shown
            tab = core.browser.tabs["one"]
            await tab.evaluate("document.querySelector('[name=amount]').value = '5000'")
            assert "changed after you were asked" in (await approve(asked)).text and not any("/sent" in h[1] for h in hits)

            again = await do("one", "browser_click", element=2, label="Apply now", page=base + "/info")
            assert "5000" in env.engine.get(again.action_id)["preview"]
            assert (await approve(again)).status == "done" and any("who=Asha&amount=5000" in h[1] for h in hits)

            private = await env.engine.request("browser_fill", {"element": 1, "text": "ACCT-1"}, Context("two", private=True))
            assert private.status == "waiting"  # a page can read what is typed before anything is submitted
        finally:
            await core.browser.close()
            await runner.cleanup()
    asyncio.run(asyncio.wait_for(go(), 90))
