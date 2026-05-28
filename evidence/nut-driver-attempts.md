# NUT driver attempts — all failed

Captured 2026-05-27 on Ubuntu 24.04, NUT 2.8.1-3.1ubuntu2. Device: Koblenz 15007 USB/R, `lsusb` ID `0000:0003`, hidraw6.

Every probe ran as user `nut` with the udev rule from `configs/62-nut-koblenz.rules` already applied (so the USB bus node and hidraw were group-readable). USB enumeration always succeeded — `Manufacturer: Koblenz Electric, Product: Koblenz UPS, Device release number: 0121` — so device access was never the failing layer.

---

## 1. `nutdrv_qx subdriver=krauler langid_fix=0x409`

```
[D2] Claimed interface 0 successfully
[D1] First supported language ID: 0x409 (please report to the NUT maintainer!)
[D3] send: QGS
[D3] read: QGS
[D2] qx_process_answer: short reply (input.voltage)
[D3] send: M
[D3] read: M
[D2] voltronic_qs_protocol: invalid protocol [M]
...
[D3] send: Q1
[D3] read: Pipe error (-9)
[D1] Stall condition cleared
... (12 retries, all Pipe error -9)
[D3] send: WH
[D3] read: WH
[D2] qx_process_answer: short reply (experimental.series)
...
Device not supported!
```

Auto-protocol detection iterated voltronic_qs / voltronic_qs_hex / megatec / Q1 / WH — every command got back either an echo, "short reply", or a USB stall.

## 2. `nutdrv_qx subdriver=krauler langid_fix=0x4095`

Identical behavior to #1. The langid_fix help text mentions both `0x409` and `0x4095` as workarounds; neither makes any difference for this device.

## 3. `nutdrv_qx protocol=krauler`

```
[D2] Skipping protocol Voltronic 0.08
[D2] Skipping protocol Voltronic-QS 0.09
... (all 13 protocols skipped)
Device not supported!
```

"krauler" is a subdriver name (USB transport), not a protocol name. `protocol=` only accepts: bestups, gtec, hunnox, innovart31, innovart33, innovatae, masterguard, mecer, megatec, megatec/old, mustek, q1, q2, q6, voltronic, voltronic-axpert, voltronic-qs, voltronic-qs-hex, zinto. None of those match Koblenz.

## 4. `blazer_usb subdriver=krauler langid_fix=0x409` — **revealing**

```
[D2] Trying megatec protocol...
[D3] send: Q1
[D1] received 12 (12)
[D3] read: (1.21
[D2] blazer_status: short reply
... (retry 2, 3 — same response)
[D2] Trying mustek protocol...
[D3] send: QS
[D3] read: QS
[D2] blazer_status: short reply
...
[D2] Trying megatec/old protocol...
[D3] send: D
[D3] read: D
[D2] blazer_status: short reply
...
[D2] Trying zinto protocol...
[D3] send: Q1
[D1] received 12 (12)
[D3] read: (1.21
... (retry 2, 3 — same)
No supported UPS detected
```

This is the most informative run. Key fact: **`Q1` consistently returns 12 bytes starting `(1.21`** — that's `(` + the firmware version string (`bcdDevice=0x0121` = "1.21") + null padding. Every other command (`QS`, `D`, `M`) returns nothing at all (driver shows the echo as if it was the response).

The UPS is **not implementing any Q-protocol** — it returns its version string to anything that looks like a command, presumably because the krauler USB transport (string-descriptor based) returns *something* to keep the host happy, but the firmware doesn't actually map commands to real data.

## 5. `usbhid-ups`

```
[D2] Trying to match device
[D2] match_function_subdriver (non-SHUT mode): failed to match a subdriver to vendor and/or product ID
[D2] Device does not match - skipping
...
No matching HID UPS found
```

`usbhid-ups` only matches devices that declare the standard HID Power Device Class (`0x84`). Koblenz declares `0xFFA0` — vendor-defined. Definitionally cannot work.

## 6. `richcomm_usb`

```
Fatal error: 'vendorid' is not a valid variable name for this driver.
```

Driver is hardcoded to specific VID/PIDs (0925:1234 etc.) and refuses custom overrides.

## 7. `nutdrv_atcl_usb`

```
Fatal error: 'vendorid' is not a valid variable name for this driver.
```

Same as richcomm_usb — hardcoded to 0001:0000.

## 8. Raw `cat /dev/hidraw6` (no driver)

```
(5-second timeout, exit 0, zero bytes read)
```

The device sends no unsolicited HID reports. It will only respond when asked.

---

## Summary

| # | Driver | Why it failed |
|---|--------|---------------|
| 1 | nutdrv_qx krauler @ 0x409  | Every Q-command returns echo or stall |
| 2 | nutdrv_qx krauler @ 0x4095 | Identical to #1 |
| 3 | nutdrv_qx protocol=krauler | "krauler" isn't a valid protocol value |
| 4 | blazer_usb krauler         | Q1 returns firmware-version string, not status frame |
| 5 | usbhid-ups                 | Device declares vendor HID page, not HID-PDC |
| 6 | richcomm_usb               | Hardcoded VID/PID, no override |
| 7 | nutdrv_atcl_usb            | Hardcoded VID/PID, no override |
| 8 | raw hidraw                 | No unsolicited reports |

**Conclusion:** the Koblenz Protek protocol is proprietary, OUTPUT-report-driven, with a layout known only to Koblenz's Windows software. Reverse engineering via USB capture is the only path.
