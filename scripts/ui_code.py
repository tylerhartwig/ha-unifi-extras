#!/usr/bin/env python3
"""Download the Network app's own web code: the best documentation there is.

  ui_code.py fetch         save all UI files to captures/ui/ (~36 MB, a minute or so)
  ui_code.py paths         list the API paths the UI knows
  ui_code.py grep REGEX    show matches with context
  ui_code.py apps          rebuild custom_components/unifi_extras/apps.json (app id -> name)

Only `fetch` contacts the console, and only to GET static files.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import re
import sys

import aiohttp

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts import probe  # noqa: E402

UI = ROOT / "captures" / "ui"
APPS = ROOT / "custom_components" / "unifi_extras" / "apps.json"
MANAGE = "/proxy/network/manage/"


def chunk_files(entry: str) -> list[str]:
    """Read webpack's chunk map: `.u=e=>({id:"name"}[e]||e)+"."+{id:"hash"}[e]+".js"`."""
    start = entry.index(".u=")
    segment = entry[start : entry.index('.js"', start)]
    maps = [
        dict(re.findall(r'"?([\w-]+)"?:"([^"]*)"', m))
        for m in re.findall(r'\{((?:["\w-]+:"[^"]*",?)+)\}', segment)
    ]
    names, hashes = (maps[0] if len(maps) > 1 else {}), maps[-1]
    return [f"{names.get(k, k)}.{h}.js" for k, h in hashes.items()]


def parse_apps(code: str) -> dict[int, str]:
    """Ids are category << 16 | application, matching the traffic endpoints."""
    found = re.findall(r'(\d+):\{name:("(?:[^"\\]|\\.)*"),category_id:\d+\}', code)
    return {int(k): json.loads(v) for k, v in found}


async def fetch() -> int:
    env = probe.load_env()
    probe.need(env, "UNIFI_URL", "UNIFI_USER", "UNIFI_PASSWORD")
    UI.mkdir(parents=True, exist_ok=True)
    async with probe.new_session() as session:
        client = probe.make_client(session, env)
        await client.login()

        async def text(path: str) -> str:
            async with session.get(client._url + MANAGE + path, ssl=client._ssl) as resp:
                body = (await resp.read()).decode("utf-8", "replace")
            if resp.status != 200 or (path.endswith(".js") and body.lstrip().startswith("<")):
                raise probe.UnifiError(f"{path}: not found; the UI's layout may have changed")
            return body

        build = re.search(r"angular/(\w+)/js", await text("default/dashboard")).group(1)
        index = await text(f"angular/{build}/js/index.js")
        entry_name = re.search(r'"(swai\.[0-9a-f]+\.js)"', index).group(1)
        entry = await text(f"react/js/{entry_name}")
        files = chunk_files(entry)
        for old in UI.glob("*.js"):
            old.unlink()
        (UI / entry_name).write_text(entry)
        gate, missing = asyncio.Semaphore(4), []

        async def save(name: str) -> None:
            async with gate:
                try:
                    (UI / name).write_text(await text(f"react/js/{name}"))
                except probe.UnifiError:
                    missing.append(name)

        await asyncio.gather(*(save(f) for f in files))
    print(f"Saved {len(files) + 1 - len(missing)} files, {len(missing)} missing")
    return 0


def code() -> str:
    if not (files := sorted(UI.glob("*.js"))):
        sys.exit("No UI code yet; run fetch first")
    return "\n".join(f.read_text() for f in files)


def paths() -> int:
    text = code()
    helpers = {
        "/v2/api/site/{site}/": "T7",
        "/api/s/{site}/": "C1",
    }
    print("Helper names are minified and may change with an upgrade; see the skill.")
    for prefix, helper in helpers.items():
        for path in sorted(set(re.findall(rf'\.{helper}\)\(["`]([^"`]+)["`]\)', text))):
            print(prefix + path)
    return 0


def grep(pattern: str) -> int:
    seen = set()
    text = code()
    for m in re.finditer(pattern, text):
        snippet = text[max(0, m.start() - 150) : m.end() + 250].replace("\n", " ")
        if snippet not in seen:
            seen.add(snippet)
            print(snippet, end="\n\n")
        if len(seen) >= 15:
            print("(stopped at 15 matches)")
            break
    return 0


def apps() -> int:
    table = parse_apps(code())
    if len(table) < 1000:
        sys.exit(f"Only {len(table)} apps found; the UI's format may have changed. Not saved.")
    old = {int(k): v for k, v in json.loads(APPS.read_text()).items()} if APPS.exists() else {}
    APPS.write_text(json.dumps(dict(sorted(table.items())), indent=0, ensure_ascii=False) + "\n")
    changed = sum(old.get(k) != v for k, v in table.items())
    print(f"{len(table)} apps; {changed} new or renamed, {len(old.keys() - table.keys())} gone")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("fetch", "paths", "apps"):
        sub.add_parser(name)
    sub.add_parser("grep").add_argument("pattern")
    args = parser.parse_args()
    if args.command == "grep":
        return grep(args.pattern)
    if args.command == "fetch":
        try:
            return asyncio.run(fetch())
        except (probe.UnifiError, aiohttp.ClientError) as err:
            print(f"Error: {err}", file=sys.stderr)
            return 3
    return {"paths": paths, "apps": apps}[args.command]()


if __name__ == "__main__":
    sys.exit(main())
