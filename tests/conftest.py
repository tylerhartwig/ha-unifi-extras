"""A fake console: UniFi OS login, session expiry and CSRF, with invented data."""

from aiohttp import web
import aiohttp
import pytest

from custom_components.unifi_extras.api import UnifiClient


class FakeConsole:
    def __init__(self) -> None:
        self.logins = 0
        self.session = ""
        self.requests: list[tuple[str, str]] = []
        self.missing: set[str] = set()
        self.clients = [{"mac": "02:00:00:00:00:01", "hostname": "laptop", "satisfaction": 98, "signal": -50}]

    async def handle(self, request: web.Request) -> web.Response:
        self.requests.append((request.method, request.path))
        if request.path == "/api/auth/login":
            if (await request.json())["password"] != "right":
                return web.Response(status=401)
            self.logins += 1
            self.session = f"s{self.logins}"
            resp = web.json_response({}, headers={"X-CSRF-Token": f"csrf-{self.session}"})
            resp.set_cookie("TOKEN", self.session)
            return resp
        if not self.session or request.cookies.get("TOKEN") != self.session:
            return web.Response(status=401)
        if request.method == "POST" and request.headers.get("X-CSRF-Token") != f"csrf-{self.session}":
            return web.Response(status=403)
        leaf = request.path.rsplit("/", 1)[-1]
        if leaf in self.missing:
            return web.Response(status=404)
        if leaf == "sysinfo":
            return web.json_response({"data": [{"version": "1.2.3"}]})
        if leaf == "sta":
            return web.json_response({"data": self.clients})
        return web.json_response({"data": []})


@pytest.fixture
async def console():
    fake = FakeConsole()
    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", fake.handle)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    fake.url = f"http://127.0.0.1:{runner.addresses[0][1]}"
    yield fake
    await runner.cleanup()


@pytest.fixture
async def client(console):
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as session:
        yield UnifiClient(session, console.url, "viewer", "right")
