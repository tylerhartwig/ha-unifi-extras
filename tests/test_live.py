"""Read-only contract check against the real console: pytest -m live"""

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
import pytest_socket

from custom_components.unifi_extras.const import DOMAIN
from scripts import probe

from .conftest import ZOOM

pytestmark = pytest.mark.live


async def test_console_still_matches_contracts(socket_enabled):
    pytest_socket._remove_restrictions()  # Home Assistant's test kit only allows 127.0.0.1
    env = probe.load_env()
    if not all(env.get(k) for k in ("UNIFI_URL", "UNIFI_USER", "UNIFI_PASSWORD")):
        pytest.skip("no console credentials")
    async with probe.new_session() as session:
        result = await probe.check(probe.make_client(session, env))
    if result == 2:
        pytest.skip("inconclusive: no contracts, or no data to judge")
    assert result == 0


async def test_integration_loads_with_real_data(hass, socket_enabled):
    """The whole integration in a throwaway Home Assistant, reading the real console."""
    pytest_socket._remove_restrictions()
    env = probe.load_env()
    if not all(env.get(k) for k in ("UNIFI_URL", "UNIFI_USER", "UNIFI_PASSWORD")):
        pytest.skip("no console credentials")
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
    states = hass.states.async_all("sensor")
    for state in sorted(states, key=lambda s: s.entity_id):
        print(f"{state.entity_id} = {state.state}")
    assert len(states) > 15
    assert not [s.entity_id for s in states if s.state == "unavailable"]
