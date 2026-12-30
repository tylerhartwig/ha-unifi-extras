"""Every console request this project may make. The client refuses anything else.

All of these are undocumented and can change with any UniFi Network release.
`needs` lists the response fields the integration relies on, as shape paths
(see shape.py). Losing one is a breaking change; any other difference is only
reported.

Supporting several versions: an endpoint can have more than one entry in
_ENDPOINTS, each with the version it applies `since`. The newest entry that isn't
newer than the console is used. When a release changes something, ADD an entry and
keep the old one, giving the old one an `adapt` function that converts its response
to the newest layout. The rest of the code then only knows one layout.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import re
from typing import Any


@dataclass(frozen=True, slots=True)
class Endpoint:
    name: str
    method: str  # POST is used by some read-only searches
    path: str  # below /proxy/network; {site} is filled in
    purpose: str
    params: Callable[[int, int], dict[str, str]] | None = None  # (start_ms, end_ms)
    body: Callable[[int, int], dict] | None = None
    needs: tuple[str, ...] = ()  # after `adapt`
    check_window_s: int = 900  # long enough to normally hold something to check
    since: str = "0"
    adapt: Callable[[Any], Any] | None = None


# UniFi Network versions this was verified on; contracts/ has a baseline for each.
# Others are expected to work until their API check says otherwise.
TESTED_VERSIONS = ("11.1.65",)


class UnsupportedVersion(Exception):
    """No entry of an endpoint applies to this (older) version."""


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version.partition("-")[0]))


def _window(start: int, end: int) -> dict[str, str]:
    return {"start": str(start), "end": str(end)}


def _search(size: int, **extra: object) -> Callable[[int, int], dict]:
    return lambda start, end: {
        "timestampFrom": start,
        "timestampTo": end,
        "pageNumber": 0,
        "pageSize": size,
        **extra,
    }


_USAGE = "client_usage_by_app[].usage_by_app[]"
_WAN = "wan_activity.total_activity.history[]"

_ENDPOINTS = (
    Endpoint(
        "sysinfo",
        "GET",
        "/api/s/{site}/stat/sysinfo",
        "Network application version, to notice upgrades",
        needs=("data[].version",),
    ),
    Endpoint(
        "app_usage",
        "GET",
        "/v2/api/site/{site}/traffic",
        "Bytes by device and app in a time window",
        params=lambda start, end: {**_window(start, end), "includeUnidentified": "true"},
        needs=(
            "client_usage_by_app[].client.mac",
            f"{_USAGE}.application",
            f"{_USAGE}.category",
            f"{_USAGE}.bytes_received",
            f"{_USAGE}.bytes_transmitted",
        ),
    ),
    Endpoint(
        "clients",
        "GET",
        "/api/s/{site}/stat/sta",
        "Connected clients: Wi-Fi experience, signal, retries, and which are phones",
        needs=(
            "data[].mac",
            "data[].satisfaction",
            "data[].signal",
            "data[].dev_family",
            "data[].first_seen",
        ),
    ),
    Endpoint(
        "health",
        "GET",
        "/api/s/{site}/stat/health",
        "Internet availability per monitor, VPN users",
        needs=(
            "data[].subsystem",
            "data[].uptime_stats.WAN.availability",
            "data[].uptime_stats.WAN.monitors[].availability",
            "data[].remote_user_num_active",
        ),
    ),
    Endpoint(
        "dashboard",
        "GET",
        "/v2/api/site/{site}/aggregated-dashboard",
        "Packet loss, peak latency, Wi-Fi airtime and interference",
        params=_window,
        needs=(
            f"{_WAN}.avg_packet_loss_pct",
            f"{_WAN}.max_latency_ms",
            "radio_activity.activity_by_radio.ng.summary.avg_total_cu_pct",
            "radio_activity.activity_by_radio.ng.summary.avg_interf_cu_pct",
        ),
    ),
    Endpoint(
        "blocked_flows",
        "POST",
        "/v2/api/site/{site}/traffic-flows",
        "Connections the firewall blocked (allowed ones aren't logged here)",
        body=_search(5000),
        check_window_s=3600,
        needs=(
            "total_element_count",
            "data[].action",
            "data[].risk",
            "data[].policies[].name",
        ),
    ),
    Endpoint(
        "admin_log",
        "POST",
        "/v2/api/site/{site}/system-log/all",
        "Latest admin login",
        body=_search(1, events=["ADMIN_ACCESS"]),
        check_window_s=30 * 86400,
        needs=("data[].timestamp", "data[].parameters"),
    ),
    Endpoint(
        "vpn_log",
        "POST",
        "/v2/api/site/{site}/system-log/all",
        "Latest VPN connection",
        body=_search(1, events=["VPN_CLIENT_CONNECTED"]),
        check_window_s=30 * 86400,
        needs=("data[].timestamp", "data[].parameters"),
    ),
    Endpoint(
        "log_counts",
        "POST",
        "/v2/api/site/{site}/system-log/count",
        "Number of console events by category",
        body=lambda start, end: {"timestampFrom": start, "timestampTo": end},
        check_window_s=86400,
        needs=("categories[].name", "categories[].count"),
    ),
    Endpoint(
        "warnings",
        "GET",
        "/v2/api/site/{site}/warnings",
        "Rogue DHCP servers and rogue clients",
        needs=("rogue_dhcps", "rogue_clients"),
    ),
)


def _by_name(entries: tuple[Endpoint, ...]) -> dict[str, tuple[Endpoint, ...]]:
    names = dict.fromkeys(e.name for e in entries)
    return {
        name: tuple(
            sorted(
                (e for e in entries if e.name == name),
                key=lambda e: version_key(e.since),
                reverse=True,
            )
        )
        for name in names
    }


ENDPOINTS = _by_name(_ENDPOINTS)  # name -> entries, newest first


def endpoint(name: str, version: str) -> Endpoint:
    for entry in ENDPOINTS[name]:
        if version_key(entry.since) <= version_key(version):
            return entry
    raise UnsupportedVersion(f"{name} is not supported on UniFi Network {version}")
