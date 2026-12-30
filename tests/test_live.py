"""Everything we assume about the real console. Read-only: pytest -m live (or scripts/verify.py)

The offline tests prove our code does what we meant; these prove the console still
behaves as we found it. Each assumption the code relies on belongs here.
"""

import asyncio
import json
from pathlib import Path
import time

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
import pytest_socket
from yarl import URL

from custom_components.unifi_extras import load_app_names
from custom_components.unifi_extras.const import DOMAIN
from scripts import probe, ui_code

from .conftest import TEAMS, ZOOM

pytestmark = pytest.mark.live
TEST_DOWNLOAD = "https://speed.cloudflare.com/__down?bytes=30000000"
MINUTE = 60_000


@pytest.fixture
def env(socket_enabled):
    pytest_socket._remove_restrictions()  # Home Assistant's test kit only allows 127.0.0.1
    found = probe.load_env()
    if not all(found.get(k) for k in ("UNIFI_URL", "UNIFI_USER", "UNIFI_PASSWORD")):
        pytest.skip("no console credentials")
    return found


_signed_in: dict = {}


@pytest.fixture
async def real(env, session):
    """One login for all tests: the console refuses more than a few in a row."""
    client = probe.make_client(session, env)
    if _signed_in:
        session.cookie_jar.update_cookies(_signed_in["cookies"], URL(env["UNIFI_URL"]))
        client._csrf, client._logged_in, client._logins = _signed_in["csrf"], True, 1
    yield client
    if client._logged_in:
        cookies = {c.key: c.value for c in session.cookie_jar}
        _signed_in.update(cookies=cookies, csrf=client._csrf)


def app_bytes(usage) -> dict[tuple[str, int], tuple[int, int]]:
    return {
        (c["client"]["mac"], (u["category"] << 16) + u["application"]): (
            u["bytes_received"],
            u["bytes_transmitted"],
        )
        for c in usage["client_usage_by_app"]
        for u in c["usage_by_app"]
    }


async def test_responses_have_the_fields_we_need(real):
    if (result := await probe.check(real)) == 2:
        pytest.skip("some responses were empty, so nothing to judge by")
    assert result == 0


async def test_app_counters_grow_and_download_means_received(real, session):
    """Counters for a fixed start never shrink, update within about a minute, and
    are from the device's side. Downloads 30 MB through this machine."""
    interfaces = Path("/sys/class/net").glob("*/address")
    mine = {f.read_text().strip() for f in interfaces}
    start = int(time.time() * 1000) - 10 * MINUTE
    before = app_bytes(await real.fetch("app_usage", start_ms=start))
    if not mine & {x["mac"] for x in (await real.fetch("clients"))["data"]}:
        pytest.skip("this machine isn't a client of the console")
    async with session.get(TEST_DOWNLOAD) as resp:
        size = len(await resp.read())
    assert size == 30_000_000
    deadline = time.monotonic() + 120
    while True:
        await asyncio.sleep(5)
        after = app_bytes(await real.fetch("app_usage", start_ms=start))
        shrunk = [k for k, v in before.items() if k in after and after[k] < v and after[k][0] < v[0]]
        assert not shrunk, "a counter went down"
        grown = [
            [a - b for a, b in zip(v, before.get(k, (0, 0)), strict=True)]
            for k, v in after.items()
            if k[0] in mine
        ]
        received, sent = (sum(g[i] for g in grown) for i in (0, 1))
        if received >= size:
            break
        assert time.monotonic() < deadline, f"only {received} of {size} bytes counted after 2 minutes"
    assert sent < received / 3


async def test_a_later_start_counts_less(real):
    def total(usage):
        return sum(map(sum, app_bytes(usage).values()))

    hour = total(await real.fetch("app_usage", window_s=3600))
    day = total(await real.fetch("app_usage", window_s=86400))
    assert 0 < hour < day


