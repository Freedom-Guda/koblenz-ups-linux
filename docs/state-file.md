# State file schema

`driver/koblenz_ups.py --daemon` writes this JSON, rewritten in full on every
poll. Writes are atomic (`tempfile` + `os.replace`), so a reader never sees a
partial document and never needs to lock.

Default path: `/run/koblenz-ups/state.json` (mode `0644`).

## Example

```json
{
  "battery_percent": 46,
  "battery_percent_valid": true,
  "decode_verified": true,
  "device": "/dev/hidraw6",
  "input_voltage": 121,
  "load_percent": 9,
  "on_battery": false,
  "on_mains": true,
  "output_frequency": 60,
  "output_voltage": 121,
  "raw": "01 00 2e 09 79 79 34 3c",
  "status_raw": 0,
  "status_unknown_bits": 0,
  "timestamp": 1788023855.63,
  "unknown_byte6": 52
}
```

## Fields

| Field | Type | Meaning |
|---|---|---|
| `on_mains` | bool | UPS is running on healthy utility power (status byte `0x00`) |
| `on_battery` | bool | Status bit 0 is set. Confirmed against a real outage |
| `status_raw` | int | Raw status byte, 0-255 |
| `status_unknown_bits` | int | Status bits outside the known mask. Non-zero means the UPS is telling us something we have not decoded — log it and open an issue |
| `input_voltage` | int | Volts. Reads `0` on battery |
| `output_voltage` | int | Volts. Regulated by the inverter while on battery |
| `output_frequency` | int | Hz |
| `load_percent` | int | Percent of rated output |
| `battery_percent` | int | Battery charge percent — **only meaningful when `battery_percent_valid` is true** |
| `battery_percent_valid` | bool | False whenever not on mains. The gauge pins at ~100 while the inverter runs, so it is useless during an outage |
| `unknown_byte6` | int | Frame byte 6, undecoded. Steady at 52 on mains, noisy on battery |
| `raw` | string | The full 8-byte frame as hex, for debugging and bug reports |
| `decode_verified` | bool | Whether the field decoding has been confirmed against a real AC-loss run |
| `timestamp` | float | Unix time of the poll |
| `device` | string | hidraw node that was read |

## Read this before automating a shutdown

`on_battery` is confirmed against a real outage and is safe to alert on. Two
checks still apply:

1. **`timestamp` freshness.** The daemon exits non-zero on any UPS error rather
   than publishing a stale "everything is fine". If the file stops being
   updated the UPS is unreachable, which is itself worth alerting on. Treat a
   file older than a few poll intervals as unknown, not as good.
2. **`decode_verified`.** True since the 2026-08-29 AC-loss run. It exists so
   that a consumer written today keeps failing safe if the decode is ever
   revised.

```bash
# Alert only on a fresh, verified, on-battery reading.
python3 -c '
import json, sys, time
state = json.load(open("/run/koblenz-ups/state.json"))
if time.time() - state["timestamp"] > 30:
    sys.exit("koblenz-ups: state file is stale")
if state["on_battery"] and state["decode_verified"]:
    print("ON BATTERY")
'
```

### There is no safe low-battery trigger yet

`battery_percent` **pins at ~100 for the entire time the UPS is on battery** —
precisely when you would want to read it. `battery_percent_valid` is false
whenever `on_mains` is false, and honouring that flag is not optional.

The low-battery status bit has not been identified either, so there is no
`low_battery` field. Until a deep-discharge run fills that gap (see
`docs/protocol.md`), a shutdown rule has nothing trustworthy to fire on. A
time-based fallback — "shut down N minutes after `on_battery` goes true, with N
measured on your own hardware" — is the honest interim option.
