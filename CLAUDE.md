# CLAUDE.md — Koblenz UPS Linux driver project

This file briefs a future Claude Code session on the state and plan for this project. Read this end-to-end before touching anything.

## What this project is

Reverse-engineer the proprietary USB protocol used by **Koblenz UPS units** (specifically tested on the **15007 USB/R**, 1500VA/900W line-interactive) so they can be monitored on Linux. Goal: a small Python driver that reads `/dev/hidraw*` and exposes `on_battery`, `battery_pct`, `low_battery`, `input_voltage`, etc. as a JSON state file, plus optional NUT integration.

Origin: a maya-host laptop with no battery is plugged into one of these UPSes. When mains drops, the UPS keeps power up — but we have no way to detect it because Koblenz's "Protek" software is Windows-only and the protocol is undocumented. NUT cannot drive it (see `evidence/`).

## Status: protocol decoded, driver + timed shutdown deployed; runtime unmeasured

**2026-08-29 — the Windows VM route turned out to be unnecessary.** With the UPS
plugged into this host, the device answered raw `hidraw` probing directly. The
protocol was recovered in an afternoon of black-box probing on Linux. Phases 1
and 2 of the plan below are done; Phase 3 is done; the `vm/` rig is now a
fallback, not the path.

What works now:

- `driver/koblenz_ups.py` — polls opcode `0x01`, decodes the 8-byte frame,
  writes an atomic JSON state file. Stdlib only. Verified against the real UPS.
- `driver/koblenz-ups.service` — hardened systemd unit
- `docs/protocol.md` — the wire format, with a confidence level per field
- `docs/state-file.md` — JSON schema and consumer contract
- `tools/record-transition.py` — byte-level change recorder for the AC-loss run
- `tests/` — 9 decoder tests, no hardware needed. All passing.

**The AC-loss run is done** (2026-08-29, `evidence/captures/03-mains-loss.log`:
44 s mains, 44 s battery, restore). It confirmed status bit 0 = on battery,
byte 4 = input voltage (123 → 0), byte 5 = output voltage (held at 120 by the
inverter). It also **disproved** the original guess that byte 2 was input
frequency — on restore that byte dropped to 31 and climbed monotonically as the
UPS recharged, so it is a battery charge gauge. `DECODE_VERIFIED` is now `True`.

**What is still open — and why the shutdown rule is a timer, not a battery rule:**

1. **The low-battery bit is unidentified.** Only bit 0 of byte 1 has ever been
   seen set. Needs a discharge down to the UPS's own low-battery alarm.
2. **The battery gauge is useless during an outage.** Byte 2 pins at ~100 for
   the whole discharge and only moves on mains. The driver exposes
   `battery_percent_valid` for exactly this reason.
3. **Byte 6 is unexplained** — steady 52 on mains, noisy 28-58 on battery.

So there is nothing trustworthy for a *battery-level* `poweroff` rule to fire on;
the deployed rule is therefore a plain time delay (see Phase 4). The run that
would let it become a real low-battery rule:

```bash
tools/record-transition.py evidence/captures/04-low-battery.log
# unplug, leave it until the UPS's low-battery alarm sounds, then replug
```

### Safety note for future sessions

An opcode sweep over `0x00`-`0x50` was run to find the status command. It was
**deliberately stopped there rather than continued to `0xFF`**, because an
unknown opcode on a UPS may be "turn the output off" and the UPS was powering a
live machine. Do not resume that sweep against a UPS you care about. Opcode
`0x01` is all the monitoring needs.

## The device

- USB VID/PID: `0000:0003` (yes, vendor 0000 — invalid per USB spec, Koblenz did it anyway)
- Manufacturer string: `Koblenz Electric`
- Product string: `Koblenz UPS`
- `bcdDevice` (firmware ver): `0x0121` (= 1.21)
- USB speed: low-speed (1.5 Mb/s)
- HID usage page: **`0xFFA0`** — vendor-defined, NOT HID Power Device Class (`0x84`)
- Reports: one 8-byte INPUT report, one 5-byte OUTPUT report
- Bundled monitoring software: **Protek 4.2.1** by Koblenz Electrica (Windows-only)

