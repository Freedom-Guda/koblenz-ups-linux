#!/usr/bin/env python3
"""Koblenz UPS monitor for Linux.

Talks the proprietary vendor HID protocol used by Koblenz line-interactive
UPS units (tested on the 15007 USB/R, 1500 VA / 900 W) and publishes a JSON
state file.

Python 3 standard library only. See docs/protocol.md for the wire format and
for which decoded fields are confirmed versus hypothesised.
"""

from __future__ import annotations

import argparse
import errno
import json
import os
import select
import sys
import tempfile
import time

# --- protocol constants (see docs/protocol.md) -----------------------------

HID_NAME_MATCH = "Koblenz"
REPORT_ID = 0x00
OUTPUT_REPORT_LEN = 5
INPUT_REPORT_LEN = 8
OPCODE_STATUS = 0x01

# Byte offsets within the 8-byte INPUT report.
OFF_OPCODE = 0
OFF_STATUS = 1
OFF_BATTERY_PCT = 2
OFF_LOAD_PCT = 3
OFF_INPUT_V = 4
OFF_OUTPUT_V = 5
OFF_UNKNOWN6 = 6
OFF_OUTPUT_HZ = 7

STATUS_NORMAL = 0x00
STATUS_ON_BATTERY = 0x01

# Bits of the status byte whose meaning is established. Anything outside this
# mask has never been observed and is surfaced raw rather than guessed at.
STATUS_KNOWN_BITS = STATUS_ON_BATTERY

# Confirmed by the 2026-08-29 AC-loss run (evidence/captures/03-mains-loss.log):
# the status byte, both voltages and the battery gauge all moved as predicted.
# The low-battery bit is still unknown — see docs/protocol.md — so there is
# deliberately no low_battery field.
DECODE_VERIFIED = True

READ_TIMEOUT_S = 1.0
DEFAULT_INTERVAL_S = 5.0
DEFAULT_STATE_PATH = "/run/koblenz-ups/state.json"


class UPSError(Exception):
    """Any failure to talk to the UPS."""


def discover_hidraw() -> str:
    """Return the /dev/hidrawN path of the first Koblenz UPS found."""
    base = "/sys/class/hidraw"
    try:
        nodes = sorted(os.listdir(base))
    except OSError as exc:
        raise UPSError(f"cannot list {base}: {exc}") from exc

    for node in nodes:
        uevent = os.path.join(base, node, "device", "uevent")
        try:
            with open(uevent, "r") as handle:
                content = handle.read()
        except OSError:
            continue
        for line in content.splitlines():
            if line.startswith("HID_NAME=") and HID_NAME_MATCH in line:
                return f"/dev/{node}"

    raise UPSError(
        f"no HID device with a name containing {HID_NAME_MATCH!r} found under "
        f"{base} — is the UPS plugged in?"
    )


