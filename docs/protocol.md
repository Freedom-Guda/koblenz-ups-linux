# Koblenz UPS vendor HID protocol

Decoded on 2026-08-29 against a **Koblenz 15007 USB/R** (1500 VA / 900 W,
`bcdDevice` 1.21) by probing `/dev/hidraw6` directly from Linux.

**The Windows VM / USBPcap capture in the original plan turned out to be
unnecessary.** The device answers raw hidraw writes, so the protocol was
recovered by black-box probing on the host. Phase 1 of `CLAUDE.md` is obsolete;
`vm/` is kept only as a fallback for decoding the fields still marked
unconfirmed below.

## Transport

| Property | Value |
|---|---|
| Node | `/dev/hidrawN` where `HID_NAME` contains `Koblenz` |
| Open mode | `O_RDWR` |
| Report ID | none declared, so writes are prefixed with a `0x00` byte |
| Host → UPS | 5-byte OUTPUT report, interrupt EP `0x01` |
| UPS → host | 8-byte INPUT report, interrupt EP `0x81` |
| `bInterval` | 250 ms (replies land well inside 1 s) |

The UPS is **strictly request/response**. It sends nothing unsolicited — a
3-second passive listen yields zero packets, which is why `cat /dev/hidraw6`
appeared dead in earlier testing.

A poll is therefore: write 6 bytes (`0x00` report ID + 5-byte OUTPUT report),
then read 8 bytes.

## Command encoding

Only **byte 0 of the OUTPUT report is the opcode**. Bytes 1-4 are ignored —
`01 00 00 00 00` and `01 02 03 04 05` return the same frame.

Unrecognised opcodes are **echoed**: the firmware copies your 5 bytes into
`reply[0:5]` and leaves `reply[5:8]` holding the tail of the last real
response. That echo is a reliable "not a command" signal.

### Opcode `0x01` — status poll

The only opcode needed for monitoring, and the only one this project uses.

Opcodes `0x00`-`0x50` were probed; apart from `0x01` every one echoed. The
sweep was **deliberately stopped at ~`0x50`** rather than run to `0xFF`,
because an unknown opcode on a UPS may well be "turn the output off" and the
sweep was running against a UPS powering a live machine. Do not resume it
against a UPS you care about.

## Status frame layout (opcode `0x01`)

Confirmed by an AC-loss run on 2026-08-29
(`evidence/captures/03-mains-loss.log`): 44 s on mains, ~44 s on battery, then
restored.

```
on mains     01 00 3c 03 7a 7a 34 3c
on battery   01 01 64 06 00 78 22 3c
recharging   01 00 1f 09 7b 7b 34 3c
```

| Byte | Mains | Battery | Meaning | Confidence |
|---|---|---|---|---|
| 0 | `0x01` | `0x01` | Opcode echo — frame validity check | **Confirmed** |
| 1 | `0x00` | `0x01` | Status flags. Bit 0 = on battery | **Confirmed** |
| 2 | `60` | `100` | Battery charge percent — see caveat below | **Confirmed on mains** |
| 3 | `1`-`13` | `4`-`9` | Load percent | Hypothesis |
| 4 | `120`-`123` | `0` | Input voltage, volts | **Confirmed** |
| 5 | `120`-`123` | `120` | Output voltage, volts | **Confirmed** |
| 6 | `52` | `28`-`58` | Unknown | Unresolved |
| 7 | `60` | `60` | Output frequency, Hz | Hypothesis |

### What the AC-loss run settled

- **Byte 1 bit 0 is the on-battery flag.** `0x00` → `0x01` the instant the plug
  came out, `0x01` → `0x00` on restore. No other bit was ever set.
- **Byte 4 is input voltage.** It collapsed 123 → 0 and came back to 121.
- **Byte 5 is output voltage.** It held a regulated, rock-steady 120 for the
  entire discharge while byte 4 sat at 0 — the inverter doing its job. That
  byte 4 and byte 5 decouple exactly here is what proves they are two separate
  voltages rather than one reading mirrored.
- **Byte 2 is a battery charge gauge, not input frequency.** The original
  guess was wrong: 60 looked like mains Hz, but on restore the byte dropped to
  31 and then climbed monotonically — 31, 35, 37, 38, 39, 40, 41 … 46 — as the
  UPS recharged. That is a charge percentage recovering, and nothing else in a
  UPS behaves that way.

### The battery gauge caveat

**Byte 2 pins at 100 (occasionally 96) for the whole discharge.** It does not
count down while the inverter runs. It only carries information on mains.

So the driver exposes `battery_percent` alongside `battery_percent_valid`,
which is true only when on mains. **A low-battery trigger cannot be built on
this byte** — during the outage, the exact moment you would want it, it reads
"100%".

### What is still unknown

- **The low-battery bit.** Only bit 0 of byte 1 has ever been seen set. A
  deeper discharge, down to the UPS's own low-battery alarm, is needed to find
  which bit fires. Until then there is deliberately no `low_battery` field, and
  `status_unknown_bits` surfaces anything unexpected rather than dropping it.
- **Byte 6.** Rock-solid 52 on mains, noisy 28-58 while inverting. The noise
  suggests a raw analogue reading — battery voltage under ripple, or current
  draw — but nothing in the run pins it down. It stays `unknown_byte6`.
- **Byte 3 (load) and byte 7 (frequency)** were never varied. Confirming load
  needs a big resistive load switched on mid-capture.

### Finishing the decode

A discharge down to the low-battery alarm resolves the last item that matters:

```bash
tools/record-transition.py evidence/captures/04-low-battery.log
# unplug and leave it until the UPS starts its low-battery alarm, then replug
```

That is the run that would let a shutdown trigger be built safely.

## Why the NUT drivers failed

`evidence/nut-driver-attempts.md` records that `blazer_usb` with the `krauler`
subdriver returned the same 12 bytes for every Megatec command. The echo
behaviour explains it: the firmware implements **no** Megatec/Q\* protocol at
all. `Q1\r` is not a command to this device, so it is echoed straight back and
NUT parses the echo as a malformed reply.

No NUT subdriver will ever work here without new code, because the protocol is
a single vendor opcode with a fixed binary frame and no ASCII layer.
