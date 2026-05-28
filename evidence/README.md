# evidence/

Raw and synthesized findings from the 2026-05-27 investigation session.

## Files

- **`nut-driver-attempts.md`** — every NUT driver tried, command lines used, and the relevant lines of debug output. Reference this before re-testing anything.
- **`usb-enumeration.txt`** — `lsusb`, `dmesg`, `hidraw`, and HID report descriptor for the device. The HID descriptor at the bottom is the *single most important artifact* — it proves the device uses vendor-defined usage page `0xFFA0`, not the standard HID Power Device Class.
- **`captures/`** — *(empty)* destination for `.pcapng` files from the Wireshark/USBPcap reverse-engineering session. See parent `CLAUDE.md` § "Phase 1 — Capture".

## How to reproduce the diagnostic state on a fresh machine

```bash
# 1. Install NUT
sudo apt-get install -y nut nut-client nut-server

# 2. Add the udev rule from configs/
sudo cp ../configs/62-nut-koblenz.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger --action=add --subsystem-match=usb
sudo udevadm trigger --action=add --subsystem-match=hidraw

# 3. Confirm hidraw access
ls -l /dev/hidraw*    # find the Koblenz one
# Confirm: crw-rw-r-- 1 root nut ...

# 4. Try the most informative driver (blazer_usb) — will fail with 12-byte (1.21 response
sudo tee /etc/nut/ups.conf > /dev/null <<'EOF'
maxretry = 3
[koblenz]
    driver = blazer_usb
    port = auto
    subdriver = krauler
    vendorid = 0000
    productid = 0003
    langid_fix = 0x409
EOF
sudo chown root:nut /etc/nut/ups.conf
sudo chmod 640 /etc/nut/ups.conf
sudo -u nut /lib/nut/blazer_usb -DDD -a koblenz
# Expect: "received 12 (12)" "read: (1.21" "short reply" — confirms protocol mismatch
```
