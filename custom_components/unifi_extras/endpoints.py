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
            "clients",
            "GET",
            "/api/s/{site}/stat/sta",
            "Connected clients and their byte counters",
            needs=("data[].mac",),
        ),
        Endpoint(
            "app_usage",
            "GET",
            "/v2/api/site/{site}/traffic",
            "Bytes by app in a time window",
            params=lambda start, end: {
                "start": str(start),
                "end": str(end),
                "includeUnidentified": "true",
            },
        ),
        Endpoint(
            "client_dpi",
            "POST",
            "/api/s/{site}/stat/stadpi",
            "Older per-client app counters",
            body=lambda start, end: {"type": "by_app"},
        ),
        Endpoint(
            "flows",
            "POST",
            "/v2/api/site/{site}/traffic-flows",
            "Flow log search; reported to list completed flows only",
            body=lambda start, end: {
                "timestampFrom": start,
                "timestampTo": end,
                "pageNumber": 0,
                "pageSize": 100,
            },
        ),
    )
}
