---
name: unifi-reverse-engineer
description: Find, understand and record undocumented UniFi console endpoints for this integration. Use when adding a data source, when a UniFi upgrade broke one, or when a response field's meaning is unclear.
---

# Reverse engineer a UniFi endpoint

Run commands from the repo root with `.venv/bin/python`. Credentials: `.env` or `../.env`.

## Rules
- Reads only, with the view-only account. Never replay a request that changes something, even to test it.
- Some reads are POST searches. Send one only after the web UI's code shows it loading a page's data.
- `captures/` and `*.har` hold MACs, hostnames, browsing data and session cookies. Never commit them, paste them into chat or an issue, or send them to a web service.
- Mark what you observed and what you assume. Community docs are leads, not proof.

## Steps
0. **Check it's needed.** If the official Home Assistant UniFi integration or UniFi's documented API has the
   data, use that instead.
1. **Find it** in the web UI's own code, the best documentation there is:
   - `scripts/ui_code.py fetch`, then `paths` lists about 300 API paths and `grep REGEX` shows how one is called:
     GET or POST, parameters, body field names.
   - Paths are built by small helpers (`T7("traffic")` is `/v2/api/site/{site}/traffic`, `C1("stat/health")` is
     `/api/s/{site}/stat/health`). The names are minified. If `paths` comes back empty after an upgrade, grep for
     a known path such as `"traffic-flows"` to find the new names, and update `paths()`.
   - Module numbers (`r(265955)`) link the code: grep `265955\(` to find a definition.
   - Skip anything that acts (`cmd/`, `ping-start`, `quick-scan`, `apply`, `restart`, `reset`) or may return
     secrets (`get/setting`, `wlan/enriched-configuration`, `wireguard/users`, VPN configuration).
   - If the code isn't enough, ask the user for a HAR of the page, saved in `captures/`. `scripts/probe.py har FILE`
     lists endpoints we don't know. Skip its headers and cookies.
2. **Register it** in `custom_components/unifi_extras/endpoints.py`. Leave `needs` empty for now. If only newer versions have it,
   set `since` and keep the older entry (see the notes at the top of that file).
3. **Capture it:** `scripts/probe.py capture NAME`. Read the shape first, then single records.
4. **Work out meaning by experiment.** Change one thing in the real world and see which field moves.
   `scripts/probe.py watch` records every endpoint over time. Have the user note when they did what. Answer:
   - How long after the event does the data change, both when it starts and when it stops?
   - What does it look like when nothing is happening?
   - Is it per device? Are counters totals or per window? Is direction from the client's or console's side?

   For app activity, compare each app in real use with the same app idle in the background, and try
   different kinds of app: a call (joining, muting, camera off, leaving), video streaming, a game.
   Note the idle and in-use levels in the README, to help people choose thresholds. The integration itself
   only provides sensors: thresholds, meaning and behaviour belong in Home Assistant.
5. **Set `needs`** to only the fields the code reads.
6. **Record it:** `scripts/probe.py learn NAME`. Review `contracts/<version>/NAME.json`: it should hold field names
   and types only. If a key is really data (a hostname, an SSID), add a pattern to `_DYNAMIC_KEYS` in
   `shape.py` and learn again.
7. **Write it down** in the README: observed behaviour, delay and version in the endpoint table, and its
   sensors in the sensor table.
8. Add tests using invented data in the observed shape, never a real capture. Add a test to `tests/test_live.py`
   for each thing you now assume about it (units, order, direction, range).
