"""One coordinator per data source, so a broken one doesn't affect the others."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import UnifiAuthError, UnifiError
from .check import ApiCheck
from .data import AppRate, Blocked, Dashboard, Health, Log, Versions, Warnings, WifiDevice

_LOGGER = logging.getLogger(__name__)

type ExtrasConfigEntry = ConfigEntry[ExtrasData]


class ExtrasCoordinator[T](DataUpdateCoordinator[T]):
    def __init__(
        self,
        hass: HomeAssistant,
        entry: ExtrasConfigEntry,
        name: str,
        seconds: int,
        fetch: Callable[[], Awaitable[T]],
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"UniFi Extras {name}",
            update_interval=timedelta(seconds=seconds),
        )
        self._fetch = fetch

    async def _async_update_data(self) -> T:
        try:
            return await self._fetch()
        except UnifiAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except UnifiError as err:
            raise UpdateFailed(str(err)) from err
        except (KeyError, TypeError, ValueError, AttributeError) as err:
            raise UpdateFailed(
                f"Unexpected response ({type(err).__name__}: {err}); a UniFi update may have changed it"
            ) from err


@dataclass(slots=True)
class ExtrasData:
    app_names: dict[int, str]
    device_names: dict[str, str]  # by MAC, devices with any recent traffic
    versions: ExtrasCoordinator[Versions]
    check: ExtrasCoordinator[ApiCheck]
    apps: ExtrasCoordinator[dict[int, AppRate | None]] | None
    wifi: ExtrasCoordinator[dict[str, WifiDevice]] | None
    health: ExtrasCoordinator[Health]
    dashboard: ExtrasCoordinator[Dashboard]
    blocked: ExtrasCoordinator[Blocked]
    log: ExtrasCoordinator[Log]
    warnings: ExtrasCoordinator[Warnings]

    @property
    def coordinators(self) -> list[ExtrasCoordinator]:
        every = (
            self.check,
            self.apps,
            self.wifi,
            self.health,
            self.dashboard,
            self.blocked,
            self.log,
            self.warnings,
        )
        return [c for c in every if c]
