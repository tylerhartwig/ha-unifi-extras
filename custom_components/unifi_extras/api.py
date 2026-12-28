"""Read-only client for the UniFi console's private API (no Home Assistant imports)."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import aiohttp

from .endpoints import ENDPOINTS

NETWORK = "/proxy/network"


class UnifiError(Exception):
    """The console could not be reached or answered unexpectedly."""


class UnifiAuthError(UnifiError):
    """The console rejected the login."""


class UnifiEndpointError(UnifiError):
    """One endpoint failed; it may have moved or changed."""

    def __init__(self, name: str, status: int) -> None:
        super().__init__(f"{name}: HTTP {status}")
        self.status = status


class UnifiClient:
    def __init__(
        self,
        session: aiohttp.ClientSession,
        url: str,
        username: str,
        password: str,
        fingerprint: str = "",
        site: str = "default",
    ) -> None:
        """Without a certificate fingerprint, normal TLS verification applies.

        The session needs a cookie jar that accepts IP addresses (unsafe=True).
        """
        self._session = session
        self._url = url.rstrip("/")
        self._login_body = {"username": username, "password": password}
        self._ssl: Any = (
            aiohttp.Fingerprint(bytes.fromhex(fingerprint.replace(":", ""))) if fingerprint else True
        )
        self._site = site
        self._csrf: str | None = None
        self._logged_in = False

    async def _request(self, method: str, path: str, **kwargs: Any) -> tuple[int, Any]:
        headers = {"X-CSRF-Token": self._csrf} if self._csrf else {}
        try:
            async with self._session.request(
                method,
                self._url + path,
                ssl=self._ssl,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=20),
                allow_redirects=False,
                **kwargs,
            ) as resp:
                self._csrf = (
                    resp.headers.get("X-Updated-CSRF-Token")
                    or resp.headers.get("X-CSRF-Token")
                    or self._csrf
                )
                if resp.status != 200:
                    return resp.status, None
                return 200, await resp.json(content_type=None)
        except aiohttp.ServerFingerprintMismatch as err:
            raise UnifiError("The console's certificate changed; check it and pin it again") from err
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
            raise UnifiError(f"{method} {path}: {type(err).__name__}") from err

    async def login(self) -> None:
        status, _ = await self._request("POST", "/api/auth/login", json=self._login_body)
        if status in (401, 403):
            raise UnifiAuthError("The console rejected the login")
        if status != 200:
            raise UnifiError(f"Login: HTTP {status}")
        self._logged_in = True

    async def fetch(self, name: str, window_s: int = 3600, start_ms: int | None = None) -> Any:
        """Fetch a registered endpoint, logging in again once if the session expired.

        A fixed start_ms turns windowed totals into counters that only grow.
        """
        endpoint = ENDPOINTS[name]
        end = int(time.time() * 1000)
        start = end - window_s * 1000 if start_ms is None else start_ms
        kwargs: dict[str, Any] = {}
        if endpoint.params:
            kwargs["params"] = endpoint.params(start, end)
        if endpoint.body:
            kwargs["json"] = endpoint.body(start, end)
        path = NETWORK + endpoint.path.format(site=self._site)

        fresh = not self._logged_in
        if fresh:
            await self.login()
        status, data = await self._request(endpoint.method, path, **kwargs)
        if status == 401 and not fresh:
            await self.login()
            status, data = await self._request(endpoint.method, path, **kwargs)
        if status != 200:
            raise UnifiEndpointError(name, status)
        return data
