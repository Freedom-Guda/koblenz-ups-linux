#!/usr/bin/env python3
"""Clean-shutdown supervisor for the Koblenz UPS.

Watches the state file written by koblenz_ups.py and powers the host down after
it has been on battery for a fixed grace period.

Why time-based: the UPS's battery gauge pins at ~100% for the whole discharge and
the low-battery status bit is still unidentified (see ../CLAUDE.md), so there is
nothing trustworthy to fire a "battery nearly empty" rule on. docs/state-file.md
names a measured time delay as the honest interim, and that is what this is.
GRACE_MINUTES is a guess until someone runs the box down on battery and measures
the real runtime -- treat the default as deliberately conservative, not correct.

Stdlib only, to match the driver.
"""

import argparse
import json
import logging
import os
import subprocess
import sys
import time

DEFAULT_STATE_PATH = "/run/koblenz-ups/state.json"
DEFAULT_GRACE_MINUTES = 10.0
DEFAULT_POLL_SECONDS = 10.0
# A reading older than this is not evidence of anything. Sized well above the
# driver's 5 s poll so a slow cycle is not mistaken for a dead driver.
DEFAULT_STALE_SECONDS = 60.0

log = logging.getLogger("koblenz-shutdown")


class Reading:
    """One state-file sample, already validated."""

    __slots__ = ("on_battery", "age", "verified")

    def __init__(self, on_battery, age, verified):
        self.on_battery = on_battery
        self.age = age
        self.verified = verified