## Why nothing existing works

Already tested, do not retry:

| Driver | Result |
|---|---|
| `usbhid-ups` | No subdriver matches VID `0000`/PID `0003` (not HID-PDC) |
| `nutdrv_qx subdriver=krauler langid_fix=0x409` | Auto-protocol detect runs through voltronic_qs/megatec/q1/etc — all "short reply" or "Pipe error -9" |
| `nutdrv_qx subdriver=krauler langid_fix=0x4095` | Same as above |
| `nutdrv_qx protocol=krauler` | "krauler" is a subdriver name, not a protocol name — driver rejects |
| `blazer_usb subdriver=krauler langid_fix=0x409` | Got actual bytes: every Q1/QS/D/M returns the **same 12 bytes**: `(1.21\x00…` — that's just `(` + the firmware version string. UPS isn't implementing any Q-protocol; it returns its version to anything |
| `richcomm_usb` | Driver hardcoded to other VID/PIDs, rejects custom override |
| `nutdrv_atcl_usb` | Same — hardcoded VID/PID |
| Raw `cat /dev/hidraw6` | Returns nothing — no unsolicited HID reports |

Conclusion: **the USB protocol is fully proprietary** and only the Koblenz Protek Windows app knows how to encode the OUTPUT report to elicit useful data on the INPUT report.

## The plan

### Phases 1 & 2 — Capture and decode — DONE (not as planned)

The original plan was a Windows 10 VM running Protek with USBPcap capture, then
diffing pcaps. None of that was needed. Direct `hidraw` probing from Linux found
that the device echoes unknown opcodes and answers opcode `0x01` with a fixed
binary status frame. See `docs/protocol.md` and `evidence/captures/`.

The `vm/` rig is kept intact as a fallback: if the mains-loss run turns out to be
ambiguous, watching what Protek does during a real outage would settle it.

### Phase 3 — Driver — DONE

`driver/koblenz_ups.py`, `driver/koblenz-ups.service`, `docs/state-file.md` and
`tests/` all exist and are verified against the real UPS on mains. The driver
auto-discovers the hidraw node by `HID_NAME`, writes the state file atomically,
and exits non-zero on any UPS error rather than publishing a stale reading.

Remaining: flip `DECODE_VERIFIED` once the mains-loss run is recorded.

### Phase 4 — Integration — DONE (2026-08-29)

12. **Done.** `pc-health-monitor` reads the state file every minute (not in its
    slow checks — an outage has to surface immediately). CRIT on `on_battery`,
    WARN if the reading goes stale, silent if the file is absent. Knobs are
    `UPS_CHECK` / `UPS_STATE_FILE` / `UPS_STALE_S` in that repo's `config/config`,
    and its `CLAUDE.md` now declares this the *only* power-alerting path on the host.
13. Still open: wrap as a NUT `dummy-ups` feeder and submit upstream.

**Shutdown is wired, on a timer.** `driver/koblenz_shutdown.py` +
`koblenz-ups-shutdown.service`, installed by `install.sh`. `decode_verified` is
true, so the gate in the note above is satisfied — but there is still no
`low_battery` field, so the rule is a **time delay** (default 10 min), which is
what `docs/state-file.md` recommends as the interim. That default is a GUESS.
Nobody has measured this UPS's real runtime; at ~4% load it is likely far longer.
The discharge run in "What is still open" would fix both that and the missing
low-battery bit, and is the single highest-value thing left in this project.

Design notes worth keeping:
- Once the countdown latches, **losing contact with the UPS does not cancel it**.
  Going blind mid-outage is not evidence power returned; failing toward a clean
  shutdown beats failing toward a dirty one.
