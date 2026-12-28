import aiohttp
import pytest

from custom_components.unifi_extras.api import (
    UnifiAuthError,
    UnifiClient,
    UnifiEndpointError,
    UnifiError,
)


async def test_logs_in_once_and_reuses_the_session(client, console):
    await client.fetch("clients")
    await client.fetch("sysinfo")
    assert console.logins == 1


async def test_logs_in_again_when_the_session_expires(client, console):
    await client.fetch("clients")
    console.session = "expired"
    assert (await client.fetch("clients"))["data"]
    assert console.logins == 2


async def test_post_searches_send_the_csrf_token(client):
    assert await client.fetch("blocked_flows") == {"data": []}


async def test_wrong_password_is_an_auth_error(console):
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as session:
        with pytest.raises(UnifiAuthError):
            await UnifiClient(session, console.url, "viewer", "wrong").fetch("clients")


async def test_removed_endpoint_is_reported_by_status(client, console):
    console.missing.add("traffic")
    with pytest.raises(UnifiEndpointError) as err:
        await client.fetch("app_usage")
    assert err.value.status == 404


async def test_unreachable_console(console):
    async with aiohttp.ClientSession() as session:
        with pytest.raises(UnifiError):
            await UnifiClient(session, "http://127.0.0.1:1", "a", "b").fetch("clients")


async def test_unregistered_endpoints_are_never_requested(client, console):
    with pytest.raises(KeyError):
        await client.fetch("reboot")
    assert console.requests == []
