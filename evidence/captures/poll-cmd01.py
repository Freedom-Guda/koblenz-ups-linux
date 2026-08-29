#!/usr/bin/env python3
"""Poll cmd 0x01 and log the 8-byte reply, highlighting which bytes move."""
import os, select, sys, time

DEV = "/dev/hidraw6"
DUR = float(sys.argv[1]) if len(sys.argv) > 1 else 60.0
CMD = bytes([int(sys.argv[2], 16)]) if len(sys.argv) > 2 else b"\x01"

def xact(fd, payload, listen=0.8):
    while select.select([fd], [], [], 0)[0]:
        try: os.read(fd, 64)
        except BlockingIOError: break
    os.write(fd, b"\x00" + payload + b"\x00" * (5 - len(payload)))
    end = time.time() + listen
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], max(0, end - time.time()))
        if not r: return None
        try: return os.read(fd, 64)
        except BlockingIOError: return None
    return None

fd = os.open(DEV, os.O_RDWR | os.O_NONBLOCK)
seen = [set() for _ in range(8)]
t0 = time.time()
while time.time() - t0 < DUR:
    r = xact(fd, CMD)
    if r is None:
        print("timeout"); continue
    for i, b in enumerate(r[:8]): seen[i].add(b)
    print(f"{time.time()-t0:6.1f}  " + " ".join(f"{b:02x}" for b in r[:8])
          + "   dec: " + " ".join(f"{b:3d}" for b in r[:8]), flush=True)
    time.sleep(0.5)
os.close(fd)
print("\nbyte : distinct values observed")
for i, s in enumerate(seen):
    vals = sorted(s)
    print(f"  [{i}] {'CONST' if len(vals)==1 else 'VARIES'} "
          f"n={len(vals):3d} min={min(vals):3d} max={max(vals):3d} :: "
          + " ".join(f"{v:02x}" for v in vals[:24]) + (" …" if len(vals) > 24 else ""))