def read_state(path, now):
    """Return a Reading, or None if the file is missing/unparseable/unusable.

    None means "I do not know", which is deliberately different from "on mains".
    """
    try:
        with open(path, "r", encoding="utf-8") as handle:
            state = json.load(handle)
    except FileNotFoundError:
        log.debug("state file %s does not exist yet", path)
        return None
    except (OSError, ValueError) as exc:
        log.warning("state file %s unreadable: %s", path, exc)
        return None

    try:
        return Reading(
            on_battery=bool(state["on_battery"]),
            age=now - float(state["timestamp"]),
            verified=bool(state.get("decode_verified", False)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        log.warning("state file %s missing expected fields: %s", path, exc)
        return None


def poweroff(dry_run):
    if dry_run:
        log.warning("DRY RUN: would run 'systemctl poweroff' now")
        return
    log.critical("powering off")
    try:
        subprocess.run(["systemctl", "poweroff"], check=True, timeout=60)
    except (subprocess.SubprocessError, OSError) as exc:
        log.critical("systemctl poweroff failed (%s) -- falling back to poweroff(8)", exc)
        try:
            subprocess.run(["poweroff", "-f"], check=True, timeout=60)
        except (subprocess.SubprocessError, OSError) as exc2:
            log.critical("fallback poweroff failed too: %s", exc2)


def notify(summary, body):
    """Best-effort desktop popup. Never fatal -- this runs headless as root."""
    uid = os.environ.get("KOBLENZ_NOTIFY_UID", "1000")
    env = dict(
        os.environ,
        DISPLAY=os.environ.get("DISPLAY", ":0"),
        DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/%s/bus" % uid,
        XDG_RUNTIME_DIR="/run/user/%s" % uid,
    )
    try:
        subprocess.run(
            ["sudo", "-u", "#" + uid, "notify-send", "-u", "critical", "-t", "0", summary, body],
            env=env, timeout=15, check=False,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        log.debug("notify-send failed: %s", exc)


def _mins(value):
    """Format a minute count without printing a sub-minute grace as '0 min'."""
    return ("%.0f" if value >= 1 else "%.2g") % value


def watch(args):
    grace_seconds = args.grace_minutes * 60.0
    on_battery_since = None   # latched: only a fresh on-mains reading clears it
    warned = False

    while True:
        now = time.time()
        reading = read_state(args.state, now)

        if reading is None or reading.age > args.stale_seconds:
            # Unknown, not good. If we were already counting down, KEEP counting:
            # losing sight of the UPS mid-outage is not evidence power came back,
            # and failing toward a clean shutdown beats failing toward a dirty one.
            if on_battery_since is None:
                log.debug("no usable reading; not on battery as far as we know")
                time.sleep(args.poll_seconds)
                continue
            log.warning(
                "lost contact with the UPS while on battery (age=%s) -- countdown continues",
                "n/a" if reading is None else "%.0fs" % reading.age,
            )
        elif not reading.verified:
            # decode_verified false means the field decoding is not trusted.
            # Never power the box off on the strength of an untrusted decode.
            log.error("state file reports decode_verified=false -- refusing to act on it")
            on_battery_since = None
            warned = False
            time.sleep(args.poll_seconds)
            continue
        elif reading.on_battery:
            if on_battery_since is None:
                on_battery_since = now
                warned = False
                log.warning(
                    "MAINS LOST -- on UPS battery, shutting down in %s min unless power returns",
                    _mins(args.grace_minutes),
                )
                notify(
                    "UPS: mains power lost",
                    "Running on battery. Clean shutdown in %s minutes unless power returns."
                    % _mins(args.grace_minutes),
                )
        else:
            if on_battery_since is not None:
                log.warning(
                    "mains restored after %.1f min on battery -- shutdown cancelled",
                    (now - on_battery_since) / 60.0,
                )
                notify("UPS: mains power restored", "Shutdown cancelled.")
            on_battery_since = None
            warned = False
            time.sleep(args.poll_seconds)
            continue

        elapsed = now - on_battery_since
        remaining = grace_seconds - elapsed

        if remaining <= 0:
            log.critical(
                "on battery for %.1f min (grace %s min) -- shutting down now",
                elapsed / 60.0, _mins(args.grace_minutes),
            )
            notify("UPS: shutting down now", "On battery %.0f min. Powering off cleanly."
                   % (elapsed / 60.0))
            poweroff(args.dry_run)
            # In dry-run keep watching; otherwise the box is going away anyway.
            if not args.dry_run:
                return 0
            on_battery_since = None
        elif remaining <= 60 and not warned:
            warned = True
            log.critical("shutting down in %.0f s", remaining)
            notify("UPS: shutdown imminent", "Powering off in about %.0f seconds." % remaining)

        time.sleep(args.poll_seconds)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--state", default=DEFAULT_STATE_PATH,
                        help="state file written by koblenz_ups.py (default: %(default)s)")
    parser.add_argument("--grace-minutes", type=float, default=DEFAULT_GRACE_MINUTES,
                        help="minutes on battery before shutdown (default: %(default)s)")
    parser.add_argument("--poll-seconds", type=float, default=DEFAULT_POLL_SECONDS,
                        help="how often to re-read the state file (default: %(default)s)")
    parser.add_argument("--stale-seconds", type=float, default=DEFAULT_STALE_SECONDS,
                        help="a reading older than this counts as unknown (default: %(default)s)")
    parser.add_argument("--dry-run", action="store_true",
                        help="log what would happen, never actually power off")
    parser.add_argument("--check", action="store_true",
                        help="print one reading's verdict and exit (for testing)")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.check else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    if args.check:
        reading = read_state(args.state, time.time())
        if reading is None:
            print("UNKNOWN: no usable reading from %s" % args.state)
            return 2
        print("on_battery=%s age=%.1fs decode_verified=%s -> %s" % (
            reading.on_battery, reading.age, reading.verified,
            "WOULD START COUNTDOWN" if reading.on_battery and reading.verified
            else "no action",
        ))
        return 0

    if args.grace_minutes <= 0:
        log.error("--grace-minutes must be positive")
        return 2

    log.info("watching %s (grace %s min, poll %.0fs, dry_run=%s)",
             args.state, _mins(args.grace_minutes), args.poll_seconds, args.dry_run)
    return watch(args)


if __name__ == "__main__":
    sys.exit(main())
