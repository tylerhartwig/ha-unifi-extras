"""UniFi Extras: useful data from a UniFi console that its documented APIs leave out."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from functools import cache, partial
import json
from pathlib import Path
from typing import Any

import aiohttp

from homeassistant.const import CONF_PASSWORD, CONF_URL, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from . import data as parse
from .api import UnifiAuthError, UnifiCertificateError, UnifiClient, UnifiError
from .check import check_api
from .const import (
    CONF_APP_DEVICES,
    CONF_APPS,
    CONF_FINGERPRINT,
    CONF_SITE,
    CONF_WIFI_DEVICES,
    DOMAIN,
)
from .coordinator import ExtrasConfigEntry, ExtrasCoordinator, ExtrasData

PLATFORMS = [Platform.SENSOR]


@cache
def load_app_names() -> dict[int, str]:
    """App id -> name (blocking). Ids sharing a name get their number added."""
    raw = json.loads((Path(__file__).parent / "apps.json").read_text())
    names = list(raw.values())
    double = {n for n in names if names.count(n) > 1}
    return {
        int(k): f"{v} ({int(k) >> 16}/{int(k) & 0xFFFF})" if v in double else v
        for k, v in raw.items()
    }


def client_from_config(hass: HomeAssistant, config: Mapping[str, Any]) -> UnifiClient:
    return UnifiClient(
        # Its own cookies; "unsafe" only means that cookies from an IP address are accepted.
        async_create_clientsession(hass, cookie_jar=aiohttp.CookieJar(unsafe=True)),
        config[CONF_URL],
        config[CONF_USERNAME],
        config[CONF_PASSWORD],
        config.get(CONF_FINGERPRINT, ""),
        config.get(CONF_SITE, "default"),
    )


async def async_setup_entry(hass: HomeAssistant, entry: ExtrasConfigEntry) -> bool:
    client = client_from_config(hass, entry.data)
    try:
        await client.fetch("sysinfo")
    except UnifiAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except UnifiCertificateError as err:
        raise ConfigEntryError(f"{err}. If you expected this, use Reconfigure to check it") from err
    except UnifiError as err:
        raise ConfigEntryNotReady(str(err)) from err

    names = await hass.async_add_executor_job(load_app_names)
    apps = {int(a) for a in entry.options.get(CONF_APPS, [])}
    wifi = entry.options.get(CONF_WIFI_DEVICES, [])
    activity = parse.AppActivity(client, apps)
    make = partial(ExtrasCoordinator, hass, entry)
    runtime = entry.runtime_data = ExtrasData(
        app_names=names,
        device_names=activity.device_names,
        versions=make("versions", 300, partial(parse.versions, client)),
        check=make("API check", 3600, partial(check_api, client)),
        apps=make("app activity", 15, activity.update) if apps else None,
        wifi=make("Wi-Fi devices", 60, partial(parse.wifi_devices, client)) if wifi else None,
        health=make("health", 60, partial(parse.health, client)),
        dashboard=make("dashboard", 120, partial(parse.dashboard, client)),
        blocked=make("blocked connections", 300, partial(parse.blocked, client)),
        log=make("log", 60, partial(parse.log, client)),
        warnings=make("warnings", 300, partial(parse.warnings, client)),
    )
    # Not the "first refresh" helper: one failing source must not stop the others.
    await runtime.versions.async_refresh()
    await asyncio.gather(*(c.async_refresh() for c in runtime.coordinators))

    _follow_version(hass, entry)
    _remove_deselected(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ExtrasConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


def _follow_version(hass: HomeAssistant, entry: ExtrasConfigEntry) -> None:
    """After an update of the console, check the API right away."""
    runtime = entry.runtime_data
    seen = runtime.versions.data

    @callback
    def changed() -> None:
        nonlocal seen
        now = runtime.versions.data
        if not runtime.versions.last_update_success or now == seen:
            return
        seen = now
        devices = dr.async_get(hass)
        if device := devices.async_get_device(identifiers={(DOMAIN, entry.unique_id)}):
            devices.async_update_device(device.id, sw_version=now.network)
        entry.async_create_task(hass, runtime.check.async_request_refresh())

    entry.async_on_unload(runtime.versions.async_add_listener(changed))


def _remove_deselected(hass: HomeAssistant, entry: ExtrasConfigEntry) -> None:
    apps = entry.options.get(CONF_APPS, [])
    keep = {
        "app": set(apps),
        "appdevice": {f"{a}_{m}" for a in apps for m in entry.options.get(CONF_APP_DEVICES, [])},
        "wifi": set(entry.options.get(CONF_WIFI_DEVICES, [])),
    }
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        kind, _, rest = entity.unique_id.removeprefix(f"{entry.unique_id}_").partition("_")
        target = rest.rpartition("_")[0]
        if kind in keep and target not in keep[kind]:
            registry.async_remove(entity.entity_id)
