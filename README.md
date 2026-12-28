# UniFi Extras for Home Assistant

Brings useful data from a UniFi console into Home Assistant that the official
integration and documented APIs leave out. It complements the official UniFi
integration; anything that one already provides stays there.

**Status: discovery.** There is no installable integration yet. The console API is
undocumented, so its real behaviour is measured before entities are built.

## Features

| Feature | What it does | Endpoints | Status |
|---|---|---|---|
| Call detection | Zoom, Teams, Meet and similar calls on any device at home, with nothing installed on it | `clients`, `app_usage`, `client_dpi`, `flows` | measuring |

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
