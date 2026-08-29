#!/usr/bin/env bash
# install.sh — install the Koblenz UPS monitor and the clean-shutdown supervisor.
# Idempotent: safe to re-run after a git pull.
#
#   sudo ./install.sh                # monitor + shutdown supervisor
#   sudo ./install.sh --no-shutdown  # monitor only (alerting, never powers off)
#
# The shutdown supervisor fires on a TIME delay, not a battery reading, because
# this UPS's gauge pins at ~100% while discharging and its low-battery bit is
# still unidentified. See docs/state-file.md.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIBDIR=/usr/local/lib/koblenz-ups
UNITDIR=/etc/systemd/system
UDEVRULE=/etc/udev/rules.d/62-nut-koblenz.rules
WANT_SHUTDOWN=1

[ "${1:-}" = "--no-shutdown" ] && WANT_SHUTDOWN=0

if [ "$(id -u)" -ne 0 ]; then
  echo "run as root: sudo $0" >&2; exit 1
fi

if ! id nut >/dev/null 2>&1; then
  echo "!! the 'nut' user does not exist (the monitor unit runs as it)." >&2
  echo "   install nut-client, or edit User=/Group= in koblenz-ups.service." >&2
  exit 1
fi

echo "==> udev rule"
install -m 0644 "$SRC/configs/62-nut-koblenz.rules" "$UDEVRULE"
udevadm control --reload
udevadm trigger --subsystem-match=hidraw --subsystem-match=usb

echo "==> driver"
install -D -m 0755 "$SRC/driver/koblenz_ups.py"      "$LIBDIR/koblenz_ups.py"
install -D -m 0755 "$SRC/driver/koblenz_shutdown.py" "$LIBDIR/koblenz_shutdown.py"

echo "==> checking the UPS answers before enabling anything"
if ! "$LIBDIR/koblenz_ups.py" >/dev/null 2>&1; then
  echo "!! could not read the UPS. Is it plugged in over USB?" >&2
  echo "   expected: lsusb | grep '0000:0003'" >&2
  exit 1
fi
echo "    ok"

echo "==> monitor service"
install -m 0644 "$SRC/driver/koblenz-ups.service" "$UNITDIR/koblenz-ups.service"
systemctl daemon-reload
systemctl enable --now koblenz-ups.service

# Give the daemon a moment to publish, then prove the state file is real.
for _ in $(seq 1 10); do [ -s /run/koblenz-ups/state.json ] && break; sleep 1; done
if [ ! -s /run/koblenz-ups/state.json ]; then
  echo "!! koblenz-ups started but never wrote /run/koblenz-ups/state.json" >&2
  systemctl --no-pager --lines=20 status koblenz-ups.service >&2 || true
  exit 1
fi
echo "    /run/koblenz-ups/state.json is being written"

if [ "$WANT_SHUTDOWN" = 1 ]; then
  echo "==> shutdown supervisor"
  install -m 0644 "$SRC/driver/koblenz-ups-shutdown.service" "$UNITDIR/koblenz-ups-shutdown.service"
  systemctl daemon-reload
  systemctl enable --now koblenz-ups-shutdown.service
  echo "    armed: clean poweroff after the grace period in koblenz-ups-shutdown.service"
else
  echo "==> shutdown supervisor SKIPPED (--no-shutdown)"
fi

echo
echo "Done. Current reading:"
cat /run/koblenz-ups/state.json
echo
echo "Verify the shutdown logic without pulling the plug:"
echo "  $LIBDIR/koblenz_shutdown.py --check"
echo "  systemctl status koblenz-ups koblenz-ups-shutdown"
