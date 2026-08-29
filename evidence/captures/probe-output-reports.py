#!/usr/bin/env python3
"""Probe the Koblenz UPS HID interface: write a 5-byte OUTPUT report, read INPUT."""
import os, select, sys, time

DEV = "/dev/hidraw6"

def drain(fd, timeout=0.3):
    out = []
    end = time.time() + timeout
    while True:
        rem = end - time.time()
        if rem <= 0: break
        r, _, _ = select.select([fd], [], [], rem)
        if not r: break
        try:
            out.append(os.read(fd, 64))
        except BlockingIOError:
            break
    return out

def probe(payload, label, listen=1.0):
    fd = os.open(DEV, os.O_RDWR | os.O_NONBLOCK)
    try:
        drain(fd, 0.1)                      # clear stale
        buf = bytes([0x00]) + payload       # report id 0 + 5-byte OUTPUT
        try:
            n = os.write(fd, buf)
            werr = f"wrote {n}"
        except OSError as e:
            werr = f"WRITE FAIL {e}"
        pkts = drain(fd, listen)
        print(f"{label:28s} out={payload.hex(' '):17s} {werr:12s} -> "
              + (" | ".join(p.hex(' ') for p in pkts) if pkts else "(nothing)"))
        for p in pkts:
            printable = "".join(chr(c) if 32 <= c < 127 else "." for c in p)
            print(f"{'':28s}   ascii: {printable}")
    finally:
        os.close(fd)

if __name__ == "__main__":
    # 0. passive: is there anything unsolicited?
    fd = os.open(DEV, os.O_RDWR | os.O_NONBLOCK)
    p = drain(fd, 3.0)
    os.close(fd)
    print(f"passive 3s: {len(p)} packets " + (" | ".join(x.hex(' ') for x in p) if p else ""))
    print("-" * 70)

    cands = [
        (b"\x00\x00\x00\x00\x00", "all zeros"),
        (b"\x01\x00\x00\x00\x00", "0x01"),
        (b"\xff\xff\xff\xff\xff", "all ff"),
        (b"Q1\r\x00\x00",         "Q1 CR"),
        (b"Q1\r  ",               "Q1 CR pad-sp"),
        (b"QS\r\x00\x00",         "QS CR"),
        (b"Q\r\x00\x00\x00",      "Q CR"),
        (b"D\r\x00\x00\x00",      "D CR"),
        (b"F\r\x00\x00\x00",      "F CR"),
        (b"I\r\x00\x00\x00",      "I CR"),
        (b"M\r\x00\x00\x00",      "M CR"),
        (b"T\r\x00\x00\x00",      "T CR"),
        (b"S\r\x00\x00\x00",      "S CR"),
        (b"\x01\x02\x03\x04\x05", "1..5"),
        (b"\x80\x00\x00\x00\x00", "0x80"),
        (b"\xaa\x00\x00\x00\x00", "0xaa"),
        (b"\x55\x00\x00\x00\x00", "0x55"),
    ]
    for payload, label in cands:
        probe(payload, label)
