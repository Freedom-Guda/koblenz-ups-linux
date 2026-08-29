#!/usr/bin/env python3
"""Record a UPS state transition to a log for protocol decoding.

Run this, then pull the UPS mains plug. Every byte that changes is called out
live, which is what confirms the status-byte and battery-gauge encodings in
docs/protocol.md.

    tools/record-transition.py evidence/captures/03-mains-loss.log

Ctrl-C to stop. A summary of per-byte value ranges is printed on exit.
"""

from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "driver"))

from koblenz_ups import (  # noqa: E402
    INPUT_REPORT_LEN,
    KoblenzUPS,
    UPSError,
)

INTERVAL_S = 1.0

BYTE_LABELS = [
    "opcode",
    "status",
    "batt%",
    "load?",
    "in_v",
    "out_v",
    "byte6?",
    "out_hz?",
]


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else None
    log = open(path, "a", buffering=1) if path else None

    def emit(line: str) -> None:
        print(line, flush=True)
        if log:
            log.write(line + "\n")

    emit("# " + " ".join(f"[{i}]{name}" for i, name in enumerate(BYTE_LABELS)))
    emit(f"# started {time.strftime('%Y-%m-%d %H:%M:%S')}")

    seen = [set() for _ in range(INPUT_REPORT_LEN)]
    previous: bytes | None = None
    start = time.monotonic()

    try:
        with KoblenzUPS() as ups:
            while True:
                try:
                    frame = ups.read_status()
                except UPSError as exc:
                    emit(f"{time.monotonic() - start:8.1f}  ERROR {exc}")
                    time.sleep(INTERVAL_S)
                    continue

                for index, value in enumerate(frame):
                    seen[index].add(value)

                line = (
                    f"{time.monotonic() - start:8.1f}  {frame.hex(' ')}"
                    f"   dec: " + " ".join(f"{b:3d}" for b in frame)
                )
                if previous is not None and frame != previous:
                    changed = [
                        f"[{i}]{BYTE_LABELS[i]} {previous[i]}->{frame[i]}"
                        for i in range(INPUT_REPORT_LEN)
                        if previous[i] != frame[i]
                    ]
                    line += "   CHANGED: " + ", ".join(changed)
                emit(line)
                previous = frame
                time.sleep(INTERVAL_S)
    except KeyboardInterrupt:
        emit("")
        emit("# byte : distinct values observed")
        for index, values in enumerate(seen):
            if not values:
                continue
            ordered = sorted(values)
            kind = "CONST " if len(ordered) == 1 else "VARIES"
            emit(
                f"#   [{index}] {BYTE_LABELS[index]:8s} {kind} n={len(ordered):3d} "
                f"min={min(ordered):3d} max={max(ordered):3d} :: "
                + " ".join(f"{v:02x}" for v in ordered[:32])
                + (" ..." if len(ordered) > 32 else "")
            )
        return 0
    except BrokenPipeError:
        # Piped into head or less and the reader went away.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except UPSError as exc:
        print(f"record-transition: {exc}", file=sys.stderr)
        return 1
    finally:
        if log:
            log.close()


if __name__ == "__main__":
    sys.exit(main())
