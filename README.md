# IOmeter Local

<img src="https://raw.githubusercontent.com/tux1337/ha-iometer-local/main/custom_components/iometer_local/brand/icon.png" alt="" width="96" align="right">

A Home Assistant integration for the [IOmeter](https://iometer.de/) Bridge that **polls** the bridge's
local API instead of holding Server-Sent Events streams open, and that tells you when the bridge
delivers its readings late.

- Power every second (`/v1/json`), energy counters, phases and tariffs when the meter provides them
- Bridge and core state every 30 seconds (`/v1/status`): Wi-Fi signal, core/bridge signal, core
  connection, attachment, PIN status, power supply, battery, firmware versions
- Detection of delayed readings, based on the bridge's `agePower`
- Optional write throttling, so polling every second does not flood the recorder
- Discovery via mDNS, set up and configured in the UI
- No cloud, no extra Python dependencies: only libraries that ship with Home Assistant

## Why polling?

The official IOmeter integration receives readings over Server-Sent Events (SSE). With the bridge
firmware tested here (`app:build-110.5`), an SSE connection that dies **silently** - Wi-Fi drop,
router or firewall losing its connection state, a client that just disappears - stalls the bridge's
publishing path. While it hangs, the bridge does not answer other local clients either, and
afterwards every reading arrives late by the length of the stall. The delay does not go away by
itself; it stays until the update interval is switched to energy saving and back in the IOmeter app.

Controlled tests with firewall rules, each blocking for about 60 seconds:

| Blocked | Delay afterwards | `agePower` afterwards |
|---|---|---|
| nothing (baseline) | 3-6 s | 11-12 s |
| internet only | unchanged | 11-12 s |
| all traffic to and from the bridge | 12 s | 18-19 s |
| only traffic between Home Assistant (SSE) and the bridge | 10-12 s | 18-19 s |
| same, but with polling clients only, no SSE | **unchanged** | 11-12 s |

Short polling requests cannot stall the bridge: a reply is small and leaves immediately, nothing
waits for a client that has gone. Details, measurements and the discussion with the manufacturer:
[energy-smart-control/iometer.py#4](https://github.com/energy-smart-control/iometer.py/issues/4).

Two more reasons:

- The bridge sends runs of bare `\r` between SSE events. The SSE client used by the official
  integration drops every event after such a run, so in practice it only gets the first event of
  each connection (a fix is pending in
  [energy-smart-control/iometer.py#2](https://github.com/energy-smart-control/iometer.py/pull/2)).
- The bridge serves HTTP with a shared pool of only 4 workers, and every open SSE stream occupies
  one of them for its whole lifetime.

## Requirements

- IOmeter Bridge reachable in your network (local API on port 80)
- Home Assistant 2025.1 or newer
- Recommended: update interval **real time** in the IOmeter app. In energy-saving mode the bridge
  only publishes significant changes, which locally means about one reading per minute.

## Installation

### Marketplace (Home Assistant 2026 and newer)

Marketplace is the built-in successor of HACS. Custom repositories need a GitHub connection; if
Marketplace asks for one, connect GitHub first.

1. Open **Marketplace** in the sidebar.
2. Open the menu (three dots, top right) and choose **Custom repositories**.
3. Enter `https://github.com/tux1337/ha-iometer-local`, select the category **Integration** and
   add it.
4. Open **IOmeter Local** in the list and install it. Marketplace offers the latest release.
5. Restart Home Assistant.
6. Add the integration under **Settings > Devices & services**. The bridge is usually discovered
   automatically; otherwise choose **Add integration > IOmeter Local** and enter its IP address.

New releases show up as an update under **Settings > Updates** and in Marketplace, like any other
Marketplace integration. Install the update and restart Home Assistant.

### HACS (older Home Assistant versions)

The same steps work in HACS: **HACS > three dots > Custom repositories**, add
`https://github.com/tux1337/ha-iometer-local` with the category **Integration**, download
**IOmeter Local**, restart Home Assistant and add the integration.

### Manual

1. Download the latest release from the
   [releases page](https://github.com/tux1337/ha-iometer-local/releases).
2. Copy the folder `custom_components/iometer_local` into the `custom_components` folder of your
   Home Assistant configuration (create the folder if it does not exist).
3. Restart Home Assistant and add the integration under **Settings > Devices & services**.

Manual installations do not get update notifications.

## Configuration

The bridge is usually discovered automatically. Otherwise add **IOmeter Local** under
**Settings > Devices & services** and enter the bridge's IP address.

Options (**Configure** on the integration):

| Option | Default | Meaning |
|---|---|---|
| Reading poll interval | 1 s | How often `/v1/json` is polled |
| Status poll interval | 30 s | How often `/v1/status` is polled |
| Power change threshold | 0 W | Smaller changes are not written; the power sensor is still updated at least every 30 s |
| Minimum interval between energy counter updates | 10 s | 0 writes every change |
| Delay margin | 4 s | How far the age at publication may exceed the baseline |
| Delay hold time | 120 s | How long the margin must be exceeded before *Readings delayed* turns on |
| agePower baseline | 0 (learn) | Normal `agePower` with current readings; 0 learns it automatically |

## Entities

| Entity | Source | Notes |
|---|---|---|
| Power | `/v1/json` | W, every poll |
| Average power | `/v1/json` | disabled by default |
| Power phase 1-3 | `/v1/json` | only if the meter provides phase values |
| Total consumption / Total production | `/v1/json` | energy counters, for the Energy dashboard |
| Consumption tariff T1 / T2 | `/v1/json` | only if the meter provides tariffs |
| Reading age (agePower) | `/v1/json` | diagnostic |
| Reading delay | `/v1/json` | diagnostic, estimated delay in seconds |
| Readings delayed | `/v1/json` | problem sensor, see below |
| Meter number, Wi-Fi signal strength, Core/bridge signal strength | `/v1/status` | diagnostic |
| Core power supply, Core battery, PIN status | `/v1/status` | diagnostic, battery only on battery power |
| Bridge firmware, Core firmware | `/v1/status` | diagnostic, disabled by default |
| Core connection, Core attached | `/v1/status` | diagnostic |

## Delayed readings

`agePower` is the time since the bridge received the last power reading. It rises by the size of
a backlog. The integration takes the lowest `agePower` of the last 60 seconds - the age at which a
reading was published - and compares it with a baseline. The baseline is learned as the 10th
percentile of the hourly minima of the last 7 days, so even a backlog that lasts a few days does not
move it.

- **Reading delay** shows the estimated delay in seconds.
- **Readings delayed** turns on when the delay exceeds the margin for the hold time.

### Clock steps

`agePower` is not a pure age: it also contains the error of the clock that time-stamps the
readings. On `app:build-110.5` that clock is set every six hours, and `agePower` steps by a few
seconds each time - once by 30 seconds - while the readings themselves stay on time.

The integration tells the two apart. Subtracting `agePower` from the time of the request gives the
moment the latest reading was received. A backlog never moves that moment backwards: while the
bridge stalls, `agePower` grows second by second, and afterwards the readings come in order, only
late. A clock step moves it backwards from one poll to the next - the newest reading would have
been received before the previous one. Such a step is logged as a warning and compensated with a
clock offset, which is kept across restarts. The offset never hides more than it has to: as soon as
the corrected age falls below the baseline, it shrinks. A jump across a gap in polling (bridge
unreachable) is not compensated and counts as delay.

The delay sensor shows `clock_offset`, `last_clock_step` and `last_clock_step_size` as attributes.

To clear a backlog, switch the update interval in the IOmeter app to energy saving and back to real
time. Example automation:

```yaml
automation:
  - alias: "IOmeter readings delayed"
    triggers:
      - trigger: state
        entity_id: binary_sensor.iometer_readings_delayed
        to: "on"
    actions:
      - action: notify.notify
        data:
          title: "IOmeter readings delayed"
          message: >-
            Readings arrive about {{ state_attr('binary_sensor.iometer_readings_delayed', 'delay') | round(0) }} s late.
            Switch the update interval in the IOmeter app to energy saving and back to real time.
```

Replace the entity ID with the one of your device.

## Moving from the official IOmeter integration

The official integration and this one can run side by side, but only stopping the SSE streams
removes the cause of the delays.

1. Add **IOmeter Local** and check its values.
2. Disable the official **IOmeter** integration (**Settings > Devices & services > IOmeter >
   ... > Disable**). Its SSE streams close.
3. To keep history, the Energy dashboard and automations working, give the new entities the entity
   IDs of the old ones: rename or delete the old entities first, then rename the new ones.
   Long-term statistics are stored per entity ID and continue. Energy counters in Wh and kWh are
   converted automatically.

## Development

```bash
python3.14 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/ruff check custom_components tests
.venv/bin/python -m pytest -q
```

The tests use [`pytest-homeassistant`](https://github.com/home-assistant/core/tree/dev/packages/pytest-homeassistant),
pinned to one Home Assistant release in `requirements_test.txt`. Dependabot proposes updates for it,
for ruff and for the GitHub Actions once a week; a scheduled workflow runs the tests against the
newest Home Assistant, betas included, every Monday.

The icon is drawn for this project (`assets/icon.svg`) and is not the manufacturer's logo. Home
Assistant shows it from `custom_components/iometer_local/brand/`.

## License

MIT, see [LICENSE](LICENSE). Not affiliated with IOmeter GmbH.
