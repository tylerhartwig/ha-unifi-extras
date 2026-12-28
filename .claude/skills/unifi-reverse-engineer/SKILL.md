---
name: unifi-reverse-engineer
description: Find, understand and record undocumented UniFi console endpoints for this integration. Use when adding a data source, when a UniFi upgrade broke one, or when a response field's meaning is unclear.
---

# Reverse engineer a UniFi endpoint

Run commands from the repo root with `.venv/bin/python`. Credentials: `.env` or `../.env`.

## Rules
- Reads only, with the view-only account. Never replay a request that changes something, even to test it.
- Some reads are POST searches. Add one only after seeing the web UI use it to load a page.
- `captures/` and `*.har` hold MACs, hostnames, browsing data and session cookies. Never commit them, paste them into chat or an issue, or send them to a web service.
- Mark what you observed and what you assume. Community docs are leads, not proof.

## Steps
0. **Check it's needed.** If the official Home Assistant UniFi integration or UniFi's documented API has the
   data, use that instead.
1. **Find it.** The web UI is the best documentation. Ask the user to open the page showing the data with
   browser dev tools on Network, then save a HAR to `captures/`. `scripts/probe.py har FILE` lists the
   endpoints we don't know. Look at one request's body in the HAR only as needed; skip headers and cookies.
2. **Register it** in `custom_components/unifi_extras/endpoints.py`. Leave `needs` empty for now.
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
6. **Record it:** `scripts/probe.py learn NAME`. Review `contracts/NAME.json`: it should hold field names
   and types only. If a key is really data (a hostname, an SSID), add a pattern to `_DYNAMIC_KEYS` in
   `shape.py` and learn again.
7. **Write it down** in the README: observed behaviour, delay and version in the endpoint table, and which
   feature uses it in the feature table.
8. Add tests using invented data in the observed shape, never a real capture.
