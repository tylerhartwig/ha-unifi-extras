# UniFi Extras for Home Assistant

Brings useful data from a UniFi console into Home Assistant that the official
integration and documented APIs leave out. It complements the official UniFi
integration; anything that one already provides stays there.

**Status: discovery.** There is no installable integration yet. The console API is
undocumented, so its real behaviour is measured before entities are built.

## Features

None are built yet. "Data confirmed" means the console returns it and the fields hold real values.

| Feature | Possible sensors | Endpoint | Status |
|---|---|---|---|
| App activity | Traffic per selected app and device, up and down | `app_usage` | data confirmed; in-use vs idle levels still to measure |
| Internet quality | Latency and availability per monitor, packet loss, peak latency | `health`, `dashboard` | data confirmed |
| Wi-Fi experience | Experience score, signal and retries per selected device | `clients` | data confirmed |
| Wi-Fi airtime | Airtime use and interference per band | `dashboard` | data confirmed |
| Firewall | Connections blocked, by policy and risk | `blocked_flows` | data confirmed |
| Console log | Last admin login, VPN connections, events by category | `system_log` | data confirmed |
| VPN | Users connected | `health` | field present; only seen at 0 |
| Network warnings | Rogue DHCP servers and clients | `warnings` | field present; only seen empty |

## Design rules

- **Sensors only.** The integration reports what the console measures. It has no
  automations, actions or events, and doesn't interpret: thresholds and meaning
  ("in a meeting", "watching TV") belong in Home Assistant templates and automations.
- **Opt-in.** Nothing is reported for a device or app you didn't select.
- **Independent features.** Each feature should use only the endpoints it needs, so an upgrade that breaks one
  endpoint makes only that feature unavailable.
- **No guessing.** When the console can't be read, sensors are unavailable, not zero.

## Endpoints

Observed on UniFi Network 11.1.65 (UDR7), December 2026.

| Name | Observed behaviour |
|---|---|
| `app_usage` | Per device and app. Totals refresh about every 30-45 s, and a 60 MB test download showed up after about 30 s. Totals for a window with a fixed start only grow, so differences give a rate. Windows snap to 5-minute blocks. `activity_seconds` is the console's own estimate and is sometimes missing. |
| `clients` | Byte counters refresh together with `app_usage`. |
| `health` | `uptime_stats.WAN` has latency and availability for each monitor. |
| `dashboard` | 5-minute history. Always pass a window: the default response is about 480 KB. |
| `blocked_flows` | Only blocked connections were logged here, so it says nothing about app use. |
| `system_log` | Newest first, filtered by time. |
| `warnings`, `sysinfo` | As named. |

- **History:** the console keeps 5-minute data for 24 hours, hourly for 7 days and daily for 90 days.
- **App ids:** `category << 16 | application`. `apps.json` maps them to names, taken from the console's web UI.
- **An app being present doesn't mean it's in use.** Idle devices show small, regular traffic for some apps
  (a smart display showed Google Meet all week). Use the rate.

Tried and not used: `app-traffic-rate` (5-minute steps, and its app filter was rejected), `stat/stadpi` (empty),
`ports/port-anomalies`, `wan-slas` and the `history/timeline` endpoints (empty on this console). The documented
app list (`integration/v1/dpi/applications`) rejects a user login; it probably needs an API key.

`endpoints.py` lists every data request the client can make. `contracts/` holds the fields and types each
one returned, without values.

## Development

```sh
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python -r requirements_test.txt
cp .env.example .env                       # local, view-only UniFi account

.venv/bin/python -m pytest                 # fake console, no network
.venv/bin/python scripts/probe.py --help   # explore the real console, read-only
.venv/bin/python scripts/ui_code.py --help # search the console's own web code
.venv/bin/python -m pytest -m live         # is the real console unchanged?
```

Skills for Claude Code are in `.claude/skills/`: `unifi-reverse-engineer` and
`unifi-upgrade-check`. Never commit `captures/` or HAR files.
