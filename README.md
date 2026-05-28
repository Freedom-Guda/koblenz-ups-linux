# koblenz-ups-linux

Linux monitoring driver for **Koblenz** UPS units that ship with the Windows-only Protek monitoring software and don't speak any standard UPS protocol (HID-PDC, Megatec/Q1, Voltronic, etc.).

**Status: pre-alpha — reverse engineering in progress.** The driver doesn't exist yet. This repo currently contains a full diagnosis of *why* Network UPS Tools (NUT) cannot drive these devices and a plan for reverse-engineering the proprietary Protek USB protocol via Wireshark + USBPcap in a Windows VM.

## The problem

Koblenz line-interactive UPSes sold in Latin America (15007 USB/R confirmed, others likely affected: 7011/7016/6011/9011/5012 USB/R variants) enumerate over USB as a vendor-defined HID device:

- VID/PID: `0000:0003`
- HID usage page: `0xFFA0` (vendor-defined, **not** HID Power Device Class)
- Reports: 8-byte INPUT, 5-byte OUTPUT
- Manufacturer string: `Koblenz Electric` · Product string: `Koblenz UPS`

The device returns its firmware version string to every Megatec/Voltronic/krauler-style query and nothing to anything else. The bundled "Protek" Windows app uses an undocumented 5-byte OUTPUT report to poll, and decodes an 8-byte INPUT response with unknown field layout.

Result: on Linux, the USB port is effectively decorative. Power outages cause dirty shutdowns on any host without its own battery.

## What's in this repo

- **`CLAUDE.md`** — full reverse-engineering plan, intended for AI-assisted continuation but readable by humans
- **`evidence/`** — proof that no existing driver works (NUT logs, HID descriptor dumps, lsusb output)
- **`configs/62-nut-koblenz.rules`** — udev rule granting the `nut` group access to the hidraw + USB bus node (drop in to `/etc/udev/rules.d/`)
- **`docs/`** — once Phase 2 (decoding) is done, the protocol spec will live here
- **`driver/`** — Phase 3, not yet written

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

The bottleneck is the Wireshark/USBPcap capture session. If you own one of these UPSes:

1. Install Protek in a Windows VM with USB passthrough of the UPS
2. Capture with Wireshark+USBPcap during: idle, mains-loss, low-battery
3. Upload the `.pcapng` files (or a diff summary) to a GitHub issue here

See `CLAUDE.md` § "The plan" for step-by-step.

## What this is NOT

- Not a NUT driver (yet) — eventual upstream submission planned but Phase 4
- Not a fork of NUT
- Not affiliated with Koblenz Electrica
- Not a guarantee — the Koblenz protocol may turn out to be more complex than expected

## License

MIT (see `LICENSE`).
