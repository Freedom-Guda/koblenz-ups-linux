# koblenz-ups-linux

Linux monitoring driver for **Koblenz** UPS units that ship with the Windows-only Protek monitoring software and don't speak any standard UPS protocol (HID-PDC, Megatec/Q1, Voltronic, etc.).

**Status: alpha — the protocol is decoded, the driver works, and on-battery detection is confirmed against a real power cut.** Polling, JSON state file and systemd unit are done and tested on a 15007 USB/R.

What is *not* solved: the UPS's battery gauge pins at ~100% for the entire time it is running on battery, and the low-battery status bit has not been identified yet. So this will reliably tell you the power is out — but it cannot yet tell you how long you have left, and you should not wire it to an automatic shutdown. See [`docs/state-file.md`](docs/state-file.md).

No Windows VM was needed in the end — the UPS answers raw `hidraw` writes directly from Linux.

## The problem

Koblenz line-interactive UPSes sold in Latin America (15007 USB/R confirmed, others likely affected: 7011/7016/6011/9011/5012 USB/R variants) enumerate over USB as a vendor-defined HID device:

- VID/PID: `0000:0003`
- HID usage page: `0xFFA0` (vendor-defined, **not** HID Power Device Class)
- Reports: 8-byte INPUT, 5-byte OUTPUT
- Manufacturer string: `Koblenz Electric` · Product string: `Koblenz UPS`

The device implements no standard protocol at all. It echoes any Megatec/Voltronic/krauler-style query straight back, which NUT then misparses. What it actually speaks is a single vendor opcode: write `0x01` in a 5-byte OUTPUT report, read an 8-byte binary status frame. See [`docs/protocol.md`](docs/protocol.md).

Result: on Linux, the USB port is effectively decorative. Power outages cause dirty shutdowns on any host without its own battery.

## Quick start

```bash
sudo cp configs/62-nut-koblenz.rules /etc/udev/rules.d/
sudo udevadm control --reload && sudo udevadm trigger

driver/koblenz_ups.py            # one reading, as JSON on stdout
```

To run it continuously:

```bash
sudo install -D driver/koblenz_ups.py /usr/local/lib/koblenz-ups/koblenz_ups.py
sudo cp driver/koblenz-ups.service /etc/systemd/system/
sudo systemctl enable --now koblenz-ups
cat /run/koblenz-ups.json
```

Python 3 standard library only — no pip, no dependencies.

## What's in this repo

- **`driver/koblenz_ups.py`** — the driver. Auto-discovers the hidraw node, polls, writes an atomic JSON state file
- **`driver/koblenz-ups.service`** — hardened systemd unit
- **`docs/protocol.md`** — the decoded wire protocol, with confidence levels per field
- **`docs/state-file.md`** — JSON schema, and the two checks any consumer must make before acting on it
- **`tools/record-transition.py`** — logs byte-level changes across a UPS state change; used to finish the decode
- **`tests/`** — decoder unit tests, no hardware needed (`python3 -m unittest discover -s tests`)
- **`evidence/`** — raw probe logs, HID descriptor dumps, and the record of every NUT driver that failed
- **`configs/62-nut-koblenz.rules`** — udev rule granting the `nut` group access to the hidraw + USB bus node
- **`vm/`** — the Windows/USBPcap capture rig. Unused, kept as a fallback

## Affected models (suspected)

If your Koblenz UPS:
- ships with "Protek" software (any 3.x or 4.x version) on the included CD/USB
- enumerates as `lsusb` ID `0000:0003`
- has `Manufacturer: Koblenz Electric, Product: Koblenz UPS`

…it is almost certainly the same protocol and the eventual driver from this project should cover it.

Models known to ship Protek (per Koblenz Mexico site):
- 15007 USB/R (1500VA/900W) — **confirmed affected**
- 7011 USB/R, 7016 USB/R, 6011 USB/R, 9011 USB/R, 5012 USB/R — likely affected, not yet verified

## How to help

Everything left needs a UPS you are willing to run down on battery. If you own
one of these:

1. Run `tools/record-transition.py mine.log`
2. Pull the mains plug and **leave it until the UPS's own low-battery alarm
   sounds**, then plug it back in
3. Open an issue here with the log

The short outage is already done — what is missing is a full discharge, which
is the only thing that can reveal the low-battery bit and whether any byte
tracks remaining runtime. That is what stands between this and a safe automatic
shutdown. Readings from other Koblenz models are equally welcome; they confirm
how far the protocol generalises.

## What this is NOT

- Not a NUT driver (yet) — eventual upstream submission is still planned
- Not a fork of NUT
- Not affiliated with Koblenz Electrica
- Not yet proven across a real power cut — see `decode_verified` in `docs/state-file.md` before wiring this to an automatic shutdown

## License

MIT (see `LICENSE`).
