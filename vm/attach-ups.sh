#!/usr/bin/env bash
set -euo pipefail

# Attach or detach the Koblenz UPS (USB ID 0000:0003) to the capture VM.
#
# Usage:  ./vm/attach-ups.sh [attach|detach|status]
#
# Needs your user in the libvirt group (setup-vm.sh does that; re-login once).
# The UPS must be plugged into the host when attaching.
#
# Why bus/device addressing instead of vendor/product: the UPS reports the
# invalid vendor ID 0x0000, which libvirt refuses in a <vendor id=...> match.
# Addressing by bus/device sidesteps that — but bus/device numbers change if
# the UPS re-enumerates (unplug/replug of the USB cable), so just re-run this
# script if the guest loses the device.

VM_NAME="${VM_NAME:-koblenz-capture}"
URI="qemu:///system"
ACTION="${1:-attach}"

find_ups() {
    # lsusb line: "Bus 003 Device 004: ID 0000:0003 ..."
    lsusb | grep ' ID 0000:0003' | head -n1
}

case "$ACTION" in
    attach|detach)
        line="$(find_ups)" || true
        if [ -z "${line:-}" ]; then
            echo "ERROR: UPS (USB ID 0000:0003) not found — is it plugged in?" >&2
            echo "       lsusb output should contain 'ID 0000:0003'." >&2
            exit 1
        fi
        bus="$((10#$(echo "$line" | awk '{print $2}')))"
        dev="$((10#$(echo "$line" | awk '{print $4}' | tr -d ':')))"
        echo "Found UPS on bus $bus device $dev"

        xml="$(mktemp)"
        trap 'rm -f "$xml"' EXIT
        cat > "$xml" <<EOF
<hostdev mode='subsystem' type='usb' managed='yes'>
  <source>
    <address bus='$bus' device='$dev'/>
  </source>
</hostdev>
EOF
        virsh -c "$URI" "${ACTION}-device" "$VM_NAME" "$xml" --live
        echo "OK: ${ACTION}ed. Inside Windows, Protek should now see the UPS."
        ;;
    status)
        echo "--- host view (lsusb):"
        find_ups || echo "UPS not present on host"
        echo "--- VM view (USB hostdevs in $VM_NAME):"
        virsh -c "$URI" dumpxml "$VM_NAME" 2>/dev/null \
            | grep -A4 "<hostdev.*type='usb'" || echo "no USB hostdev attached"
        ;;
    *)
        echo "usage: $0 [attach|detach|status]" >&2
        exit 1
        ;;
esac
