"""Read-only contract check against the real console: pytest -m live"""

import pytest

from scripts import probe

pytestmark = pytest.mark.live


async def test_console_still_matches_contracts():
    env = probe.load_env()
    if not all(env.get(k) for k in ("UNIFI_URL", "UNIFI_USER", "UNIFI_PASSWORD")):
        pytest.skip("no console credentials")
    async with probe.new_session() as session:
        result = await probe.check(probe.make_client(session, env))
    if result == 2:
        pytest.skip("inconclusive: no contracts, or no data to judge")
    assert result == 0
