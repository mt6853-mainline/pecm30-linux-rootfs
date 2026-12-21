#!/usr/bin/env python3
"""Bit-bang an AW87339 register read on PECM30 I2C6 pins.

This bypasses the MediaTek I2C controller while keeping the same pins and
reset GPIO.  Run it on the PECM30 mainline system as root.  It leaves the pins
in GPIO mode; reboot before using the normal I2C driver again.
"""

import argparse
import mmap
import os
import struct
import time

BASE_GPIO = 0x10005000
BASE_IOCFG_TL = 0x11f30000

SCL = {"mode": (0x3D0, 20), "dir": (0x030, 13), "do": (0x130, 13),
       "di": (0x230, 13), "ies": (0x040, 17)}
SDA = {"mode": (0x3D0, 24), "dir": (0x030, 14), "do": (0x130, 14),
       "di": (0x230, 14), "ies": (0x040, 18)}
RESET = {"mode": (0x410, 12), "dir": (0x040, 11), "do": (0x140, 11)}


class Pins:
    def __init__(self):
        fd = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
        self.gpio = mmap.mmap(fd, 4096, offset=BASE_GPIO)
        self.tl = mmap.mmap(fd, 4096, offset=BASE_IOCFG_TL)
        self.fd = fd

    @staticmethod
    def _read(mm, offset):
        return struct.unpack_from("<I", mm, offset)[0]

    @staticmethod
    def _write(mm, offset, value):
        struct.pack_into("<I", mm, offset, value)

    def _field(self, name, pin):
        if name in ("mode", "dir", "do", "di"):
            return self.gpio, pin[name]
        return self.tl, pin[name]

    def set_field(self, name, pin, value):
        mm, (offset, bit) = self._field(name, pin)
        reg = self._read(mm, offset)
        mask = 0xF << bit if name == "mode" else 1 << bit
        reg = (reg & ~mask) | ((value << bit) & mask)
        self._write(mm, offset, reg)

    def get_field(self, name, pin):
        mm, (offset, bit) = self._field(name, pin)
        return (self._read(mm, offset) >> bit) & 1

    def prepare(self, reset_high):
        for pin in (SCL, SDA):
            self.set_field("mode", pin, 0)
            self.set_field("ies", pin, 1)
        self.set_field("mode", RESET, 0)
        self.set_field("do", RESET, reset_high)
        self.set_field("dir", RESET, 1)
        for pin in (SCL, SDA):
            self.set_field("do", pin, 0)
            self.set_field("dir", pin, 0)
        time.sleep(0.05)

    def low(self, pin):
        self.set_field("do", pin, 0)
        self.set_field("dir", pin, 1)

    def release(self, pin):
        self.set_field("dir", pin, 0)

    def level(self, pin):
        return self.get_field("di", pin)


def delay():
    time.sleep(0.00002)


def start(pins):
    pins.release(SDA)
    pins.release(SCL)
    delay()
    pins.low(SDA)
    delay()
    pins.low(SCL)
    delay()


def stop(pins):
    pins.low(SDA)
    delay()
    pins.release(SCL)
    delay()
    pins.release(SDA)
    delay()


def write_byte(pins, value):
    for bit in range(7, -1, -1):
        if (value >> bit) & 1:
            pins.release(SDA)
        else:
            pins.low(SDA)
        delay()
        pins.release(SCL)
        delay()
        pins.low(SCL)
    pins.release(SDA)
    delay()
    pins.release(SCL)
    delay()
    ack = pins.level(SDA) == 0
    pins.low(SCL)
    delay()
    return ack


def read_byte(pins):
    value = 0
    for _ in range(8):
        pins.release(SDA)
        delay()
        pins.release(SCL)
        delay()
        value = (value << 1) | pins.level(SDA)
        pins.low(SCL)
        delay()
    pins.release(SDA)
    delay()
    pins.release(SCL)
    delay()
    ack = pins.level(SDA) == 0
    pins.low(SCL)
    delay()
    stop(pins)
    return value, ack


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--address", type=lambda value: int(value, 0), default=0x58)
    parser.add_argument("--register", type=lambda value: int(value, 0), default=0)
    parser.add_argument("--reset-low", action="store_true")
    args = parser.parse_args()

    pins = Pins()
    pins.prepare(not args.reset_low)
    start(pins)
    address_ack = write_byte(pins, args.address << 1)
    register_ack = write_byte(pins, args.register)
    start(pins)
    read_address_ack = write_byte(pins, (args.address << 1) | 1)
    value, data_ack = read_byte(pins)
    print(f"address_ack={address_ack} register_ack={register_ack} "
          f"read_address_ack={read_address_ack} data_ack={data_ack} "
          f"value=0x{value:02x}")


if __name__ == "__main__":
    main()
