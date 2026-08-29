# Capture VM — Windows guest for sniffing the Koblenz USB protocol

This directory sets up the Phase 1 capture environment from `CLAUDE.md`: a
Windows 10 VM running Koblenz's Protek software, with Wireshark/USBPcap
recording the USB traffic between Protek and the UPS.

## What's already prepared (in `~/vm-assets/koblenz/` on the build host)

| File | What | Verification |
|---|---|---|
| `win10-ltsc-eval-x64.iso` | Windows 10 Enterprise LTSC 21H2 90-day eval, official Microsoft media (fwlink 2195404) | sha256 `e4ab2e35…fefb5` matches the hash pinned by the Mido/quickget projects |
| `koblenz-tools.iso` | Guest tools disc: Wireshark (bundles USBPcap), standalone USBPcap installer, official Protek installer | built locally by `genisoimage` |
| `Protek-20130708-2.zip` | **Official Koblenz Protek installer** recovered from the Wayback Machine capture (2015-04-05) of `koblenz.com.mx/descargas/Protek-20130708-2.zip` | sha256 `9e34ad47bedd1074d075b655eaf876107161b13a9ec468c65afa4347c7d015ba`, ClamAV clean |
| `virtio-win.iso` | optional virtio drivers (not needed — VM uses SATA/e1000e) | — |

The Protek app inside the zip is `UPS_MGMT.exe` (build 2013-07-08, the 4.x
series that ships with the 15007 USB/R). Keep a copy — if the pcap diffing in
Phase 2 is ambiguous, the exe itself can be statically analyzed.

## Setup (one command, needs sudo)

```bash
sudo ./vm/setup-vm.sh
```

Then **log out and back in** (group membership) and open `virt-manager`.

## Inside the VM

1. Install Windows (no product key; LTSC eval activates itself for 90 days).
2. Open the `KOBLENZ_TOOLS` CD drive → follow `README.txt`:
   Wireshark first (**tick the USBPcap component**), reboot, then Protek.
3. Shut down mains-loss notifications that might shut the VM down: in Protek's
   settings, disable any "auto shutdown" action so a battery test doesn't
   power off Windows mid-capture.

## Attaching the UPS

With the UPS plugged into this machine over USB:

```bash
./vm/attach-ups.sh          # attach to running VM
./vm/attach-ups.sh status   # check
./vm/attach-ups.sh detach   # give it back to the host
```

The script addresses the device by bus/device number because the UPS's bogus
vendor ID `0x0000` is rejected by libvirt's vendor/product matching. If the
UPS ever re-enumerates (cable replug), re-run `attach`.

Nothing on the host claims the UPS (NUT is not installed here), so no host
service needs stopping first.

## Capture sessions

In the VM: Wireshark → capture on the **USBPcap1** interface (add more
USBPcapN interfaces if the UPS isn't on the first root hub). Protek should be
running and showing UPS data. Save each session as `.pcapng`:

| File | Procedure |
|---|---|
| `01-idle-poll.pcapng` | 60 s, AC healthy, Protek polling |
| `02-mains-loss.pcapng` | start capture → unplug UPS from wall → ~30 s |
| `03-mains-restored.pcapng` | start capture → plug back in → ~30 s |
| `04-low-battery.pcapng` | unplug and let battery drain past the low-battery warning (5–20 min); re-plug after it warns |
| `05-self-test.pcapng` | trigger self-test from Protek if the button exists |

Useful display filters: `usb.transfer_type == 0x01` (interrupt transfers —
the 8-byte INPUT reports), `usb.src == "host"` (Protek's poll commands).

## Getting the captures back to the host

Win10 includes an OpenSSH client, and `setup-vm.sh` enabled sshd on the host.
From a Windows command prompt in the VM (the NAT gateway 192.168.122.1 is the
host):

```
scp C:\captures\*.pcapng <your-user>@192.168.122.1:Projects/koblenz-ups-linux/evidence/captures/
```

## Troubleshooting

- **UPS not visible in the guest**: check `./vm/attach-ups.sh status` on the
  host. If attached but Windows Device Manager shows nothing, the low-speed
  device may not like the xHCI controller — in virt-manager change the USB
  controller model to "USB 2" (ICH9 EHCI + UHCI companions) and re-attach.
- **Protek doesn't find the UPS**: confirm Windows sees a HID device appear
  and disappear when you attach/detach. Protek may need a restart after the
  device appears.
- **Wireshark shows no packets**: USBPcap needs the *root hub* that the UPS
  hangs off; try each USBPcapN interface, or re-run the USBPcap installer.
