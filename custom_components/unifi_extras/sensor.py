"""Sensors for UniFi Extras. They report; interpreting is left to Home Assistant."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfDataRate,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .check import ApiCheck
from .const import CONF_APP_DEVICES, CONF_APPS, CONF_WIFI_DEVICES, DOMAIN
from .coordinator import ExtrasConfigEntry, ExtrasCoordinator
from .data import (
    BANDS,
    AppRate,
    Blocked,
    Dashboard,
    DeviceRate,
    Health,
    Log,
    Versions,
    Warnings,
    WifiDevice,
    phones,
)

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class ExtrasDescription[T](SensorEntityDescription):
    value: Callable[[T], Any]
    attributes: Callable[[T], dict[str, Any] | None] = lambda _: None
    state_class: SensorStateClass | None = SensorStateClass.MEASUREMENT
    entity_category: EntityCategory | None = EntityCategory.DIAGNOSTIC


VERSIONS = (
    ExtrasDescription[Versions](
        key="network_version",
        name="UniFi Network version",
        icon="mdi:tag",
        state_class=None,
        value=lambda d: d.network,
        attributes=lambda d: {"previous": d.network_before},
    ),
    ExtrasDescription[Versions](
        key="console_version",
        name="UniFi OS version",
        icon="mdi:chip",
        state_class=None,
        value=lambda d: d.console,
    ),
)

CHECK = (
    ExtrasDescription[ApiCheck](
        key="api_check",
        name="API check",
        icon="mdi:api",
        device_class=SensorDeviceClass.ENUM,
        options=["ok", "inconclusive", "broken"],
        state_class=None,
        value=lambda d: d.status,
        attributes=lambda d: {
            "version": d.version,
            "version_tested": d.tested,
            "broken": d.broken,
            "inconclusive": d.inconclusive,
        },
    ),
)

HEALTH = (
    ExtrasDescription[Health](
        key="vpn_users",
        name="VPN users",
        icon="mdi:vpn",
        value=lambda d: d.vpn_users,
    ),
)

DASHBOARD = (
    ExtrasDescription[Dashboard](
        key="packet_loss",
        name="Internet packet loss",
        icon="mdi:package-variant-remove",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
        value=lambda d: d.packet_loss,
    ),
    ExtrasDescription[Dashboard](
        key="peak_latency",
        name="Internet peak latency",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        suggested_display_precision=0,
        value=lambda d: d.peak_latency,
    ),
)

BLOCKED = (
    ExtrasDescription[Blocked](
        key="blocked",
        name="Blocked connections",
        icon="mdi:wall-fire",
        value=lambda d: d.total,
        attributes=lambda d: {"policies": d.policies, "regions": d.regions, "period": "1 hour"},
    ),
    *(
        ExtrasDescription[Blocked](
            key=f"blocked_{risk}",
            name=f"Blocked connections, {risk} risk",
            icon="mdi:shield-alert",
            value=lambda d, risk=risk: None if d.risks is None else d.risks.get(risk, 0),
        )
        for risk in ("medium", "high")
    ),
)

LOG = (
    ExtrasDescription[Log](
        key="admin_login",
        name="Last admin login",
        icon="mdi:account-key",
        device_class=SensorDeviceClass.TIMESTAMP,
        state_class=None,
        value=lambda d: d.admin and d.admin.when,
        attributes=lambda d: d.admin and d.admin.details,
    ),
    ExtrasDescription[Log](
        key="vpn_connection",
        name="Last VPN connection",
        icon="mdi:vpn",
        device_class=SensorDeviceClass.TIMESTAMP,
        state_class=None,
        value=lambda d: d.vpn and d.vpn.when,
        attributes=lambda d: d.vpn and d.vpn.details,
    ),
    ExtrasDescription[Log](
        key="log_events",
        name="Console events",
        icon="mdi:text-box-outline",
        value=lambda d: sum(d.events.values()),
        attributes=lambda d: {**d.events, "period": "24 hours"},
    ),
)

WARNINGS = (
    ExtrasDescription[Warnings](
        key="rogue_dhcp",
        name="Rogue DHCP servers",
        icon="mdi:server-network-off",
        value=lambda d: d.rogue_dhcp_servers,
    ),
    ExtrasDescription[Warnings](
        key="rogue_clients",
        name="Rogue clients",
        icon="mdi:lan-disconnect",
        value=lambda d: d.rogue_clients,
    ),
)


def _phone_list(devices: dict[str, WifiDevice]) -> dict[str, Any] | None:
    if (found := phones(devices)) is None:
        return None
    return {
        "devices": [
            {"mac": mac, "name": d.name, "first_seen": d.first_seen and d.first_seen.isoformat()}
            for mac, d in found.items()
        ]
    }


WIFI = (
    ExtrasDescription[dict](
        key="phones",
        name="Phones on Wi-Fi",
        icon="mdi:cellphone-wireless",
        entity_category=None,
        value=lambda d: None if (found := phones(d)) is None else len(found),
        attributes=_phone_list,
    ),
)


def _app_sensors(app: int, name: str, mac: str | None = None) -> list[ExtrasDescription]:
    """Traffic of one app: of every device together, or of a single one."""

    def value(rates: dict[int, AppRate | None], way: str) -> float | None:
        if (rate := rates[app]) is None:
            return None
        return round(getattr(rate.devices.get(mac, DeviceRate()) if mac else rate, way), 1)

    def devices(rates: dict[int, AppRate | None], way: str) -> dict[str, Any] | None:
        if mac or (rate := rates[app]) is None:
            return None
        # The end of the MAC keeps devices with the same name apart.
        return {
            "devices": {
                f"{d.name} ({m[-5:]})": round(getattr(d, way), 1) for m, d in rate.devices.items()
            }
        }

    return [
        ExtrasDescription[dict](
            key=f"appdevice_{app}_{mac}_{direction}" if mac else f"app_{app}_{direction}",
            name=f"{name} {direction}",
            icon=f"mdi:{direction}-network",
            device_class=SensorDeviceClass.DATA_RATE,
            native_unit_of_measurement=UnitOfDataRate.KILOBITS_PER_SECOND,
            suggested_display_precision=0,
            entity_category=None,
            value=lambda d, way=direction: value(d, way),
            attributes=lambda d, way=direction: devices(d, way),
        )
        for direction in ("download", "upload")
    ]


def _wifi_sensors(mac: str) -> list[ExtrasDescription]:
    def read(field: str) -> Callable[[dict], Any]:
        return lambda d: getattr(d[mac], field) if mac in d else None

    return [
        ExtrasDescription[dict](
            key=f"wifi_{mac}_experience",
            name="Wi-Fi experience",
            icon="mdi:wifi-star",
            native_unit_of_measurement=PERCENTAGE,
            value=read("experience"),
        ),
        ExtrasDescription[dict](
            key=f"wifi_{mac}_signal",
            name="Wi-Fi signal",
            device_class=SensorDeviceClass.SIGNAL_STRENGTH,
            native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
            value=read("signal"),
        ),
        ExtrasDescription[dict](
            key=f"wifi_{mac}_retries",
            name="Wi-Fi retries",
            icon="mdi:wifi-refresh",
            native_unit_of_measurement=PERCENTAGE,
            suggested_display_precision=1,
            value=read("retries"),
        ),
    ]


def _wan_sensors(health: Health) -> list[ExtrasDescription]:
    def monitor(wan: str, target: str) -> Callable[[Health], Any]:
        return lambda d: d.wans[wan].monitors.get(target) if wan in d.wans else None

    found = []
    for wan, stats in health.wans.items():
        label = "Internet" if wan == "WAN" else f"Internet {wan}"
        found.append(
            ExtrasDescription[Health](
                key=f"{wan}_availability",
                name=f"{label} availability",
                icon="mdi:web-check",
                native_unit_of_measurement=PERCENTAGE,
                suggested_display_precision=2,
                value=lambda d, wan=wan: d.wans[wan].availability if wan in d.wans else None,
                attributes=lambda _: {"period": "24 hours"},
            )
        )
        found += [
            ExtrasDescription[Health](
                key=f"{wan}_availability_{target}",
                name=f"{label} availability, {target}",
                icon="mdi:web-check",
                native_unit_of_measurement=PERCENTAGE,
                suggested_display_precision=2,
                entity_registry_enabled_default=False,
                value=monitor(wan, target),
            )
            for target in stats.monitors
        ]
    return found


def _band_sensors(dashboard: Dashboard) -> list[ExtrasDescription]:
    return [
        ExtrasDescription[Dashboard](
            key=f"{band}_{field}",
            name=f"Wi-Fi {BANDS[band]} {label}",
            icon=icon,
            native_unit_of_measurement=PERCENTAGE,
            suggested_display_precision=0,
            value=lambda d, b=band, f=field: getattr(d.bands[b], f) if b in d.bands else None,
        )
        for band in dashboard.bands
        for field, label, icon in (
            ("airtime", "airtime", "mdi:radio-tower"),
            ("interference", "interference", "mdi:signal-distance-variant"),
        )
    ]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ExtrasConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    data = entry.runtime_data
    async_add_entities(
        ExtrasSensor(entry, coordinator, description)
        for coordinator, descriptions in (
            (data.versions, VERSIONS),
            (data.check, CHECK),
            (data.health, HEALTH),
            (data.dashboard, DASHBOARD),
            (data.blocked, BLOCKED),
            (data.log, LOG),
            (data.warnings, WARNINGS),
            (data.wifi, WIFI),
        )
        for description in descriptions
    )
    if data.apps:
        async_add_entities(
            ExtrasSensor(entry, data.apps, description)
            for app in map(int, entry.options[CONF_APPS])
            for description in _app_sensors(app, data.app_names.get(app, f"App {app}"))
        )
        async_add_entities(
            NetworkDeviceSensor(entry, data.apps, description, mac, data.device_names.get(mac))
            for app in map(int, entry.options[CONF_APPS])
            for mac in entry.options.get(CONF_APP_DEVICES, [])
            for description in _app_sensors(app, data.app_names.get(app, f"App {app}"), mac)
        )

    def follow(coordinator: ExtrasCoordinator, find: Callable[[Any], list[ExtrasSensor]]) -> None:
        """Add sensors when the console first reports what they are about."""
        known: set[str] = set()

        @callback
        def add_new() -> None:
            if not coordinator.last_update_success:
                return
            new = [s for s in find(coordinator.data) if s.unique_id not in known]
            known.update(s.unique_id for s in new)
            async_add_entities(new)

        entry.async_on_unload(coordinator.async_add_listener(add_new))
        add_new()

    follow(data.health, lambda d: [ExtrasSensor(entry, data.health, x) for x in _wan_sensors(d)])
    follow(
        data.dashboard, lambda d: [ExtrasSensor(entry, data.dashboard, x) for x in _band_sensors(d)]
    )
    follow(
        data.wifi,
        lambda d: [
            WifiSensor(entry, data.wifi, x, mac, d[mac].name)
            for mac in entry.options.get(CONF_WIFI_DEVICES, [])
            if mac in d
            for x in _wifi_sensors(mac)
        ],
    )


class ExtrasSensor(CoordinatorEntity[ExtrasCoordinator], SensorEntity):
    entity_description: ExtrasDescription
    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset({"devices", "policies", "regions"})

    def __init__(
        self, entry: ExtrasConfigEntry, coordinator: ExtrasCoordinator, description: ExtrasDescription
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.unique_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.unique_id)},
            name="UniFi Extras",
            manufacturer="Ubiquiti",
            model="UniFi Network",
            sw_version=v.network if (v := entry.runtime_data.versions.data) else None,
            configuration_url=entry.data["url"],
        )

    @property
    def native_value(self) -> Any:
        return self.entity_description.value(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return self.entity_description.attributes(self.coordinator.data)


class NetworkDeviceSensor(ExtrasSensor):
    """Shown on the device's own page, next to the official integration's entities."""

    def __init__(
        self,
        entry: ExtrasConfigEntry,
        coordinator: ExtrasCoordinator,
        description: ExtrasDescription,
        mac: str,
        name: str | None = None,
    ) -> None:
        super().__init__(entry, coordinator, description)
        self._mac = mac
        self._attr_device_info = DeviceInfo(
            connections={(CONNECTION_NETWORK_MAC, mac)}
        )
        if name:
            self._attr_device_info["name"] = name


class WifiSensor(NetworkDeviceSensor):
    @property
    def available(self) -> bool:
        return super().available and self._mac in self.coordinator.data