class KoblenzUPS:
    """A single open handle on the UPS hidraw node."""

    def __init__(self, path: str | None = None):
        self.path = path or discover_hidraw()
        try:
            self._fd = os.open(self.path, os.O_RDWR | os.O_NONBLOCK)
        except OSError as exc:
            hint = ""
            if exc.errno in (errno.EACCES, errno.EPERM):
                hint = (
                    " — install configs/62-nut-koblenz.rules and add your user "
                    "to the 'nut' group, or run as root"
                )
            raise UPSError(f"cannot open {self.path}: {exc}{hint}") from exc

    def close(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def __enter__(self) -> "KoblenzUPS":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def _drain(self) -> None:
        """Discard any INPUT report left over from an earlier exchange."""
        while select.select([self._fd], [], [], 0)[0]:
            try:
                os.read(self._fd, 64)
            except (BlockingIOError, OSError):
                return

    def transact(self, opcode: int) -> bytes:
        """Write one OUTPUT report and return the 8-byte INPUT report."""
        self._drain()
        report = bytes([REPORT_ID, opcode]) + b"\x00" * (OUTPUT_REPORT_LEN - 1)
        try:
            os.write(self._fd, report)
        except OSError as exc:
            raise UPSError(f"write to {self.path} failed: {exc}") from exc

        deadline = time.monotonic() + READ_TIMEOUT_S
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise UPSError(
                    f"no INPUT report within {READ_TIMEOUT_S}s of opcode "
                    f"0x{opcode:02x}"
                )
            if not select.select([self._fd], [], [], remaining)[0]:
                continue
            try:
                frame = os.read(self._fd, 64)
            except BlockingIOError:
                continue
            except OSError as exc:
                raise UPSError(f"read from {self.path} failed: {exc}") from exc

            if len(frame) < INPUT_REPORT_LEN:
                raise UPSError(
                    f"short INPUT report: {len(frame)} bytes, expected "
                    f"{INPUT_REPORT_LEN} ({frame.hex(' ')})"
                )
            return frame[:INPUT_REPORT_LEN]

    def read_status(self) -> bytes:
        """Poll the status opcode and validate that we got a real frame."""
        frame = self.transact(OPCODE_STATUS)
        if frame[OFF_OPCODE] != OPCODE_STATUS:
            raise UPSError(
                f"unexpected opcode in reply: got 0x{frame[OFF_OPCODE]:02x}, "
                f"expected 0x{OPCODE_STATUS:02x} ({frame.hex(' ')})"
            )
        return frame


def decode(frame: bytes) -> dict:
    """Decode an 8-byte status frame into a state dictionary."""
    status = frame[OFF_STATUS]
    on_battery = bool(status & STATUS_ON_BATTERY)
    # Not simply "not on_battery": an unrecognised status bit must not be
    # allowed to read as healthy mains power.
    on_mains = status == STATUS_NORMAL

    return {
        "on_mains": on_mains,
        "on_battery": on_battery,
        "status_raw": status,
        "status_unknown_bits": status & ~STATUS_KNOWN_BITS,
        "input_voltage": frame[OFF_INPUT_V],
        "output_voltage": frame[OFF_OUTPUT_V],
        "output_frequency": frame[OFF_OUTPUT_HZ],
        "load_percent": frame[OFF_LOAD_PCT],
        "battery_percent": frame[OFF_BATTERY_PCT],
        # The gauge pins at ~100 while the inverter runs, so it only carries
        # information on mains. Consumers must gate on this.
        "battery_percent_valid": on_mains,
        "unknown_byte6": frame[OFF_UNKNOWN6],
        "raw": frame.hex(" "),
        "decode_verified": DECODE_VERIFIED,
    }


def sample(ups: KoblenzUPS) -> dict:
    state = decode(ups.read_status())
    state["timestamp"] = time.time()
    state["device"] = ups.path
    return state


def write_state(path: str, state: dict) -> None:
    """Write the state file atomically so readers never see a partial JSON."""
    directory = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".koblenz-ups-", suffix=".json")
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(state, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def run_once(args) -> int:
    with KoblenzUPS(args.device) as ups:
        state = sample(ups)
    if args.out:
        write_state(args.out, state)
    print(json.dumps(state, indent=2, sort_keys=True))
    return 0


def run_daemon(args) -> int:
    """Poll forever. Any UPS error exits non-zero so a supervisor restarts us."""
    with KoblenzUPS(args.device) as ups:
        while True:
            state = sample(ups)
            write_state(args.out, state)
            if args.verbose:
                print(json.dumps(state, sort_keys=True), flush=True)
            time.sleep(args.interval)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--device", help="hidraw node to use (default: auto-discover)"
    )
    parser.add_argument(
        "--out",
        default=None,
        help=f"JSON state file to write (daemon default: {DEFAULT_STATE_PATH})",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=DEFAULT_INTERVAL_S,
        help=f"seconds between polls in daemon mode (default: {DEFAULT_INTERVAL_S})",
    )
    parser.add_argument(
        "--daemon", action="store_true", help="poll continuously instead of once"
    )
    parser.add_argument(
        "--verbose", action="store_true", help="echo each sample in daemon mode"
    )
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.daemon and not args.out:
        args.out = DEFAULT_STATE_PATH

    try:
        return run_daemon(args) if args.daemon else run_once(args)
    except UPSError as exc:
        print(f"koblenz-ups: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
