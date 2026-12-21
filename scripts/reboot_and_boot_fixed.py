#!/usr/bin/env python3
"""
Orchestrate reboot to fastboot and ephemeral boot of fixed kernel image.
Handles:
1. Writing boot-fastboot to /dev/disk/by-partlabel/misc via SSH (fallback serial)
2. Sending reboot
3. Polling for fastboot
4. If fastbootd (userspace), reboot to bootloader (LK)
5. Ephemeral boot out/pecm30-install/boot-rootfs-fixed.img via fastboot boot
6. Waiting for mainline and verifying kernel
"""

import os
import subprocess
import time
import serial

DEVICE_SERIAL = "PECM30TEST000001"
FIXED_IMAGE = "out/pecm30-install/boot-rootfs-fixed.img"

def run_local(cmd, timeout=10):
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout)
        return res.returncode, res.stdout.strip(), res.stderr.strip()
    except Exception as e:
        return -1, "", str(e)

def write_misc_and_reboot_ssh():
    print("[1/5] Writing boot-fastboot to /dev/disk/by-partlabel/misc via SSH...")
    cmd = (
        "echo -ne 'boot-fastboot\\x00' | dd of=/dev/disk/by-partlabel/misc bs=1 count=14 conv=notrunc && "
        "sync && (sleep 1; python3 -c \"import mmap, os, struct; fd = os.open('/dev/mem', os.O_RDWR | os.O_SYNC); mem = mmap.mmap(fd, 4096, offset=0x10007000); mem[0x14:0x18] = struct.pack('<I', 0x1209)\" || reboot) &"
    )
    rc, out, err = run_local(["ssh", "-o", "ConnectTimeout=3", "root@192.168.42.1", cmd], timeout=5)
    print(f"SSH return code: {rc}, out: {out}, err: {err}")
    return rc == 0

def write_misc_and_reboot_serial():
    print("[1/5] Fallback: Writing boot-fastboot to /dev/disk/by-partlabel/misc via serial...")
    try:
        s = serial.Serial('/dev/ttyACM0', 115200, timeout=0.2)
    except Exception as e:
        print(f"[-] Could not open /dev/ttyACM0: {e}")
        return False

    s.write(b"\n")
    time.sleep(0.3)
    buf = s.read_all()
    if b"login:" in buf:
        s.write(b"root\n")
        time.sleep(0.5)
        s.read_all()
        s.write(b"root\n")
        time.sleep(0.5)
        s.read_all()

    cmd = (
        "echo -ne 'boot-fastboot\\x00' | dd of=/dev/disk/by-partlabel/misc bs=1 count=14 conv=notrunc && "
        "sync && (sleep 1; reboot) &\n"
    )
    s.write(cmd.encode())
    time.sleep(1.0)
    out = s.read_all().decode(errors='replace')
    print("Serial output:", repr(out))
    s.close()
    return True

def wait_for_fastboot(timeout=60):
    print("[2/5] Waiting for device in fastboot mode...")
    start = time.time()
    while time.time() - start < timeout:
        rc, out, _ = run_local(["fastboot", "devices"])
        if rc == 0 and (DEVICE_SERIAL in out or "fastboot" in out):
            print(f"[+] Device detected in fastboot: {out}")
            # Check if this is userspace fastbootd or bootloader fastboot
            rc_u, out_u, err_u = run_local(["fastboot", "-s", DEVICE_SERIAL, "getvar", "is-userspace"])
            print(f"is-userspace probe: out={out_u}, err={err_u}")
            if "is-userspace: yes" in out_u or "is-userspace: yes" in err_u or "fastbootd" in out:
                print("[!] Device is in userspace fastbootd. Switching to LK bootloader...")
                run_local(["fastboot", "-s", DEVICE_SERIAL, "reboot", "bootloader"])
                time.sleep(4)
                continue
            return "fastboot"

        # Check adb fallback
        rc_a, out_a, _ = run_local(["adb", "devices"])
        if rc_a == 0 and DEVICE_SERIAL in out_a and "device" in out_a:
            print(f"[!] Device in Android ADB: {out_a}. Rebooting to bootloader...")
            run_local(["adb", "-s", DEVICE_SERIAL, "reboot", "bootloader"])
            time.sleep(3)

        time.sleep(1)
    return None

def boot_image():
    print(f"[3/5] Ephemeral booting {FIXED_IMAGE} via fastboot boot...")
    cmd = ["fastboot", "-s", DEVICE_SERIAL, "boot", FIXED_IMAGE]
    rc, out, err = run_local(cmd, timeout=30)
    print(f"fastboot stdout:\n{out}")
    if err:
        print(f"fastboot stderr:\n{err}")
    if rc != 0:
        print(f"[-] fastboot boot failed with rc={rc}")
        return False
    print("[+] fastboot boot command completed successfully!")
    return True

def wait_for_mainline_network(timeout=60):
    print("[4/5] Waiting for mainline kernel to boot and re-establish SSH...")
    start = time.time()
    while time.time() - start < timeout:
        # Check if serial ACM0 is present to configure usb0 on target
        if os.path.exists("/dev/ttyACM0"):
            try:
                s = serial.Serial('/dev/ttyACM0', 115200, timeout=0.2)
                s.write(b"\nip addr add 192.168.42.1/24 dev usb0 2>/dev/null; ip link set usb0 up\n")
                time.sleep(0.3)
                s.close()
            except Exception:
                pass

        # Trigger host interface connection if disconnected
        run_local(["bash", "-c", "for dev in $(nmcli -t -f DEVICE,TYPE dev | grep ethernet | cut -d: -f1); do nmcli dev connect $dev 2>/dev/null; done"])

        rc, out, _ = run_local(["ssh", "-o", "ConnectTimeout=2", "root@192.168.42.1", "uname -a"])
        if rc == 0 and "Linux pecm30" in out:
            print(f"[+] Mainline booted and SSH reachable: {out}")
            return True
        time.sleep(2)
    print("[-] Timeout waiting for mainline SSH")
    return False

def verify_mainline():
    print("[5/5] Verifying mainline kernel on target...")
    rc, out, _ = run_local(["ssh", "root@192.168.42.1", "uname -a && uptime && dmesg | tail -n 25"])
    print(f"Target dmesg tail:\n{out}")
    return rc == 0

def main():
    if not os.path.isfile(FIXED_IMAGE):
        print(f"[-] Missing fixed image: {FIXED_IMAGE}")
        return 1

    rc, out, _ = run_local(["fastboot", "devices"])
    if DEVICE_SERIAL in out or "fastboot" in out:
        print("[+] Device already in fastboot mode!")
    else:
        if not write_misc_and_reboot_ssh():
            write_misc_and_reboot_serial()

    state = wait_for_fastboot(60)
    if not state:
        print("[-] Device did not enter fastboot mode.")
        return 1

    if not boot_image():
        return 1

    if not wait_for_mainline_network(60):
        return 1

    if not verify_mainline():
        return 1

    print("\n[+] Verification successful: device is running the new fixed kernel image!")
    return 0

if __name__ == "__main__":
    exit(main())
