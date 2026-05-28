# CLAUDE.md — Koblenz UPS Linux driver project

This file briefs a future Claude Code session on the state and plan for this project. Read this end-to-end before touching anything.

## What this project is

Reverse-engineer the proprietary USB protocol used by **Koblenz UPS units** (specifically tested on the **15007 USB/R**, 1500VA/900W line-interactive) so they can be monitored on Linux. Goal: a small Python driver that reads `/dev/hidraw*` and exposes `on_battery`, `battery_pct`, `low_battery`, `input_voltage`, etc. as a JSON state file, plus optional NUT integration.

Origin: a maya-host laptop with no battery is plugged into one of these UPSes. When mains drops, the UPS keeps power up — but we have no way to detect it because Koblenz's "Protek" software is Windows-only and the protocol is undocumented. NUT cannot drive it (see `evidence/`).

## Status: BLOCKED on reverse-engineering capture

What's done: full diagnosis of why no existing driver works. What's not done: the actual USB protocol capture and driver code.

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

## The plan (reverse engineering)

### Phase 1 — Capture (the hard, manual part)

1. **Get Protek 4.2.1** (the Windows installer). Sources:
   - Direct from Koblenz support: <https://www.koblenz.com.mx> contact form, ask for installer for model 15007
   - Third-party archive (verify checksum if possible): <https://koblenz-protek-software.software.informer.com/4.0/> — note: software.informer wraps downloads in an adware launcher; always scan with `clamscan` after extraction
   - May have come on a CD/USB with the UPS
2. **Set up a Windows 10/11 VM**. KVM/QEMU is easiest on this Linux host (`virt-manager`). Allocate 4GB RAM, 30GB disk.
3. **USB-passthrough the UPS** to the VM. In `virt-manager`: VM details → Add Hardware → USB Host Device → select `0000:0003 Koblenz Electric Koblenz UPS`. The host must not be running NUT against it at the same time (this project's setup already has NUT stopped — verify with `systemctl status nut-server`).
4. **Inside the VM**:
   - Install Protek 4.2.1 — accept its driver install
   - Install **Wireshark** with **USBPcap** capture component checked during install
   - Reboot VM (USBPcap needs it)
5. **Capture sessions** — save each as a `.pcapng` in `evidence/captures/`:
   - `01-idle-poll.pcapng` — start Wireshark on the USBPcap interface for the bus the UPS is on, let Protek run for 60 seconds while AC is healthy
   - `02-mains-loss.pcapng` — start capture, then unplug the UPS from the wall (UPS keeps running on battery, Protek should announce it). Capture ~30s.
   - `03-mains-restored.pcapng` — capture, plug UPS back in, ~30s
   - `04-low-battery.pcapng` — unplug, let battery run down past the low-battery threshold (may take 5-20 min depending on load). Capture the whole thing. Re-plug when it warns.
   - `05-self-test.pcapng` — if Protek exposes a manual self-test button, trigger it while capturing

### Phase 2 — Decode

6. **Filter pcaps in Wireshark** to `usb.dst == "host"` (UPS-to-host packets) and `usb.src == "host"` (host-to-UPS commands). Look for:
   - The OUTPUT report Protek sends to poll (usually one repeated packet, e.g., every 1-2s)
   - The INPUT report the UPS returns (8 bytes, one of which has to be an "on battery" flag)
7. **Diff** byte-by-byte between `01-idle-poll` and `02-mains-loss` — the byte(s) that change are the status flags. Then between `02` and `04` to find the battery-percent byte (should decrement monotonically).
8. Document the decoded layout in `docs/protocol.md`. Likely fields (typical for cheap line-interactive UPSes):
   - 1 status byte (bits: on_battery, low_battery, AVR_active, fault, etc.)
   - 1 battery percent byte (0-100)
   - 1 load percent byte (0-100)
   - 2 bytes input voltage (little-endian, 0.1V units)
   - 2 bytes output voltage
   - 1 byte temperature or frequency

### Phase 3 — Driver

9. Write `driver/koblenz_ups.py`:
   - Opens `/dev/hidraw6` (or auto-discovers via `/sys/class/hidraw/*/device/uevent` matching `HID_NAME=Koblenz*`)
   - Writes the decoded OUTPUT poll command (5 bytes from Phase 2)
   - Reads the 8-byte INPUT response
   - Parses fields per `docs/protocol.md`
   - Writes JSON to `/var/run/koblenz-ups.json` (or `~/.local/state/koblenz-ups.json` for non-root) every N seconds
   - Returns non-zero on any read error so a supervisor can restart it
10. Add a systemd unit (`driver/koblenz-ups.service`) that runs it as the `nut` group (so it can read hidraw — keep the udev rule from `configs/62-nut-koblenz.rules`).
11. Document JSON schema in `docs/state-file.md`.

### Phase 4 — Integration (optional, host-specific)

12. On maya-host: add a slow-check rule to `~/.local/bin/pc-health-monitor.sh` that reads the JSON state file. On `on_battery=true`: ntfy alert. On `low_battery=true` OR `battery_pct<20`: `systemctl poweroff`. See `~/.claude/projects/-home-maya/memory/project_pc-health-monitor.md` for the host's existing pattern.
13. Optionally wrap the Python driver as a NUT `dummy-ups` data feeder and submit upstream to NUT (`networkupstools/nut`) — would let other Koblenz owners use NUT natively.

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
│   ├── protocol.md           ← (TBD Phase 2) decoded byte layout
│   └── state-file.md         ← (TBD Phase 3) driver JSON schema
├── evidence/
│   ├── README.md             ← what each file is and how it was captured
│   ├── nut-driver-attempts.md← summary of all 8 NUT driver tests
│   ├── usb-enumeration.txt   ← lsusb/dmesg/hidraw entries for the device
│   └── captures/             ← (TBD) .pcapng files from Phase 1
└── driver/
    ├── koblenz_ups.py        ← (TBD Phase 3)
    └── koblenz-ups.service   ← (TBD Phase 3)
```

## What to do if you (future Claude) are dropped in here cold

1. Read this file top to bottom.
2. Read `evidence/nut-driver-attempts.md` so you don't re-test what's already failed.
3. Check `evidence/captures/` — if it's empty, the user hasn't done the Windows VM capture yet. Don't fake the protocol; either help them set up the capture or tell them you can't proceed without it.
4. If captures exist, jump to Phase 2.
5. Never claim the driver works without testing it against the actual UPS on a real AC→battery transition. Half-working UPS code in a 24/7 server is worse than no code.
