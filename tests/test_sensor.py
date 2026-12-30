from datetime import timedelta

import pytest

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from .conftest import LAPTOP, PHONE, ZOOM


async def setup(hass, entry):
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def by_key(hass, key):
    entity_id = er.async_get(hass).async_get_entity_id("sensor", "unifi_extras", f"console-1_{key}")
    assert entity_id, f"no entity for {key}"
    return hass.states.get(entity_id)


async def test_values(hass, entry):
    await setup(hass, entry)
    expected = {
        "vpn_users": "2",
        "WAN_availability": "99.5",
        "packet_loss": "1.5",
        "peak_latency": "40",
        "ng_airtime": "24",
        "ng_interference": "6",
        "blocked": "2",
        "blocked_high": "1",
        "blocked_medium": "0",
        "admin_login": "2027-01-15T08:00:00+00:00",
        "log_events": "4",
        "rogue_dhcp": "0",
        "rogue_clients": "1",
        "phones": "1",
        f"wifi_{LAPTOP}_experience": "98",
        f"wifi_{LAPTOP}_signal": "-50",
        f"wifi_{LAPTOP}_retries": "4.2",
        f"app_{ZOOM}_download": "unknown",
        f"appdevice_{ZOOM}_{LAPTOP}_upload": "unknown",
    }
    assert {k: by_key(hass, k).state for k in expected} == expected
    assert by_key(hass, "admin_login").attributes["admin"] == "Pat"
    assert by_key(hass, "vpn_connection").attributes["client"] == "phone"


async def test_phones_are_listed_without_choosing_devices(hass, entry):
    hass.config_entries.async_update_entry(entry, options={})
    await setup(hass, entry)
    assert by_key(hass, "phones").attributes["devices"] == [
        {"mac": PHONE, "name": "phone", "first_seen": "2023-11-14T22:13:20+00:00"}
    ]


async def test_no_phones_is_zero_but_no_device_types_is_unknown(hass, entry, console):
    clients = console.data["sta"]["data"]
    clients[:] = [c for c in clients if c["mac"] != PHONE]
    await setup(hass, entry)
    assert by_key(hass, "phones").state == "0"
    for c in clients:
        c.pop("dev_family", None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert by_key(hass, "phones").state == "unknown"
    assert by_key(hass, f"wifi_{LAPTOP}_signal").state == "-50"


async def test_an_unused_wan_port_gets_no_sensors(hass, entry):
    await setup(hass, entry)
    ids = [e.unique_id for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)]
    assert not [i for i in ids if "WAN2" in i]


async def test_app_rates_for_everyone_and_per_device(hass, entry, console, clock):
    await setup(hass, entry)
    clock.now += 120
    console.usage[LAPTOP, ZOOM] = [9_001_000, 3_001_000]
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=16))
    await hass.async_block_till_done(wait_background_tasks=True)
    total, own = by_key(hass, f"app_{ZOOM}_upload"), by_key(hass, f"appdevice_{ZOOM}_{LAPTOP}_upload")
    assert (total.state, own.state) == ("200.0", "200.0")
    assert list(total.attributes["devices"]) == ["laptop (00:01)"]
    assert "devices" not in own.attributes


@pytest.mark.parametrize("change", ["endpoint gone", "field gone"])
async def test_one_broken_source_leaves_the_rest_working(hass, entry, console, change):
    if change == "endpoint gone":
        console.missing.add("aggregated-dashboard")
    else:
        del console.data["aggregated-dashboard"]["wan_activity"]
    await setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    assert by_key(hass, "packet_loss").state == "unavailable"
    assert by_key(hass, "blocked").state == "2"


async def test_partial_block_list_gives_no_breakdown(hass, entry, console):
    console.data["traffic-flows"]["total_element_count"] = 9000
    await setup(hass, entry)
    assert by_key(hass, "blocked").state == "9000"
    assert by_key(hass, "blocked_high").state == "unknown"


async def test_deselected_sensors_are_removed(hass, entry):
    await setup(hass, entry)
    hass.config_entries.async_update_entry(entry, options={"apps": [str(ZOOM)]})
    await hass.config_entries.async_reload(entry.entry_id)
    ids = {e.unique_id for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)}
    assert f"console-1_app_{ZOOM}_download" in ids
    assert not [i for i in ids if "wifi_" in i or "appdevice_" in i]


async def test_rejected_login_asks_to_sign_in_again(hass, entry, console):
    console.password = "changed"
    await setup(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert [f["context"]["source"] for f in hass.config_entries.flow.async_progress()] == ["reauth"]
