# UniFi Extras for Home Assistant

Brings useful data from a UniFi console into Home Assistant that the official
integration and documented APIs leave out. It complements the official UniFi
integration; anything that one already provides stays there.

**Status: discovery.** There is no installable integration yet. The console API is
undocumented, so its real behaviour is measured before entities are built.

## Features

| Feature | What it does | Endpoints | Status |
|---|---|---|---|
| App activity | Traffic by app and device (Zoom, Netflix, a game, ...), with nothing installed on the device | `clients`, `app_usage`, `client_dpi`, `flows` | measuring |

## Design rules

- **Sensors only.** The integration reports what the console measures. It has no
  automations, actions or events, and doesn't interpret: thresholds and meaning
  ("in a meeting", "watching TV") belong in Home Assistant templates and automations.
- **Opt-in.** Nothing is reported for a device or app you didn't select.
- **Independent features.** Each feature should use only the endpoints it needs, so an upgrade that breaks one
endpoint makes only that feature unavailable.
- **No guessing.** When the console can't be read, sensors are unavailable, not zero.

## Endpoints

| Name | Used for | Status |
|---|---|---|
| `sysinfo` | Console version | not yet confirmed |
| `clients` | Devices and byte counters | not yet confirmed |
| `app_usage` | Bytes by app | not yet confirmed: per device? how delayed? |
| `client_dpi` | Older per-device app counters | not yet confirmed |
| `flows` | Connection log | not yet confirmed: active flows, or completed only? |

`endpoints.py` lists every request the client can make, apart from logging in.
`contracts/` holds the fields and types each one returned, without values.

## Development

```sh
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python -r requirements_test.txt
cp .env.example .env                       # local, view-only UniFi account

.venv/bin/python -m pytest                 # fake console, no network
.venv/bin/python scripts/probe.py --help   # explore the real console, read-only
.venv/bin/python -m pytest -m live         # is the real console unchanged?
```

Skills for Claude Code are in `.claude/skills/`: `unifi-reverse-engineer` and
`unifi-upgrade-check`. Never commit `captures/` or HAR files.
