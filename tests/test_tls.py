import asyncio
import ssl
import subprocess

import aiohttp
import pytest
from aiohttp import web

import shadow  # noqa: F401  (switches on Windows certificate checks)


def test_untrusted_certificate_is_refused(tmp_path):
    openssl = "C:/Program Files/Git/usr/bin/openssl.exe"
    subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "k.pem", "-out", "c.pem", "-days", "2", "-subj", "/CN=localhost",
                    "-addext", "subjectAltName=DNS:localhost"], cwd=tmp_path, check=True, capture_output=True)

    async def hello(request):
        return web.Response(text="x")

    async def go():
        import truststore
        truststore.extract_from_ssl()  # the test server needs the ordinary implementation
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        truststore.inject_into_ssl()
        server.load_cert_chain(tmp_path / "c.pem", tmp_path / "k.pem")
        app = web.Application()
        app.router.add_get("/", hello)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0, ssl_context=server)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        try:
            async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ssl.create_default_context())) as session:
                with pytest.raises(aiohttp.ClientConnectorCertificateError):
                    await session.get(f"https://localhost:{port}/")
            async with aiohttp.ClientSession() as session:
                with pytest.raises(aiohttp.ClientConnectorCertificateError):
                    await session.get(f"https://localhost:{port}/")
        finally:
            await runner.cleanup()
    asyncio.run(go())
