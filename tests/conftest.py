"""A fake console with its own certificate, session expiry and CSRF, and invented data."""

import asyncio
import datetime as dt
import ssl
import threading

import aiohttp
from aiohttp import web
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.unifi_extras import data
from custom_components.unifi_extras.api import UnifiClient, get_fingerprint
from custom_components.unifi_extras.const import DOMAIN

LAPTOP, PHONE = "02:00:00:00:00:01", "02:00:00:00:00:02"
ZOOM, TEAMS = 1114174, 393253
NOW_MS = 1_800_000_000_000


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


def _certificate(folder) -> ssl.SSLContext:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "console.test")])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    file = folder / "console.pem"
    file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        + cert.public_bytes(serialization.Encoding.PEM)
    )
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.load_cert_chain(file)
    return context


class FakeConsole:
    def __init__(self) -> None:
        self.password = "right"
        self.logins = self.attempts = 0
        self.session = ""
        self.requests: list[tuple[str, str]] = []
        self.missing: set[str] = set()
        self.failing: set[str] = set()
        self.too_many_logins = False
        self.usage: dict[tuple[str, int], list[int]] = {(LAPTOP, ZOOM): [1000, 1000]}
        self.data = {
            "sysinfo": {"data": [{"version": "1.2.3", "anonymous_controller_id": "console-1"}]},
            "sta": {
                "data": [
                    {
                        "mac": LAPTOP,
                        "hostname": "laptop",
                        "satisfaction": 98,
                        "signal": -50,
                        "wifi_tx_retries_percentage": 4.2,
                        "dev_family": 13,
                        "first_seen": 1_700_000_000,
                    },
                    {
                        "mac": PHONE,
                        "hostname": "phone",
                        "satisfaction": None,  # as seen on a device that just joined
                        "signal": -60,
                        "dev_family": 9,
                        "first_seen": 1_700_000_000,
                    },
                    {"mac": "02:00:00:00:00:09", "hostname": "nas", "is_wired": True},
                ]
            },
            "health": {
                "data": [
                    {
                        "subsystem": "wan",
                        "uptime_stats": {
                            "WAN": {
                                "availability": 99.5,
                                "monitors": [
                                    {"target": "ping.test", "type": "icmp", "availability": 99.0}
                                ],
                            },
                            "WAN2": {"downtime": 5, "monitors": []},
                        },
                    },
                    {"subsystem": "vpn", "remote_user_num_active": 2},
                ]
            },
            "aggregated-dashboard": {
                "wan_activity": {
                    "total_activity": {
                        "history": [
                            {"timestamp": 2, "avg_packet_loss_pct": 1.5, "max_latency_ms": 40},
                            {"timestamp": 1, "avg_packet_loss_pct": 0.0, "max_latency_ms": 5},
                        ]
                    }
                },
                "radio_activity": {
                    "activity_by_radio": {
                        "ng": {"summary": {"avg_total_cu_pct": 24, "avg_interf_cu_pct": 6}}
                    }
                },
            },
            "traffic-flows": {
                "total_element_count": 2,
                "data": [
                    {"action": "blocked", "risk": risk, "policies": [{"name": "Block All"}], "source": {}}
                    for risk in ("low", "high")
                ],
            },
            "all": {
                "data": [
                    {
                        "timestamp": NOW_MS,
                        "parameters": {"ADMIN": {"name": "Pat"}, "CLIENT": {"name": "phone"}},
                    }
                ]
            },
            "count": {"categories": [{"name": "VPN", "count": 3}, {"name": "AUDIT", "count": 1}]},
            "warnings": {"rogue_dhcps": [], "rogue_clients": [{}]},
        }

    def _traffic(self) -> dict:
        macs = {mac for mac, _ in self.usage}
        return {
            "client_usage_by_app": [
                {
                    "client": {"mac": mac, "hostname": "laptop" if mac == LAPTOP else "phone"},
                    "usage_by_app": [
                        {
                            "category": app >> 16,
                            "application": app & 0xFFFF,
                            "bytes_received": rx,
                            "bytes_transmitted": tx,
                        }
                        for (m, app), (rx, tx) in self.usage.items()
                        if m == mac
                    ],
                }
                for mac in sorted(macs)
            ]
        }

    async def handle(self, request: web.Request) -> web.Response:
        self.requests.append((request.method, request.path))
        if request.path == "/api/auth/login":
            self.attempts += 1
            if self.too_many_logins:
                return web.Response(status=429)
            if (await request.json())["password"] != self.password:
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
        if leaf in self.failing:
            return web.Response(status=503)
        return web.json_response(self._traffic() if leaf == "traffic" else self.data[leaf])


@pytest.fixture
async def console(socket_enabled, tmp_path):
    """Runs in its own thread: refusing its certificate, as some tests do, makes
    the server side log errors that Home Assistant's fixtures would count as failures."""
    fake = FakeConsole()
    loop = asyncio.new_event_loop()
    loop.set_exception_handler(lambda *_: None)
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()

    async def serve() -> web.AppRunner:
        app = web.Application()
        app.router.add_route("*", "/{tail:.*}", fake.handle)
        runner = web.AppRunner(app)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", 0, ssl_context=_certificate(tmp_path)).start()
        return runner

    runner = asyncio.run_coroutine_threadsafe(serve(), loop).result(10)
    fake.url = f"https://127.0.0.1:{runner.addresses[0][1]}"
    fake.fingerprint = await get_fingerprint(fake.url)
    yield fake
    asyncio.run_coroutine_threadsafe(runner.cleanup(), loop).result(10)
    loop.call_soon_threadsafe(loop.stop)
    thread.join(10)
    loop.close()


@pytest.fixture
async def session():
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as made:
        yield made


@pytest.fixture
def client(console, session):
    return UnifiClient(session, console.url, "viewer", "right", console.fingerprint)


@pytest.fixture
def entry(hass, console):
    made = MockConfigEntry(
        domain=DOMAIN,
        unique_id="console-1",
        data={
            "url": console.url,
            "username": "viewer",
            "password": "right",
            "site": "default",
            "fingerprint": console.fingerprint,
        },
        options={"apps": [str(ZOOM)], "app_devices": [LAPTOP], "wifi_devices": [LAPTOP]},
    )
    made.add_to_hass(hass)
    return made


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = 1000.0

        def monotonic(self):
            return self.now

        def time(self):
            return 1.8e9 + self.now

    made = Clock()
    monkeypatch.setattr(data, "time", made)
    return made
