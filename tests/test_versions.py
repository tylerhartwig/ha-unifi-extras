from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.unifi_extras import data, endpoints
from custom_components.unifi_extras.api import UnifiEndpointError, UnifiUnsupportedError
from custom_components.unifi_extras.check import check_api

from .test_sensor import by_key, setup


def set_version(console, version):
    console.data["sysinfo"]["data"][0]["version"] = version


@pytest.fixture
def two_layouts(monkeypatch):
    """Warnings as they'd be if version 2 had moved and renamed them."""
    (new,) = endpoints.ENDPOINTS["warnings"]
    old = replace(
        new,
        path="/v2/api/site/{site}/old-warnings",
        since="1.2",
        adapt=lambda d: {"rogue_dhcps": d["dhcps"], "rogue_clients": d["clients"]},
    )
    both = endpoints._by_name((old, replace(new, since="2.0")))
    monkeypatch.setitem(endpoints.ENDPOINTS, "warnings", both["warnings"])


def test_every_tested_version_has_a_complete_baseline():
    root = Path(__file__).parent.parent / "contracts"
    assert {d.name for d in root.iterdir()} == set(endpoints.TESTED_VERSIONS)
    for folder in root.iterdir():
        assert {f.stem for f in folder.iterdir()} == set(endpoints.ENDPOINTS)


def test_versions_compare_as_numbers():
    assert endpoints.version_key("10.6.109") < endpoints.version_key("11.1.65")
    assert endpoints.version_key("11.2.0-beta.5") < endpoints.version_key("11.10")


async def test_each_version_gets_its_own_request_but_one_layout(client, console, two_layouts):
    console.data["old-warnings"] = {"dhcps": [{}], "clients": []}
    assert (await data.warnings(client)).rogue_dhcp_servers == 1
    set_version(console, "2.1")
    await client.fetch("sysinfo")
    assert (await data.warnings(client)).rogue_dhcp_servers == 0


async def test_too_old_a_version_says_so(client, console, two_layouts):
    set_version(console, "1.1")
    with pytest.raises(UnifiUnsupportedError, match=r"warnings is not supported on UniFi Network 1\.1"):
        await client.fetch("warnings")
    assert list((await check_api(client)).broken) == ["warnings"]


async def test_check_tells_broken_from_empty(client, console):
    assert (await check_api(client)).status == "ok"
    console.data["all"] = {"data": []}
    result = await check_api(client)
    assert (result.status, result.inconclusive) == ("inconclusive", ["admin_log", "vpn_log"])
    console.missing.add("warnings")
    result = await check_api(client)
    assert (result.status, result.broken) == ("broken", {"warnings": ["HTTP 404"]})


async def test_an_overloaded_console_is_not_called_broken(client, console):
    console.failing.add("warnings")
    with pytest.raises(UnifiEndpointError):
        await check_api(client)


async def test_update_while_running_is_noticed_and_checked(hass, entry, console):
    await setup(hass, entry)
    assert by_key(hass, "network_version").state == "1.2.3"
    assert by_key(hass, "api_check").state == "ok"
    set_version(console, "9.9.9")
    del console.data["warnings"]["rogue_dhcps"]
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=301))
    await hass.async_block_till_done(wait_background_tasks=True)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=315))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert by_key(hass, "network_version").state == "9.9.9"
    check = by_key(hass, "api_check")
    assert (check.state, check.attributes["version"], check.attributes["version_tested"]) == (
        "broken",
        "9.9.9",
        False,
    )
    assert by_key(hass, "rogue_dhcp").state == "unavailable"
    assert by_key(hass, "blocked").state == "2"
