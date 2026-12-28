"""Read-only client for the UniFi console's private API (no Home Assistant imports)."""

from __future__ import annotations

import asyncio
import hashlib
import ssl
import time
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from .endpoints import ENDPOINTS, Endpoint, UnsupportedVersion, endpoint

NETWORK = "/proxy/network"
LOGIN_PAUSE_S = 120  # after the console says there were too many logins


class UnifiError(Exception):
    """The console could not be reached or answered unexpectedly."""


class UnifiAuthError(UnifiError):
    """The console rejected the login."""


class UnifiCertificateError(UnifiError):
    """The certificate is neither publicly trusted nor the pinned one."""


class UnifiUnsupportedError(UnifiError):
    """This console's version is too old for what was asked."""


class UnifiEndpointError(UnifiError):
    """One endpoint failed; it may have moved or changed."""

    def __init__(self, name: str, status: int) -> None:
        super().__init__(f"{name}: HTTP {status}")
        self.status = status


async def get_fingerprint(url: str) -> str:
    """Return the SHA-256 fingerprint of the console's certificate, unverified."""
    parts = urlsplit(url)
    try:
        pem = await asyncio.to_thread(
            ssl.get_server_certificate, (parts.hostname, parts.port or 443), timeout=10
        )
    except (OSError, ValueError) as err:
        raise UnifiError(f"Could not read the certificate: {type(err).__name__}") from err
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()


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
        self.version: str | None = None  # of UniFi Network, as last seen
        self._logged_in = False
        self._rejected = False
        self._paused_until = 0.0
        self._logins = 0
        self._login_lock = asyncio.Lock()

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
            raise UnifiCertificateError("The console's certificate changed") from err
        except aiohttp.ClientConnectorCertificateError as err:
            raise UnifiCertificateError("The console's certificate isn't trusted") from err
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
            raise UnifiError(f"{method} {path}: {type(err).__name__}") from err

    async def login(self) -> None:
        if self._rejected:  # don't lock the account by repeating a bad login
            raise UnifiAuthError("The console rejected the login")
        if time.monotonic() < self._paused_until:
            raise UnifiError("Waiting: the console refused more logins for now")
        status, _ = await self._request("POST", "/api/auth/login", json=self._login_body)
        if status == 429:
            self._paused_until = time.monotonic() + LOGIN_PAUSE_S
        if status in (401, 403):
            self._rejected = True
            raise UnifiAuthError("The console rejected the login")
        if status != 200:
            raise UnifiError(f"Login: HTTP {status}")
        self._logged_in = True
        self._logins += 1

    async def _renew(self, seen: int) -> None:
        """Log in, unless another request already did since `seen`."""
        async with self._login_lock:
            if self._logins == seen:
                await self.login()

    async def fetch(self, name: str, window_s: int = 3600, start_ms: int | None = None) -> Any:
        """Fetch a registered endpoint, logging in again once if the session expired.

        A fixed start_ms turns windowed totals into counters that only grow.
        """
        if name not in ENDPOINTS:
            raise KeyError(name)
        if name == "sysinfo":
            return await self._sysinfo()
        if self.version is None:
            await self._sysinfo()
        end = int(time.time() * 1000)
        start = end - window_s * 1000 if start_ms is None else start_ms
        try:
            entry = endpoint(name, self.version)
        except UnsupportedVersion as err:
            raise UnifiUnsupportedError(str(err)) from err
        return await self._send(entry, start, end)

    async def _sysinfo(self) -> Any:
        """This tells the version, so it has to work before the version is known."""
        entries = ENDPOINTS["sysinfo"]
        for entry in entries:
            try:
                data = await self._send(entry, 0, 0)
            except UnifiEndpointError as err:
                if entry is entries[-1] or err.status >= 500:
                    raise
            else:
                try:
                    self.version = data["data"][0]["version"]
                except (KeyError, IndexError, TypeError) as err:
                    raise UnifiError("The console didn't report its version") from err
                return data
        raise AssertionError("sysinfo has no entries")

    async def _send(self, entry: Endpoint, start: int, end: int) -> Any:
        kwargs: dict[str, Any] = {}
        if entry.params:
            kwargs["params"] = entry.params(start, end)
        if entry.body:
            kwargs["json"] = entry.body(start, end)
        path = NETWORK + entry.path.format(site=self._site)

        if not self._logged_in:
            await self._renew(0)
        seen = self._logins
        status, data = await self._request(entry.method, path, **kwargs)
        if status == 401:
            await self._renew(seen)
            status, data = await self._request(entry.method, path, **kwargs)
        if status != 200:
            raise UnifiEndpointError(entry.name, status)
        return entry.adapt(data) if entry.adapt else data
