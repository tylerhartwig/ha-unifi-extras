import asyncio

import pytest

from custom_components.unifi_extras.api import (
    UnifiAuthError,
    UnifiCertificateError,
    UnifiClient,
    UnifiEndpointError,
    UnifiError,
)


async def test_logs_in_once_and_reuses_the_session(client, console):
    await client.fetch("clients")
    await client.fetch("sysinfo")
    assert console.logins == 1


async def test_logs_in_again_once_when_the_session_expires(client, console):
    await client.fetch("clients")
    console.session = "expired"
    await asyncio.gather(*(client.fetch(n) for n in ("clients", "health", "admin_log", "warnings")))
    assert console.logins == 2


async def test_wrong_password_is_tried_only_once(console, session):
    client = UnifiClient(session, console.url, "viewer", "wrong", console.fingerprint)
    results = await asyncio.gather(
        *(client.fetch(n) for n in ("clients", "health", "warnings")), return_exceptions=True
    )
    assert all(isinstance(r, UnifiAuthError) for r in results)
    assert console.attempts == 1


async def test_login_limit_is_not_made_worse(client, console, monkeypatch):
    console.too_many_logins = True
    names = ("clients", "health", "warnings")
    results = await asyncio.gather(*(client.fetch(n) for n in names), return_exceptions=True)
    assert all(isinstance(r, UnifiError) for r in results)
    assert not any(isinstance(r, UnifiAuthError) for r in results)
    assert console.attempts == 1
    console.too_many_logins = False
    client._paused_until = 0
    assert await client.fetch("clients")


@pytest.mark.parametrize("fingerprint", ["", "00" * 32])
async def test_untrusted_certificate_never_gets_the_password(console, session, fingerprint):
    client = UnifiClient(session, console.url, "viewer", "right", fingerprint)
    with pytest.raises(UnifiCertificateError):
        await client.fetch("clients")
    assert console.requests == []


async def test_removed_endpoint_is_reported_by_status(client, console):
    console.missing.add("traffic")
    with pytest.raises(UnifiEndpointError) as err:
        await client.fetch("app_usage")
    assert err.value.status == 404


async def test_unreachable_console(console, session):
    with pytest.raises(UnifiError):
        await UnifiClient(session, "https://127.0.0.1:1", "a", "b").fetch("clients")


async def test_unregistered_endpoints_are_never_requested(client, console):
    with pytest.raises(KeyError):
        await client.fetch("reboot")
    assert console.requests == []
