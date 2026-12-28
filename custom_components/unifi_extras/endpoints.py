"""Every console request this project may make. The client refuses anything else.

All of these are undocumented. `needs` lists the response fields the integration
relies on, as shape paths (see shape.py). Losing one is a breaking change; any
other difference is only reported.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Endpoint:
    name: str
    method: str  # POST is used by some read-only searches
    path: str  # below /proxy/network; {site} is filled in
    purpose: str
    params: Callable[[int, int], dict[str, str]] | None = None  # (start_ms, end_ms)
    body: Callable[[int, int], dict] | None = None
    needs: tuple[str, ...] = ()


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

ENDPOINTS: dict[str, Endpoint] = {
    e.name: e
    for e in (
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
            "Connected clients: Wi-Fi experience, signal, retries",
            needs=("data[].mac", "data[].satisfaction", "data[].signal"),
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
            needs=("data[].timestamp", "data[].parameters"),
        ),
        Endpoint(
            "vpn_log",
            "POST",
            "/v2/api/site/{site}/system-log/all",
            "Latest VPN connection",
            body=_search(1, events=["VPN_CLIENT_CONNECTED"]),
            needs=("data[].timestamp", "data[].parameters"),
        ),
        Endpoint(
            "log_counts",
            "POST",
            "/v2/api/site/{site}/system-log/count",
            "Number of console events by category",
            body=lambda start, end: {"timestampFrom": start, "timestampTo": end},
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
}