async def test_window_start_is_exact_for_up_to_an_hour(real, monkeypatch):
    """Traffic from before the 5-minute block a window starts in isn't counted. This only
    holds for windows up to an hour, which AppActivity relies on."""
    now = int(time.time() * 1000)
    block = 5 * MINUTE

    async def total(start, end):
        entry = probe.endpoint("app_usage", real.version)
        return sum(map(sum, app_bytes(await real._send(entry, start, end)).values()))

    await real.fetch("sysinfo")
    start = (now - 90 * MINUTE) // block * block
    whole = await total(start, start + 55 * MINUTE)
    rest = await total(start + block, start + 55 * MINUTE)
    first = await total(start, start + block - 1)
    assert first > 0
    assert whole - rest == pytest.approx(first, rel=0.05)


async def test_app_ids_still_mean_the_same(env):
    assert await ui_code.fetch() == 0
    live, shipped = ui_code.parse_apps(ui_code.code()), json.loads(ui_code.APPS.read_text())
    assert live[ZOOM] == "Zoom"
    assert live[TEAMS] == "Microsoft Teams"
    renamed = {k: (v, live.get(int(k))) for k, v in shipped.items() if live.get(int(k)) != v}
    assert not renamed, "run scripts/ui_code.py apps and review the changes"


async def test_apps_in_use_have_names(real):
    names = load_app_names()
    apps = {app for _, app in app_bytes(await real.fetch("app_usage", window_s=86400))}
    assert not {a for a in apps if a not in names}


async def test_dashboard_is_recent_five_minute_history(real):
    data = await real.fetch("dashboard", window_s=3600)
    times = sorted(p["timestamp"] for p in data["wan_activity"]["total_activity"]["history"])
    assert {b - a for a, b in zip(times, times[1:], strict=False)} == {5 * MINUTE}
    assert time.time() * 1000 - times[-1] < 15 * MINUTE
    for radio in data["radio_activity"]["activity_by_radio"].values():
        assert 0 <= radio["summary"].get("avg_total_cu_pct", 0) <= 100


async def test_wifi_values_are_in_range(real):
    wifi = [x for x in (await real.fetch("clients"))["data"] if not x.get("is_wired")]
    if not wifi:
        pytest.skip("no Wi-Fi devices online")
    assert all(-1 <= s <= 100 for x in wifi if (s := x.get("satisfaction")) is not None)
    assert all(-120 < x["signal"] < 0 for x in wifi if "signal" in x)
    assert all(0 < x["first_seen"] <= time.time() for x in wifi)  # in seconds


async def test_flow_log_holds_only_blocked_connections(real):
    data = await real.fetch("blocked_flows", window_s=3600)
    if not data["data"]:
        pytest.skip("nothing was blocked in the last hour")
    assert {f["action"] for f in data["data"]} == {"blocked"}
    assert len(data["data"]) == min(5000, data["total_element_count"])


@pytest.mark.parametrize(
    ("name", "event"), [("admin_log", "ADMIN_ACCESS"), ("vpn_log", "VPN_CLIENT_CONNECTED")]
)
async def test_log_filter_and_order(real, name, event):
    month = await real.fetch(name, window_s=30 * 86400)
    if not month["data"]:
        pytest.skip("no such event in the last month")
    (latest,) = month["data"]
    assert latest["event"] == event
    start = latest["timestamp"] + 1
    newer = await real.fetch(name, start_ms=start)
    assert all(e["timestamp"] >= start for e in newer["data"]), "the time filter is ignored"
    assert newer["total_element_count"] <= 1, "the first entry isn't the newest"


async def test_integration_loads_with_real_data(hass, env):
    """The whole integration in a throwaway Home Assistant."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="live",
        data={
            "url": env["UNIFI_URL"],
            "username": env["UNIFI_USER"],
            "password": env["UNIFI_PASSWORD"],
            "fingerprint": env.get("UNIFI_FINGERPRINT", ""),
        },
        options={"apps": [str(ZOOM)]},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    states = sorted(hass.states.async_all("sensor"), key=lambda s: s.entity_id)
    for state in states:
        print(f"{state.entity_id} = {state.state}")
    assert len(states) > 15
    assert not [s.entity_id for s in states if s.state == "unavailable"]
    check = hass.states.get("sensor.unifi_extras_api_check")
    assert check.state == "ok" or check.attributes["inconclusive"]
    print(check.attributes)
