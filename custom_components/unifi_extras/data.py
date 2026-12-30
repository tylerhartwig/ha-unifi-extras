"""Turn console responses into values (no Home Assistant imports).

Parsers let KeyError and friends escape on purpose: a missing field means the
undocumented API changed, and the sensors using it should become unavailable.
"""

from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
import time
from typing import Any

from .api import UnifiClient, UnifiError
from .const import AVERAGE_S, PHONE_FAMILIES, STALLED_S

BANDS = {"ng": "2.4 GHz", "na": "5 GHz", "6e": "6 GHz"}


@dataclass(slots=True)
class Rate:
    """Average kbit/s, seen from the device."""

    download: float = 0.0
    upload: float = 0.0


@dataclass(slots=True)
class DeviceRate(Rate):
    name: str = ""


@dataclass(slots=True)
class AppRate(Rate):
    devices: dict[str, DeviceRate] = field(default_factory=dict)  # by MAC, only active ones


type AppKey = tuple[int, str]  # (app id, device MAC)
type Bytes = tuple[int, int]  # (received, transmitted)


class AppActivity:
    """Averages per-app traffic from the console's growing byte counters."""

    _LOOKBACK_MS = 10 * 60 * 1000
    # Must stay well under an hour: for a longer window the console silently counts
    # from the full hour before its start, which would look like a burst of traffic.
    _MOVE_WINDOW_MS = 45 * 60 * 1000

    def __init__(self, client: UnifiClient, apps: set[int]) -> None:
        self._client = client
        self._apps = apps
        self.device_names: dict[str, str] = {}
        self._reset()

    def _reset(self) -> None:
        self._start_ms = 0
        self._last: dict[AppKey, Bytes] = {}
        self._totals: dict[AppKey, Bytes] = {}
        self._samples: deque[tuple[float, dict[AppKey, Bytes]]] = deque()
        self._everything = -1
        self._changed_at = 0.0

    async def _read(self, start_ms: int) -> tuple[dict[AppKey, Bytes], int]:
        data = await self._client.fetch("app_usage", start_ms=start_ms)
        counters: dict[AppKey, Bytes] = {}
        everything = 0
        for entry in data["client_usage_by_app"]:
            device = entry["client"]
            mac = device["mac"]
            self.device_names[mac] = device.get("name") or device.get("hostname") or mac
            for use in entry["usage_by_app"]:
                app = (use["category"] << 16) + use["application"]
                rx, tx = use["bytes_received"], use["bytes_transmitted"]
                everything += rx + tx
                if app in self._apps:
                    counters[app, mac] = (rx, tx)
        return counters, everything

    async def update(self) -> dict[int, AppRate | None]:
        """Return the rate of every app, or None until a full average is available."""
        now, now_ms = time.monotonic(), int(time.time() * 1000)
        if self._samples and now - self._samples[-1][0] > AVERAGE_S:
            self._reset()  # too long without data to say what happened in between

        if not self._samples:
            self._start_ms = now_ms - self._LOOKBACK_MS
            self._last, self._everything = await self._read(self._start_ms)
            self._changed_at = now
        else:
            counters, everything = await self._read(self._start_ms)
            for key, (rx, tx) in counters.items():
                old, total = self._last.get(key, (0, 0)), self._totals.get(key, (0, 0))
                self._totals[key] = (
                    total[0] + max(0, rx - old[0]),
                    total[1] + max(0, tx - old[1]),
                )
            self._last = counters
            if everything != self._everything:
                self._everything, self._changed_at = everything, now
            elif now - self._changed_at > STALLED_S:
                raise UnifiError("The console stopped updating its app counters")
            if now_ms - self._start_ms > self._MOVE_WINDOW_MS:
                start = now_ms - self._LOOKBACK_MS
                self._last, self._everything = await self._read(start)
                self._start_ms = start

        self._samples.append((now, dict(self._totals)))
        while len(self._samples) > 2 and now - self._samples[1][0] >= AVERAGE_S:
            self._samples.popleft()

        then, before = self._samples[0]
        if (elapsed := now - then) < AVERAGE_S:
            return dict.fromkeys(self._apps)
        rates: dict[int, AppRate | None] = {app: AppRate() for app in self._apps}
        for (app, mac), (rx, tx) in self._totals.items():
            old = before.get((app, mac), (0, 0))
            down, up = ((n - o) * 8 / 1000 / elapsed for n, o in zip((rx, tx), old, strict=True))
            if down or up:
                rate = rates[app]
                rate.download += down
                rate.upload += up
                rate.devices[mac] = DeviceRate(down, up, self.device_names[mac])
        return rates


@dataclass(slots=True)
class Versions:
    network: str
    network_before: str | None
    console: str | None  # UniFi OS, the console's firmware


async def versions(client: UnifiClient) -> Versions:
    info = (await client.fetch("sysinfo"))["data"][0]
    return Versions(
        info["version"], info.get("previous_version"), info.get("console_display_version")
    )


@dataclass(slots=True)
class Wan:
    availability: float
    monitors: dict[str, float]  # "target (type)" -> availability %


