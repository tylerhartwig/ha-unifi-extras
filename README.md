# UniFi Extras for Home Assistant

Brings useful data from a UniFi console into Home Assistant that the official
integration and documented APIs leave out. It complements the official UniFi
integration; anything that one already provides stays there.

**Status: discovery.** There is no installable integration yet. The console API is
undocumented, so its real behaviour is measured before entities are built.

## Features

| Feature | What it does | Endpoints | Status |
|---|---|---|---|
| App activity | Which apps are actively used on which device (Zoom, Netflix, a game, ...), with nothing installed on the device | `clients`, `app_usage`, `client_dpi`, `flows` | measuring |

### App activity

- The integration reports activity per device and app. What it means ("in a meeting",
  "watching TV") is decided in Home Assistant, with template sensors or automations.
- *Active* must mean real use, not an app idling in the background. How to tell them
  apart is what is being measured now.
- Devices and apps are opt-in: nothing is reported for a device or app you didn't select.

Each feature should use only the endpoints it needs, so an upgrade that breaks one
endpoint makes only that feature unavailable.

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