- It refuses to act at all on `decode_verified: false`.
- On maya-host, NUT is disabled entirely (`nut-monitor`, `nut-server`,
  `nut-driver-enumerator`) so there is exactly one power watchdog.

**Install gotcha, already fixed:** the unit sets `RuntimeDirectory=koblenz-ups`
but the driver originally wrote `/run/koblenz-ups.json` — a file directly in
`/run`, which is root-owned `drwxr-xr-x`, so `User=nut` got `EACCES` on every
start and the service restart-looped. The state file now lives at
`/run/koblenz-ups/state.json`, inside the RuntimeDirectory. Do not move it back
to `/run` without also dropping the unprivileged `User=nut` hardening.

## Constraints / preferences

- **Python 3, stdlib only** for the driver if at all possible — no extra pip deps. `hidraw` is just `open()` + `read()`/`write()` on a file descriptor. If you need raw USB control transfers, use `ctypes` over `libusb-1.0.so.0` rather than pulling in pyusb.
- **MIT or Apache-2.0 license** when published. No GPL — NUT itself is GPL but a separate driver isn't required to be.
- **No telemetry, no network calls** from the driver. Local-only.
- This whole project should be **forkable and runnable by someone who owns the same UPS** without prior context — keep the README friendly.

## Sources

- Koblenz 15007 USB/R product page: <https://www.koblenz.com.mx/products/no-break-ups-interactivo-onda-cuasisenoidal-15007-usb-r>
- Koblenz Protek Software (third-party archive): <https://koblenz-protek-software.software.informer.com/>
- NUT hardware compatibility list: <https://networkupstools.org/stable-hcl.html>
- NUT `nutdrv_qx` driver man page (lists every supported Q* protocol — Koblenz/Protek is not on it): <https://manpages.debian.org/unstable/nut-server/nutdrv_qx.8.en.html>
- USBPcap (Windows USB capture for Wireshark): <https://desowin.org/usbpcap/>

## Layout

```
koblenz-ups-linux/
├── CLAUDE.md                 ← this file
├── README.md                 ← GitHub-facing intro
├── LICENSE                   ← MIT (placeholder)
├── .gitignore
├── configs/
│   └── 62-nut-koblenz.rules  ← udev rule (sets hidraw6 + USB bus node group=nut)
├── docs/
│   ├── hid-descriptor.md     ← decoded HID descriptor (proves it's vendor-defined)
│   ├── protocol.md           ← decoded byte layout + per-field confidence
│   └── state-file.md         ← driver JSON schema + consumer contract
├── evidence/
│   ├── README.md             ← what each file is and how it was captured
│   ├── nut-driver-attempts.md← summary of all 8 NUT driver tests
│   ├── usb-enumeration.txt   ← lsusb/dmesg/hidraw entries for the device
│   └── captures/             ← hidraw probe logs + the probe scripts
├── driver/
│   ├── koblenz_ups.py        ← the driver
│   └── koblenz-ups.service   ← systemd unit
├── tools/
│   └── record-transition.py  ← byte-change recorder for the AC-loss run
├── tests/
│   └── test_koblenz_ups.py   ← decoder tests, no hardware needed
└── vm/                       ← Windows/USBPcap rig — unused fallback
```

## What to do if you (future Claude) are dropped in here cold

1. Read this file top to bottom.
2. Read `evidence/nut-driver-attempts.md` so you don't re-test what's already failed.
3. Read `docs/protocol.md`. The protocol is decoded — do not re-derive it, and do not go near the Windows VM.
4. Check whether `evidence/captures/03-mains-loss.log` exists. If it does not, the confirmation run still hasn't happened and `DECODE_VERIFIED` must stay `False`. Don't guess the status bits to make the field list look complete.
5. Never run an opcode sweep against a live UPS (see the safety note above).
6. Never claim the driver is fully verified without a real AC→battery transition. Half-working UPS code in a 24/7 server is worse than no code.
