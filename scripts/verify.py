#!/usr/bin/env python3
"""Test every assumption about the real console, for unattended use after an update.

Runs the offline tests, then the live ones, and writes the details to
captures/verify.txt (private: it can contain values from your network).

Exit codes: 0 = everything holds, 1 = an assumption failed, 3 = could not tell
(console unreachable, login or certificate rejected, or our own setup is broken).
"""

from __future__ import annotations

import asyncio
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts import probe  # noqa: E402

REPORT = ROOT / "captures" / "verify.txt"


async def reach() -> str:
    env = probe.load_env()
    probe.need(env, "UNIFI_URL", "UNIFI_USER", "UNIFI_PASSWORD")
    async with probe.new_session() as session:
        client = probe.make_client(session, env)
        await client.fetch("sysinfo")
        return client.version


def run(*args: str) -> tuple[int, str]:
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=short", "--show-capture=stdout", "-rfEs", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=600,
    )
    return done.returncode, done.stdout


def main() -> int:
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.unlink(missing_ok=True)
    try:
        version = asyncio.run(reach())
    except (probe.UnifiEndpointError, probe.UnifiUnsupportedError) as err:
        # It answers, but not even the version request works any more.
        REPORT.write_text(f"The version request failed: {err}\n")
        print(f"FAILED: {err}")
        return 1
    except probe.UnifiError as err:
        print(f"Could not check: {err}")
        return 3

    code, output = run()
    if code:
        REPORT.write_text(output)
        print("Could not check: our own offline tests fail")
        return 3
    code, output = run("-m", "live")
    REPORT.write_text(f"UniFi Network {version}\n\n{output}")
    known = "tested before" if version in probe.TESTED_VERSIONS else "new to us"
    summary = output.strip().splitlines()[-1].strip("= ")
    print(f"UniFi Network {version} ({known}): {summary}")
    # Names only: the details can hold private values.
    for kind, name in re.findall(r"^(FAILED|ERROR) \S+::(\w+)", output, re.M):
        print(f"{kind}: {name}")
    if "HTTP 429" in output or "refused more logins" in output:
        print("Could not check: the console refused more logins for now")
        return 3
    return {0: 0, 1: 1}.get(code, 3)


if __name__ == "__main__":
    sys.exit(main())
