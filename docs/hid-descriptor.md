# HID Report Descriptor — decoded

The 52-byte HID report descriptor exposed by the Koblenz 15007 USB/R.

## Raw bytes (hex)

```
06 A0 FF       Global Usage Page (0xFFA0) — vendor-defined
09 01          Local  Usage (0x01) — vendor
A1 01          Main   Collection (Application)
  09 02        Local  Usage (0x02) — vendor
  A1 00        Main   Collection (Physical)
    06 A1 FF   Global Usage Page (0xFFA1) — vendor-defined
    09 03      Local  Usage (0x03) — vendor
    09 04      Local  Usage (0x04) — vendor
    15 80      Global Logical Minimum (-128)
    25 7F      Global Logical Maximum (127)
    35 00      Global Physical Minimum (0)
    45 FF      Global Physical Maximum (255)
    75 08      Global Report Size (8 bits)
    95 08      Global Report Count (8 bytes)
    81 02      Main   Input (Data, Variable, Absolute)   ← 8-byte INPUT report
    09 05      Local  Usage (0x05) — vendor
    09 06      Local  Usage (0x06) — vendor
    15 80      Global Logical Minimum (-128)
    25 7F      Global Logical Maximum (127)
    35 00      Global Physical Minimum (0)
    45 FF      Global Physical Maximum (255)
    75 08      Global Report Size (8 bits)
    95 05      Global Report Count (5 bytes)
    91 02      Main   Output (Data, Variable, Absolute)  ← 5-byte OUTPUT report
  C0           Main   End Collection
C0             Main   End Collection
```

## What this proves

1. **Not HID Power Device Class.** Standard UPS-class devices declare `Usage Page (Power Device)` = `0x84`. This device declares `0xFFA0` — which is in the vendor-defined range (`0xFF00-0xFFFF`). `usbhid-ups` will never match it.

2. **Two reports total, both vendor-defined.** No standard usages for `battery.charge`, `input.voltage`, `ups.status`, etc. The 8 bytes of INPUT and 5 bytes of OUTPUT are opaque payloads — only the Koblenz Protek Windows software knows the encoding.

3. **Numeric range hint.** `Logical Minimum -128 … Logical Maximum 127` suggests signed 8-bit fields, but `Physical Maximum 255` suggests the device may actually report unsigned values that the host reinterprets. Without protocol decoding either is possible per byte.

## Implication for the driver

The driver writes a 5-byte OUTPUT report (likely a fixed poll command) and reads back an 8-byte INPUT report containing the status snapshot. There's no in-band addressing or command channel beyond those 5 bytes — likely Protek just writes one canonical "give me everything" command and parses the response.

Phase 2 of the reverse-engineering plan (capture with USBPcap) needs to:
1. Identify the 5 bytes Protek writes on each poll
2. Confirm whether it's always the same 5 bytes or varies
3. Decode the 8 bytes of INPUT by diffing snapshots across known state transitions (AC vs battery, full vs low battery)

## Note on the second Usage Page declaration

The descriptor declares Usage Page `0xFFA0` *and* `0xFFA1` (different page). This is unusual — most simple devices use one page. It may indicate the firmware was generated from a Cypress or similar reference codebase where the inner collection legitimately needs its own page. It doesn't change the decoding plan; both pages are vendor-defined.
