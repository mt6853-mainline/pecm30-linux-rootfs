#!/usr/bin/env python3
"""
Comprehensive hardware verification test suite for MT6853 PECM30 on upstream Linux v7.3.
Connects via pecm30-shell (telnet over USB RNDIS) and verifies all upstream hardware blocks.
"""
import time
import subprocess
import sys

def run_remote(cmd):
    try:
        proc = subprocess.run(
            ["python3", "scripts/pecm30-shell.py", cmd],
            capture_output=True,
            text=True,
            timeout=10
        )
        return proc.stdout.strip()
    except Exception as e:
        return f"ERROR: {e}"

def main():
    print("=== MT6853 PECM30 Mainline Hardware Verification Suite ===")
    
    # 1. System & Kernel version
    print("\n[1] Kernel & System:")
    uname = run_remote("uname -a")
    print(f"  Kernel: {uname}")
    
    # 2. Watchdog & TOPRGU
    print("\n[2] Watchdog (TOPRGU):")
    wdt_dev = run_remote("ls -l /dev/watchdog*")
    wdt_log = run_remote("dmesg | grep -iE 'wdt|watchdog'")
    print(f"  Device: {wdt_dev}")
    print(f"  Driver log: {wdt_log}")
    
    # 3. Hardware TRNG
    print("\n[3] Hardware TRNG:")
    rng_avail = run_remote("cat /sys/class/misc/hw_random/rng_available 2>/dev/null")
    rng_curr = run_remote("cat /sys/class/misc/hw_random/rng_current 2>/dev/null")
    entropy_avail = run_remote("cat /proc/sys/kernel/random/entropy_avail 2>/dev/null")
    print(f"  Available RNGs: {rng_avail}")
    print(f"  Current RNG: {rng_curr}")
    print(f"  System Entropy Avail: {entropy_avail}")
    
    # 4. GCE Mailbox
    print("\n[4] GCE Mailbox:")
    mbox = run_remote("ls -la /sys/bus/platform/devices/10228000.mailbox/driver 2>/dev/null")
    print(f"  GCE Mailbox driver binding: {mbox}")
    
    # 5. MT6360 Sub-PMIC & Regulators
    print("\n[5] MT6360 Sub-PMIC & Regulators:")
    regs = run_remote("for f in /sys/devices/platform/soc/11d00000.i2c/i2c-5/5-0034/regulator/regulator.*/name; do n=$(cat $f); v=$(cat $(dirname $f)/microvolts 2>/dev/null || echo -n); echo \"  $n: $v uV\"; done")
    chg = run_remote("cat /sys/class/power_supply/mt6360-chg.1.auto/uevent 2>/dev/null | grep -E 'STATUS|ONLINE|VOLTAGE|CURRENT' | head -n 4")
    print(f"  Detected MT6360 rails:\n{regs}")
    print(f"  MT6360 Charger Status:\n{chg}")
    
    # 6. Keypad Controller
    print("\n[6] Keypad Controller:")
    kpd = run_remote("cat /proc/bus/input/devices")
    print(f"  Input devices:\n{kpd}")
    
    # 7. MT6359 RTC
    print("\n[7] MT6359 RTC:")
    rtc = run_remote("ls -l /dev/rtc* 2>/dev/null")
    hwclock = run_remote("cat /sys/class/rtc/rtc0/time 2>/dev/null || hwclock -r 2>/dev/null")
    print(f"  RTC node: {rtc}")
    print(f"  RTC time: {hwclock}")
    
    # 8. UFS 2.1 Storage
    print("\n[8] UFS Storage:")
    ufs = run_remote("lsblk 2>/dev/null")
    print(f"  Block devices:\n{ufs}")
    
    # 9. SPI & I2C Peripherals
    print("\n[9] Low-speed Buses:")
    buses = run_remote("ls -l /dev/i2c* /dev/spi* 2>/dev/null")
    print(f"  Buses:\n{buses}")

    # 10. MSDC (SD/MMC Host Controller)
    print("\n[10] MSDC Host Controllers:")
    mmc_hosts = run_remote("ls -l /sys/class/mmc_host/ 2>/dev/null")
    mmc_dmesg = run_remote("dmesg | grep -iE 'mtk-sd|msdc|mmc[0-9]' | head -n 5")
    print(f"  MMC hosts: {mmc_hosts}")
    print(f"  MMC log: {mmc_dmesg}")

    # 11. Mali GPU (Panfrost)
    print("\n[11] Mali-G57 GPU (Panfrost):")
    dri_devs = run_remote("ls -l /dev/dri/ 2>/dev/null")
    panfrost_log = run_remote("dmesg | grep -iE 'panfrost|mali' | head -n 10")
    print(f"  DRI device nodes:\n{dri_devs}")
    print(f"  Panfrost log:\n{panfrost_log}")

    # 12. EFUSE (NVMEM)
    print("\n[12] EFUSE / NVMEM:")
    nvmem = run_remote("ls -l /sys/bus/nvmem/devices/ 2>/dev/null")
    efuse_log = run_remote("dmesg | grep -iE 'efuse|nvmem' | head -n 5")
    print(f"  NVMEM devices:\n{nvmem}")
    print(f"  EFUSE log:\n{efuse_log}")

    # 13. SoC AUXADC IIO
    print("\n[13] SoC AUXADC IIO:")
    iio_devs = run_remote("ls -l /sys/bus/iio/devices/ 2>/dev/null")
    auxadc_log = run_remote("dmesg | grep -iE 'auxadc' | head -n 5")
    print(f"  IIO devices:\n{iio_devs}")
    print(f"  AUXADC log:\n{auxadc_log}")

    # 14. PWM Controller
    print("\n[14] PWM Controller:")
    pwm_chips = run_remote("ls -l /sys/class/pwm/ 2>/dev/null")
    pwm_log = run_remote("dmesg | grep -iE 'pwm' | head -n 5")
    print(f"  PWM chips:\n{pwm_chips}")
    print(f"  PWM log:\n{pwm_log}")

    # 15. CONNSYS, Bluetooth & Wi-Fi
    print("\n[15] CONNSYS, Bluetooth & Wi-Fi:")
    rfkill = run_remote("rfkill list 2>/dev/null")
    bt_devs = run_remote("ls -l /sys/class/bluetooth/ 2>/dev/null")
    net_devs = run_remote("ip -br link 2>/dev/null")
    consys_log = run_remote("dmesg | grep -iE 'consys|bluetooth|btmtk|wmt|1100c000|wlan' | tail -n 25")
    print(f"  rfkill:\n{rfkill}")
    print(f"  Bluetooth devices: {bt_devs}")
    print(f"  Network devices: {net_devs}")
    print(f"  CONNSYS/BT kernel log:\n{consys_log}")
    
    print("\n=== Verification Finished ===")

if __name__ == "__main__":
    main()
