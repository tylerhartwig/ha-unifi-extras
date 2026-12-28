#!/usr/bin/env python3
"""Explore and verify the console endpoints. Only sends the reads in endpoints.py.

  probe.py pin                  print the console's certificate fingerprint
  probe.py capture [NAME...]    save raw responses to captures/ (private)
  probe.py learn [NAME...]      save response shapes to contracts/<version>/ (no values)
  probe.py check [-v]           compare the live console with contracts/
  probe.py watch [-i 15]        record while using an app, to measure delay and signal
  probe.py har FILE             list endpoints in a browser HAR we don't know yet

check exits 0 = OK, 1 = broken, 2 = inconclusive (no data to judge by),
3 = could not run (login, certificate, network or settings).
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit

import aiohttp

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from custom_components.unifi_extras.api import (  # noqa: E402
    NETWORK,
    UnifiAuthError,
    UnifiClient,
    UnifiEndpointError,
    UnifiError,
    UnifiUnsupportedError,
    get_fingerprint,
)
from custom_components.unifi_extras.endpoints import (  # noqa: E402
    ENDPOINTS,
    TESTED_VERSIONS,
    endpoint,
    version_key,
)
from custom_components.unifi_extras.shape import compare, shape  # noqa: E402

CAPTURES, CONTRACTS = ROOT / "captures", ROOT / "contracts"


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for file in (ROOT.parent / ".env", ROOT / ".env"):
        if file.exists():
            for line in file.read_text().splitlines():
                key, sep, value = line.partition("=")
                if sep and key.strip().startswith("UNIFI_") and value.strip():
                    env[key.strip()] = value.strip().strip("\"'")
    env.update({k: v for k, v in os.environ.items() if k.startswith("UNIFI_") and v})
    return env


def need(env: dict[str, str], *keys: str) -> None:
    if missing := [k for k in keys if not env.get(k)]:
        print(f"Missing in .env: {', '.join(missing)} (see .env.example)", file=sys.stderr)
        sys.exit(3)


def make_client(session: aiohttp.ClientSession, env: dict[str, str]) -> UnifiClient:
    return UnifiClient(
        session,
        env["UNIFI_URL"],
        env["UNIFI_USER"],
        env["UNIFI_PASSWORD"],
        env.get("UNIFI_FINGERPRINT", ""),
        env.get("UNIFI_SITE", "default"),
    )


def new_session() -> aiohttp.ClientSession:
    return aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True))


def pin(env: dict[str, str]) -> int:
    print(asyncio.run(get_fingerprint(env["UNIFI_URL"])))
    return 0


async def capture(client: UnifiClient, names: list[str]) -> int:
    CAPTURES.mkdir(exist_ok=True)
    failed = 0
    for name in names or ENDPOINTS:
        try:
            data = await client.fetch(name)
        except UnifiEndpointError as err:
            print(f"{name}: failed, HTTP {err.status}")
            failed = 1
            continue
        file = CAPTURES / f"{name}-{datetime.now():%Y%m%d-%H%M%S}.json"
        file.write_text(json.dumps(data, indent=1))
        print(f"{name}: {len(shape(data))} fields -> {file.relative_to(ROOT)}")
    return failed


def baseline_for(version: str) -> Path | None:
    """The saved shapes for this version, or else for the closest older (or oldest) one."""
    saved = sorted((d for d in CONTRACTS.iterdir() if d.is_dir()), key=lambda d: version_key(d.name))
    older = [d for d in saved if version_key(d.name) <= version_key(version)]
    return older[-1] if older else saved[0] if saved else None


async def learn(client: UnifiClient, names: list[str]) -> int:
    await client.fetch("sysinfo")
    folder = CONTRACTS / client.version
    folder.mkdir(parents=True, exist_ok=True)
    result = 0
    for name in names or ENDPOINTS:
        now = shape(await client.fetch(name, ENDPOINTS[name][0].check_window_s))
        if missing := [p for p in endpoint(name, client.version).needs if p not in now]:
            print(f"{name}: not saved, needed fields missing: {', '.join(missing)}")
            result = 1
            continue
        (folder / f"{name}.json").write_text(json.dumps(now, indent=1) + "\n")
        print(f"{name}: {len(now)} fields saved for {client.version}; review before committing")
    if client.version not in TESTED_VERSIONS:
        print(f"Add {client.version!r} to TESTED_VERSIONS once `scripts/verify.py` passes.")
    return result


async def check(client: UnifiClient, verbose: bool = False) -> int:
    await client.fetch("sysinfo")
    base = baseline_for(client.version)
    print(f"UniFi Network {client.version}, compared with {base.name if base else 'nothing'}")
    results = set()
    for name in ENDPOINTS:
        file = base / f"{name}.json" if base else None
        known = json.loads(file.read_text()) if file and file.exists() else {}
        try:
            now = shape(await client.fetch(name, ENDPOINTS[name][0].check_window_s))
            drift = compare(known, now, endpoint(name, client.version).needs)
        except (UnifiEndpointError, UnifiUnsupportedError) as err:
            print(f"BROKEN        {err}")
            results.add("BROKEN")
            continue
        results.add(drift.status)
        print(f"{drift.status:<13} {name}{'' if known else ' (no baseline yet)'}")
        for line in drift.broken + drift.unknown:
            print(f"    ! {line}")
        notes = drift.notes if known else []
        if notes and not verbose:
            print(f"    - {len(notes)} other differences (-v lists them)")
        for line in notes if verbose else ():
            print(f"    - {line}")
    return 1 if "BROKEN" in results else 2 if "INCONCLUSIVE" in results else 0


async def watch(client: UnifiClient, interval: int) -> int:
    """Log every endpoint; analyse the file afterwards against when the app was used."""
    CAPTURES.mkdir(exist_ok=True)
    file = CAPTURES / f"watch-{datetime.now():%Y%m%d-%H%M%S}.jsonl"
    names = [n for n in ENDPOINTS if n != "sysinfo"]
    last: dict[str, str] = {}
    start = int(time.time() * 1000) - 900_000
    print(f"Recording to {file.relative_to(ROOT)}; Ctrl+C to stop")
    with file.open("a") as out:
        while True:
            changed = []
            for name in names:
                try:
                    data = await client.fetch(name, start_ms=start)
                except UnifiAuthError:
                    raise
                except UnifiError as err:
                    data = {"_error": str(err)}
                stamp = datetime.now().isoformat(timespec="seconds")
                out.write(json.dumps({"at": stamp, "endpoint": name, "data": data}) + "\n")
                text = json.dumps(data, sort_keys=True)
                if "_error" in data:
                    changed.append(f"{name}(error)")
                elif last.get(name) != text:
                    changed.append(name)
                last[name] = text
            out.flush()
            print(f"{datetime.now():%H:%M:%S} changed: {', '.join(changed) or 'nothing'}")
            await asyncio.sleep(interval)


def har(path: str) -> int:
    known = {
        (e.method, re.sub(r"\\\{site\\\}", "[^/]+", re.escape(NETWORK + e.path)))
        for entries in ENDPOINTS.values()
        for e in entries
    }
    seen = set()
    for entry in json.loads(Path(path).read_text())["log"]["entries"]:
        method, url = entry["request"]["method"], urlsplit(entry["request"]["url"]).path
        if url.startswith(NETWORK) and "/api/" in url:
            if not any(method == m and re.fullmatch(rx, url) for m, rx in known):
                seen.add(f"{method:<6} {url}")
    print("\n".join(sorted(seen)) or "Nothing new")
    return 0


async def run(args: argparse.Namespace, env: dict[str, str]) -> int:
    async with new_session() as session:
        client = make_client(session, env)
        if args.command == "capture":
            return await capture(client, args.names)
        if args.command == "learn":
            return await learn(client, args.names)
        if args.command == "check":
            return await check(client, args.verbose)
        return await watch(client, args.interval)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("pin")
    sub.add_parser("check").add_argument("-v", "--verbose", action="store_true")
    sub.add_parser("capture").add_argument("names", nargs="*", metavar="NAME")
    sub.add_parser("learn").add_argument("names", nargs="*", metavar="NAME")
    sub.add_parser("watch").add_argument("-i", "--interval", type=int, default=15)
    sub.add_parser("har").add_argument("file")
    args = parser.parse_args()
    if args.command == "har":
        return har(args.file)
    if args.command in ("capture", "learn") and (bad := set(args.names) - set(ENDPOINTS)):
        parser.error(f"unknown endpoint: {', '.join(sorted(bad))}")
    env = load_env()
    need(env, "UNIFI_URL")
    if args.command == "pin":
        return pin(env)
    need(env, "UNIFI_USER", "UNIFI_PASSWORD")
    try:
        return asyncio.run(run(args, env))
    except UnifiError as err:
        print(f"Error: {err}", file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