@dataclass(slots=True)
class Health:
    wans: dict[str, Wan]
    vpn_users: int


async def health(client: UnifiClient) -> Health:
    parts = {x["subsystem"]: x for x in (await client.fetch("health"))["data"]}
    return Health(
        wans={
            name: Wan(
                stats["availability"],
                {f"{m['target']} ({m['type']})": m["availability"] for m in stats["monitors"]},
            )
            for name, stats in parts["wan"]["uptime_stats"].items()
            # A port without a connection only ever reports downtime.
            if "availability" in stats
        },
        vpn_users=parts["vpn"]["remote_user_num_active"],
    )


@dataclass(slots=True)
class Band:
    airtime: float | None
    interference: float | None


@dataclass(slots=True)
class Dashboard:
    packet_loss: float | None
    peak_latency: float | None
    bands: dict[str, Band]


async def dashboard(client: UnifiClient) -> Dashboard:
    data = await client.fetch("dashboard", window_s=900)
    history = data["wan_activity"]["total_activity"]["history"]
    latest = max(history, key=lambda p: p["timestamp"]) if history else {}
    return Dashboard(
        packet_loss=latest.get("avg_packet_loss_pct"),
        peak_latency=latest.get("max_latency_ms"),
        bands={
            band: Band(
                radio["summary"].get("avg_total_cu_pct"),
                radio["summary"].get("avg_interf_cu_pct"),
            )
            for band, radio in data["radio_activity"]["activity_by_radio"].items()
            if band in BANDS
        },
    )


@dataclass(slots=True)
class WifiDevice:
    name: str
    experience: int | None
    signal: int | None
    retries: float | None
    family: int | None  # the console's guess of what it is; None until it has one
    first_seen: datetime | None  # when the console first saw this address


async def wifi_devices(client: UnifiClient) -> dict[str, WifiDevice]:
    return {
        x["mac"]: WifiDevice(
            name=x.get("name") or x.get("hostname") or x["mac"],
            experience=s if (s := x.get("satisfaction")) is not None and s >= 0 else None,
            signal=x.get("signal"),
            retries=x.get("wifi_tx_retries_percentage"),
            family=x.get("dev_family"),
            first_seen=datetime.fromtimestamp(s, UTC) if (s := x.get("first_seen")) else None,
        )
        for x in (await client.fetch("clients"))["data"]
        if not x.get("is_wired")
    }


def phones(devices: dict[str, WifiDevice]) -> dict[str, WifiDevice] | None:
    """The connected phones, or None if the console doesn't say what any device is."""
    if devices and all(d.family is None for d in devices.values()):
        return None
    return {mac: d for mac, d in devices.items() if d.family in PHONE_FAMILIES}


@dataclass(slots=True)
class Blocked:
    total: int
    # None when there were too many to read them all
    risks: dict[str, int] | None
    policies: dict[str, int] | None
    regions: dict[str, int] | None


async def blocked(client: UnifiClient) -> Blocked:
    data = await client.fetch("blocked_flows", window_s=3600)
    flows, total = data["data"], data["total_element_count"]
    if len(flows) < total:
        return Blocked(total, None, None, None)
    return Blocked(
        total,
        risks=dict(Counter(f["risk"].lower() for f in flows)),
        policies=dict(Counter(p["name"] for f in flows for p in f["policies"]).most_common(10)),
        regions=dict(
            Counter(f["source"].get("region") or "unknown" for f in flows).most_common(10)
        ),
    )


@dataclass(slots=True)
class LogEntry:
    when: datetime
    details: dict[str, str]


@dataclass(slots=True)
class Log:
    admin: LogEntry | None
    vpn: LogEntry | None
    events: dict[str, int]  # category -> count, last 24 h


def _latest(data: dict[str, Any], fields: dict[str, str]) -> LogEntry | None:
    if not data["data"]:
        return None
    event = max(data["data"], key=lambda e: e["timestamp"])
    return LogEntry(
        datetime.fromtimestamp(event["timestamp"] / 1000, UTC),
        {
            label: value["name"]
            for label, key in fields.items()
            if (value := event["parameters"].get(key)) and value.get("name")
        },
    )


async def log(client: UnifiClient) -> Log:
    month = 30 * 86400
    admin = await client.fetch("admin_log", window_s=month)
    vpn = await client.fetch("vpn_log", window_s=month)
    counts = await client.fetch("log_counts", window_s=86400)
    return Log(
        admin=_latest(admin, {"admin": "ADMIN", "ip": "IP", "platform": "PLATFORM"}),
        vpn=_latest(vpn, {"client": "CLIENT", "vpn": "NETWORK", "ip": "REMOTE_IP"}),
        events={c["name"].lower(): c["count"] for c in counts["categories"]},
    )


@dataclass(slots=True)
class Warnings:
    rogue_dhcp_servers: int
    rogue_clients: int


async def warnings(client: UnifiClient) -> Warnings:
    data = await client.fetch("warnings")
    return Warnings(len(data["rogue_dhcps"]), len(data["rogue_clients"]))
