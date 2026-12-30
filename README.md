# UniFi Extras for Home Assistant

Brings useful data from a UniFi console into Home Assistant that the official
integration and documented APIs leave out. It complements the official UniFi
integration; anything that one already provides stays there.

## Install

HACS → Custom repositories → `https://github.com/tylerhartwig/ha-unifi-extras` (type
*Integration*), install, restart Home Assistant, then *Settings → Devices & services →
Add integration → UniFi Extras*.

Use a **local, view-only** UniFi account. If the console signed its own certificate, setup shows
the fingerprint, and from then on only that certificate is trusted. If it changes, use *Reconfigure*.

Then choose apps and devices under *Configure*.

## Sensors

| Sensor | Notes | Updates |
|---|---|---|
| *App* download / upload | For each selected app, all devices together, in kbit/s from the device's side. Attribute `devices`: who is using it. | 15 s |
| *App* download / upload, per device | Optional, for selected devices. Shown on the device's own page. | 15 s |
| Wi-Fi experience, signal, retries | For selected Wi-Fi devices; unavailable while the device is away | 1 min |
| Phones on Wi-Fi | How many phones are connected, going by the console's own device recognition. Attribute `devices`: address, name and when it was first seen. | 1 min |
| Internet availability | Last 24 h. Also per monitor (disabled by default). | 1 min |
| Internet packet loss, peak latency | Latest 5-minute block | 2 min |
| Wi-Fi airtime and interference | Per band, last 15 minutes | 2 min |
| Blocked connections; medium and high risk | Last hour. Attributes: policies, source regions. | 5 min |
| Last admin login, last VPN connection | Time, with who and from where as attributes | 1 min |
| Console events | Last 24 h, by category in attributes | 1 min |
| UniFi Network version, UniFi OS version | The console's own software | 5 min |
| API check | `ok`, `broken`, or `inconclusive` when something was empty. Attributes: what broke, and whether this version was tested. | 1 h, and after an update |
| VPN users, rogue DHCP servers, rogue clients | Counts | 1 or 5 min |

Average internet latency is left out because the official integration has it.

**App rates are 2-minute averages.** The console updates its counters in uneven bursts, so shorter
averages make steady traffic look erratic. In practice a rate starts rising within about a minute,
reaches its full level after two to three, and takes about as long to fall back. After a restart
it is unknown for two minutes.

**An app showing traffic doesn't mean it's in use.** Idle devices send a little for some apps, so
compare with a threshold, for example:

```yaml
template:
  - binary_sensor:
      - name: "Zoom in use"
        state: "{{ states('sensor.unifi_extras_zoom_upload') | float(0) > 50 }}"  # pick your own level
        availability: "{{ has_value('sensor.unifi_extras_zoom_upload') }}"
```

## Design rules

- **Sensors only.** The integration reports what the console measures. It has no
  automations, actions or events, and doesn't interpret: thresholds and meaning
  ("in a meeting", "watching TV") belong in Home Assistant templates and automations.
- **Opt-in.** App traffic is only reported for apps you select. Doing so covers every device, and names
  the ones using it.
- **Independent features.** Each feature should use only the endpoints it needs, so an upgrade that breaks one
  endpoint makes only that feature unavailable.
- **No guessing.** When the console can't be read, sensors are unavailable, not zero.

## UniFi versions

Tested on UniFi Network **11.1.65**. Other versions may work: look at the *API check* sensor. If a console
changes one endpoint, only the sensors using it become unavailable.

One release supports several versions. `endpoints.py` can hold more than one entry per endpoint, each with the
version it applies `since`. Older entries convert their response to the newest layout with `adapt`, so the
rest of the code knows only one.

**On another version?** Run `scripts/verify.py`, then `scripts/probe.py learn`, and open a pull request with the
new `contracts/<version>/` folder. It holds field names and types only, but check it for anything private.
If something broke, the `unifi-reverse-engineer` skill describes how to find the new form.

## Endpoints

Observed on UniFi Network 11.1.65 (UDR7), December 2026.

| Name | Observed behaviour |
|---|---|
| `app_usage` | Per device and app. Totals refresh about every 30-45 s, and a 60 MB test download showed up after about 30 s. Totals for a window with a fixed start only grow, so differences give a rate. Windows start at a 5-minute block, but **longer than 60 minutes they start at the full hour**: a fixed start then suddenly counts more. `activity_seconds` is the console's own estimate and is sometimes missing. |
| `clients` | Byte counters refresh together with `app_usage`. `dev_family` says what a device is (9 and 12 phones, 10 tablet, 11 watch, 13 laptop); the exact model can be wrong (a Pixel 10 shows as a Pixel 9). |
| `health` | `uptime_stats.WAN` has latency and 24-hour availability for each monitor. |
| `dashboard` | 5-minute history. Always pass a window: the default response is about 480 KB. |
| `blocked_flows` | Only blocked connections were logged here, so it says nothing about app use. |
| `admin_log`, `vpn_log`, `log_counts` | One log, filtered by `events`, newest first. This integration's own logins didn't appear in it. |
| `warnings`, `sysinfo` | As named. |

- **Logins:** the console refuses more (HTTP 429) after a few in quick succession.
- **History:** the console keeps 5-minute data for 24 hours, hourly for 7 days and daily for 90 days.
- **App ids:** `category << 16 | application`. `apps.json` maps them to names, taken from the console's web UI.
- **An app being present doesn't mean it's in use.** Idle devices show small, regular traffic for some apps
  (a smart display showed Google Meet all week). Use the rate.

Tried and not used: `app-traffic-rate` (5-minute steps, and its app filter was rejected), `stat/stadpi` (empty),
`ports/port-anomalies`, `wan-slas` and the `history/timeline` endpoints (empty on this console). The documented
app list (`integration/v1/dpi/applications`) rejects a user login; it probably needs an API key.

`endpoints.py` lists every data request the client can make. `contracts/<version>/` holds the fields and
types each one returned, without values.

## Development

```sh
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python -r requirements_test.txt
cp .env.example .env                       # local, view-only UniFi account

.venv/bin/python -m pytest                 # fake console, nothing leaves this machine
.venv/bin/python scripts/probe.py --help   # explore the real console, read-only
.venv/bin/python scripts/ui_code.py --help # search the console's own web code
.venv/bin/python scripts/verify.py         # does the real console still match every assumption?
```

Skills for Claude Code are in `.claude/skills/`: `unifi-reverse-engineer` and
`unifi-upgrade-check`. Never commit `captures/` or HAR files.
