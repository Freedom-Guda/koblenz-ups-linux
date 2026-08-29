#!/usr/bin/env bash
set -euo pipefail

# One-shot host setup for the Koblenz UPS capture VM (Phase 1 of CLAUDE.md).
#
# Run as:  sudo ./vm/setup-vm.sh    (or via pkexec for a GUI auth prompt)
#
# This is the ONLY step of the project that needs root. It:
#   1. installs the KVM/QEMU/libvirt stack (+ openssh-server, used to copy
#      .pcapng files out of the Windows guest with scp)
#   2. adds your user to the libvirt/kvm groups
#   3. copies the downloaded ISOs into /var/lib/libvirt/images
#   4. defines and starts the "koblenz-capture" Windows 10 VM
#
# Prerequisites (already done if Claude prepared this machine):
#   ~/vm-assets/koblenz/win10-ltsc-eval-x64.iso   (sha256-verified MS media)
#   ~/vm-assets/koblenz/koblenz-tools.iso         (Wireshark+USBPcap+Protek)

VM_NAME="koblenz-capture"
IMAGES_DIR="/var/lib/libvirt/images"
DISK="$IMAGES_DIR/$VM_NAME.qcow2"
WIN_ISO_SHA256="e4ab2e3535be5748252a8d5d57539a6e59be8d6726345ee10e7afd2cb89fefb5"

if [ "$(id -u)" -ne 0 ]; then
    echo "ERROR: run with sudo: sudo $0" >&2
    exit 1
fi

REAL_USER="${SUDO_USER:-}"
if [ -z "$REAL_USER" ] && [ -n "${PKEXEC_UID:-}" ]; then
    REAL_USER="$(getent passwd "$PKEXEC_UID" | cut -d: -f1)"
fi
if [ -z "$REAL_USER" ] || [ "$REAL_USER" = "root" ]; then
    echo "ERROR: run via sudo/pkexec from your normal user account, not a root shell" >&2
    exit 1
fi

USER_HOME="$(getent passwd "$REAL_USER" | cut -d: -f6)"
ASSETS_DIR="${ASSETS_DIR:-$USER_HOME/vm-assets/koblenz}"
WIN_ISO="$ASSETS_DIR/win10-ltsc-eval-x64.iso"
TOOLS_ISO="$ASSETS_DIR/koblenz-tools.iso"

for iso in "$WIN_ISO" "$TOOLS_ISO"; do
    if [ ! -f "$iso" ]; then
        echo "ERROR: missing $iso — see vm/README.md for how to obtain it" >&2
        exit 1
    fi
done

echo "==> Verifying Windows ISO checksum (takes ~30s)..."
actual="$(sha256sum "$WIN_ISO" | cut -d' ' -f1)"
if [ "$actual" != "$WIN_ISO_SHA256" ]; then
    echo "ERROR: Windows ISO sha256 mismatch — re-download it" >&2
    echo "  expected: $WIN_ISO_SHA256" >&2
    echo "  actual:   $actual" >&2
    exit 1
fi
echo "    OK"

echo "==> Installing KVM/QEMU/libvirt stack..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
# qemu-system-x86, not the legacy "qemu-kvm" alias: this host has stale focal
# entries in /etc/apt/sources.list and the alias only resolves there (QEMU 4.2).
apt-get install -y -qq qemu-system-x86 libvirt-daemon-system libvirt-clients \
    virt-manager virt-viewer openssh-server

echo "==> Adding $REAL_USER to libvirt and kvm groups..."
usermod -aG libvirt,kvm "$REAL_USER"

echo "==> Enabling libvirtd and sshd..."
systemctl enable --now libvirtd
systemctl enable --now ssh

echo "==> Starting libvirt default NAT network..."
virsh net-autostart default >/dev/null
virsh net-start default 2>/dev/null || true   # already active is fine

echo "==> Copying ISOs to $IMAGES_DIR (originals stay in $ASSETS_DIR)..."
mkdir -p "$IMAGES_DIR"
for iso in "$WIN_ISO" "$TOOLS_ISO"; do
    dest="$IMAGES_DIR/$(basename "$iso")"
    if [ ! -f "$dest" ]; then
        cp "$iso" "$dest"
        chmod 644 "$dest"
    fi
done

if virsh dominfo "$VM_NAME" >/dev/null 2>&1; then
    echo "==> VM '$VM_NAME' already exists — leaving it untouched."
else
    echo "==> Creating VM '$VM_NAME' (Windows installer will boot inside it)..."
    # sata disk + e1000e NIC so the Windows installer needs no extra drivers.
    # qemu-xhci passes low/full/high-speed USB; the UPS is a low-speed device.
    virt-install \
        --name "$VM_NAME" \
        --memory 4096 \
        --vcpus 2 \
        --cpu host-passthrough \
        --os-variant win10 \
        --disk path="$DISK",size=40,format=qcow2,bus=sata \
        --cdrom "$IMAGES_DIR/$(basename "$WIN_ISO")" \
        --disk path="$IMAGES_DIR/$(basename "$TOOLS_ISO")",device=cdrom,bus=sata \
        --network network=default,model=e1000e \
        --controller type=usb,model=qemu-xhci \
        --graphics spice \
        --noautoconsole
fi

echo
echo "DONE. Next steps:"
echo "  1. Log out and back in (or: newgrp libvirt) so group membership applies."
echo "  2. Open virt-manager, double-click '$VM_NAME', install Windows."
echo "     (Win10 LTSC eval: no product key needed, 90-day evaluation.)"
echo "  3. Inside Windows: open the KOBLENZ_TOOLS CD drive, read README.txt,"
echo "     install Wireshark (check the USBPcap component!), reboot the VM,"
echo "     then install Protek from the Protek folder."
echo "  4. Plug in the UPS and run: ./vm/attach-ups.sh"
echo "  5. Follow the capture plan in vm/README.md."
