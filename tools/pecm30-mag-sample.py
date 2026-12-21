#!/usr/bin/env python3
"""Sample the PECM30 MMC5603 through i2c-dev and print an Android-style heading."""

import argparse
import math
from pathlib import Path
import re
import subprocess
import time

BUS = "1"
ADDR = "0x30"
CTRL0 = "0x1b"
STATUS = "0x18"
ZERO = 1 << 19
UT_PER_LSB = 0.00625
BYTE_RE = re.compile(r"0x([0-9a-fA-F]{2})")


def i2c(*args):
    command = ["sudo", "-n", "i2ctransfer", "-f", "-y", BUS, *args]
    return subprocess.check_output(command, text=True, stderr=subprocess.STDOUT)


def write_ctrl(value):
    i2c(f"w2@{ADDR}", CTRL0, f"0x{value:02x}")


def read_bytes(count):
    output = i2c(f"w1@{ADDR}", "0x00", f"r{count}")
    values = [int(value, 16) for value in BYTE_RE.findall(output)]
    if len(values) != count:
        raise RuntimeError(f"short I2C read ({len(values)} != {count}): {output!r}")
    return values


def wait_ready():
    for _ in range(100):
        output = i2c(f"w1@{ADDR}", STATUS, "r1")
        values = BYTE_RE.findall(output)
        if values and int(values[0], 16) & 0x40:
            return
        time.sleep(0.001)
    raise TimeoutError("MMC5603 measurement did not become ready")


def measure_once(set_reset):
    write_ctrl(set_reset)
    time.sleep(0.0015)
    write_ctrl(0x01)
    wait_ready()
    buf = read_bytes(9)
    return tuple(
        (((buf[2 * axis] << 12) | (buf[2 * axis + 1] << 4) |
          (buf[6 + axis] >> 4)) - ZERO)
        for axis in range(3)
    )


def measure():
    set_sample = measure_once(0x08)
    reset_sample = measure_once(0x10)
    return tuple((set_value - reset_value) / 2.0
                 for set_value, reset_value in zip(set_sample, reset_sample))


def iio_device(name):
    for path in Path("/sys/bus/iio/devices").glob("iio:device*"):
        name_path = path / "name"
        if name_path.exists() and name_path.read_text().strip() == name:
            return path
    return None


def read_axes(path, prefix):
    if not path:
        return None
    try:
        return tuple(int((path / f"{prefix}_{axis}_raw").read_text())
                     for axis in "xyz")
    except (FileNotFoundError, ValueError):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=float, default=20.0)
    parser.add_argument("--interval", type=float, default=0.5)
    parser.add_argument("--start-delay", type=float, default=5.0)
    parser.add_argument("--hard-iron-x", type=float, default=0.0,
                        help="X-axis hard-iron offset in raw LSB")
    parser.add_argument("--hard-iron-y", type=float, default=0.0,
                        help="Y-axis hard-iron offset in raw LSB")
    args = parser.parse_args()

    subprocess.run(["sudo", "-n", "systemctl", "stop", "iio-sensor-proxy.service"],
                   check=False)
    try:
        read_bytes(9)
        if args.start_delay:
            for remaining in range(math.ceil(args.start_delay), 0, -1):
                print(f"STARTING_IN {remaining}", flush=True)
                time.sleep(1)
        print("START", flush=True)
        accel_path = iio_device("lsm6dsm_accel")
        gyro_path = iio_device("lsm6dsm_gyro")
        started = time.monotonic()
        while time.monotonic() - started < args.duration:
            raw_x, raw_y, raw_z = measure()
            x, y, z = (value * UT_PER_LSB for value in (raw_x, raw_y, raw_z))
            centered_x = raw_x - args.hard_iron_x
            centered_y = raw_y - args.hard_iron_y
            device_x = -centered_y * UT_PER_LSB
            device_y = centered_x * UT_PER_LSB
            device_z = z
            heading = math.degrees(math.atan2(-device_x, device_y)) % 360.0
            horizontal = math.hypot(device_x, device_y)
            print(f"{time.monotonic() - started:6.2f}s "
                  f"raw=({raw_x:8.1f},{raw_y:8.1f},{raw_z:8.1f}) "
                  f"uT=({x:8.2f},{y:8.2f},{z:8.2f}) "
                  f"horizontal={horizontal:7.2f} heading={heading:6.1f} "
                  f"accel={read_axes(accel_path, 'in_accel')} "
                  f"gyro={read_axes(gyro_path, 'in_anglvel')}",
                  flush=True)
            time.sleep(args.interval)
    finally:
        subprocess.run(["sudo", "-n", "systemctl", "start", "iio-sensor-proxy.service"],
                       check=False)


if __name__ == "__main__":
    main()
