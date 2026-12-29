import pytest

from custom_components.unifi_extras import data
from custom_components.unifi_extras.api import UnifiError

from .conftest import LAPTOP, PHONE, TEAMS, ZOOM


@pytest.fixture
def poll(client, console, clock):
    activity = data.AppActivity(client, {ZOOM, TEAMS})

    async def run(seconds, add=None):
        clock.now += seconds
        for key, (rx, tx) in (add or {}).items():
            old = console.usage.setdefault(key, [0, 0])
            console.usage[key] = [old[0] + rx, old[1] + tx]
        return await activity.update()

    return run


async def test_unknown_until_a_full_average(poll):
    assert await poll(0) == {ZOOM: None, TEAMS: None}
    assert await poll(60, {(LAPTOP, ZOOM): (1, 1)}) == {ZOOM: None, TEAMS: None}


async def test_uneven_bursts_average_out_across_devices(poll):
    await poll(0)
    await poll(30, {(LAPTOP, ZOOM): (10_000, 5_000)})
    await poll(30, {(LAPTOP, ZOOM): (1_490_000, 145_000)})
    rates = await poll(60, {(PHONE, ZOOM): (150_000, 0)})
    zoom = rates[ZOOM]
    assert (zoom.download, zoom.upload) == (110, 10)  # kbit/s over 120 s
    assert zoom.devices[LAPTOP].download == 100
    assert zoom.devices[PHONE].download == 10
    assert (rates[TEAMS].download, rates[TEAMS].devices) == (0, {})


async def test_falls_back_to_zero_when_traffic_stops(poll):
    await poll(0)
    await poll(30, {(LAPTOP, ZOOM): (1_500_000, 0)})
    assert (await poll(90))[ZOOM].download == 100
    await poll(30)
    assert (await poll(90))[ZOOM].download == 0


async def test_a_gap_starts_over_instead_of_guessing(poll):
    await poll(0)
    assert await poll(900, {(LAPTOP, ZOOM): (9_000_000, 0)}) == {ZOOM: None, TEAMS: None}


async def test_moving_the_window_does_not_look_like_traffic(poll, console):
    await poll(0)
    for _ in range(121):
        await poll(60, {(LAPTOP, ZOOM): (750, 0)})
    console.usage[LAPTOP, ZOOM] = [500, 0]  # a later window holds less
    rates = await poll(60)
    assert 0 <= rates[ZOOM].download <= 0.1


async def test_window_never_gets_long_enough_to_be_rounded(poll, client, clock, monkeypatch):
    longest, fetch = 0, client.fetch

    async def watched(name, window_s=3600, start_ms=None):
        nonlocal longest
        longest = max(longest, clock.time() * 1000 - start_ms)
        return await fetch(name, window_s, start_ms)

    monkeypatch.setattr(client, "fetch", watched)
    await poll(0)
    for _ in range(200):
        await poll(60, {(LAPTOP, ZOOM): (750, 0)})
    assert longest < 55 * 60 * 1000


async def test_frozen_counters_become_an_error(poll):
    await poll(0)
    with pytest.raises(UnifiError, match="stopped"):
        for _ in range(12):
            await poll(60)
