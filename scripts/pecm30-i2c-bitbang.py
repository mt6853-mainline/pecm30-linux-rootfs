#!/usr/bin/env python3
"""Probe an I2C device through arbitrary MT6853 GPIO pads.

The tool only touches the requested pads, leaves them muxed as GPIO, and is
intended for identifying unpopulated/unclaimed sensor buses on PECM30.
"""

import argparse
import mmap
import os
import struct
import time


BASE_GPIO = 0x10005000
IOCFG_BASES = {
    0: 0x10005000,
    1: 0x11c30000,
    2: 0x11c20000,
    3: 0x11d10000,
    4: 0x11d30000,
    5: 0x11d40000,
    6: 0x11e20000,
    7: 0x11ea0000,
    8: 0x11f30000,
}

# (IOCFG bank, IES offset, IES bit, PU offset, PU bit, PD offset, PD bit)
# Generated from mt6853_pin_{ies,pu,pd}_range in pinctrl-mt6853.c.
PIN_CONFIG = {
    101: (5, 0x070, 3, 0x0B0, 3, 0x090, 3),
    102: (5, 0x070, 7, 0x0B0, 7, 0x090, 7),
    24: (5, 0x070, 28, 0x0B0, 28, 0x090, 28),
    26: (5, 0x070, 31, 0x0B0, 31, 0x090, 31),
    103: (7, 0x050, 21, 0x070, 21, 0x060, 21),
    104: (7, 0x050, 22, 0x070, 22, 0x060, 22),
    115: (6, 0x050, 20, 0x070, 20, 0x060, 20),
    116: (6, 0x050, 21, 0x070, 21, 0x060, 21),
    117: (6, 0x050, 22, 0x070, 22, 0x060, 22),
    118: (6, 0x050, 23, 0x070, 23, 0x060, 23),
    141: (5, 0x070, 6, 0x0B0, 6, 0x090, 6),
    142: (5, 0x070, 10, 0x0B0, 10, 0x090, 10),
}


class Pins:
    def __init__(self, scl_pin, sda_pin):
        self.scl_pin = scl_pin
        self.sda_pin = sda_pin
        fd = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
        self.gpio = mmap.mmap(fd, 4096, offset=BASE_GPIO)
        self.iocfg = {
            bank: mmap.mmap(fd, 4096, offset=base)
            for bank, base in IOCFG_BASES.items()
        }
        self.fd = fd

    @staticmethod
    def _read(mm, offset):
        return struct.unpack_from("<I", mm, offset)[0]

    @staticmethod
    def _write(mm, offset, value):
        struct.pack_into("<I", mm, offset, value)

    @staticmethod
    def _gpio_bit(pin, base):
        return base + (pin // 32) * 0x10, pin % 32

    def _mode_reg(self, pin):
        return 0x300 + (pin // 8) * 0x10, (pin % 8) * 4

    def _ies_reg(self, pin):
        return PIN_CONFIG[pin][1], PIN_CONFIG[pin][2]

    def _set_bit(self, mm, offset, bit, value):
        reg = self._read(mm, offset)
        mask = 1 << bit
        reg = (reg & ~mask) | ((value << bit) & mask)
        self._write(mm, offset, reg)

    def _set_nibble(self, offset, bit, value):
        reg = self._read(self.gpio, offset)
        mask = 0xF << bit
        reg = (reg & ~mask) | ((value << bit) & mask)
        self._write(self.gpio, offset, reg)

    def set_mode(self, pin, value):
        self._set_nibble(*self._mode_reg(pin), value)

    def set_ies(self, pin, value):
        bank = PIN_CONFIG[pin][0]
        self._set_bit(self.iocfg[bank], *self._ies_reg(pin), value)

    def set_pull(self, pin, up):
        bank, _, _, pu_offset, pu_bit, pd_offset, pd_bit = PIN_CONFIG[pin]
        self._set_bit(self.iocfg[bank], pu_offset, pu_bit, int(up))
        self._set_bit(self.iocfg[bank], pd_offset, pd_bit, int(not up))

    def set_dir(self, pin, output):
        self._set_bit(self.gpio, *self._gpio_bit(pin, 0x000), int(output))

    def set_do(self, pin, value):
        self._set_bit(self.gpio, *self._gpio_bit(pin, 0x100), value)

    def get_di(self, pin):
        offset, bit = self._gpio_bit(pin, 0x200)
        return (self._read(self.gpio, offset) >> bit) & 1

    def prepare(self):
        for pin in (self.scl_pin, self.sda_pin):
            self.set_mode(pin, 0)
            self.set_ies(pin, 1)
            self.set_pull(pin, True)
            self.set_do(pin, 0)
            self.set_dir(pin, False)
        time.sleep(0.01)

    def low(self, pin):
        self.set_do(pin, 0)
        self.set_dir(pin, True)

    def release(self, pin):
        self.set_dir(pin, False)

    def level(self, pin):
        return self.get_di(pin)


def delay():
    time.sleep(0.00002)


def start(pins):
    pins.release(pins.sda_pin)
    pins.release(pins.scl_pin)
    delay()
    pins.low(pins.sda_pin)
    delay()
    pins.low(pins.scl_pin)
    delay()


def stop(pins):
    pins.low(pins.sda_pin)
    delay()
    pins.release(pins.scl_pin)
    delay()
    pins.release(pins.sda_pin)
    delay()


def write_byte(pins, value):
    for bit in range(7, -1, -1):
        if (value >> bit) & 1:
            pins.release(pins.sda_pin)
        else:
            pins.low(pins.sda_pin)
        delay()
        pins.release(pins.scl_pin)
        delay()
        pins.low(pins.scl_pin)
    pins.release(pins.sda_pin)
    delay()
    pins.release(pins.scl_pin)
    delay()
    ack = pins.level(pins.sda_pin) == 0
    pins.low(pins.scl_pin)
    delay()
    return ack


def read_byte(pins, ack):
    value = 0
    for _ in range(8):
        pins.release(pins.sda_pin)
        delay()
        pins.release(pins.scl_pin)
        delay()
        value = (value << 1) | pins.level(pins.sda_pin)
        pins.low(pins.scl_pin)
        delay()
    if ack:
        pins.low(pins.sda_pin)
    else:
        pins.release(pins.sda_pin)
    delay()
    pins.release(pins.scl_pin)
    delay()
    pins.low(pins.scl_pin)
    delay()
    if not ack:
        stop(pins)
    return value


def read_register(pins, address, register):
    start(pins)
    address_ack = write_byte(pins, address << 1)
    register_ack = write_byte(pins, register)
    start(pins)
    read_address_ack = write_byte(pins, (address << 1) | 1)
    value = read_byte(pins, True)
    stop(pins)
    return address_ack, register_ack, read_address_ack, value


def scan(pins, first, last):
    found = []
    for address in range(first, last + 1):
        start(pins)
        ack = write_byte(pins, address << 1)
        stop(pins)
        if ack:
            found.append(address)
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scl", type=int, required=True, help="SCL GPIO number")
    parser.add_argument("--sda", type=int, required=True, help="SDA GPIO number")
    parser.add_argument("--address", type=lambda value: int(value, 0),
                        default=0x6A)
    parser.add_argument("--register", type=lambda value: int(value, 0),
                        default=0x0F)
    parser.add_argument("--scan", action="store_true")
    parser.add_argument("--first", type=lambda value: int(value, 0), default=0x08)
    parser.add_argument("--last", type=lambda value: int(value, 0), default=0x77)
    parser.add_argument("--idle-only", action="store_true")
    args = parser.parse_args()

    missing = [pin for pin in (args.scl, args.sda) if pin not in PIN_CONFIG]
    if missing:
        parser.error(f"no register mapping for GPIO {missing}")

    pins = Pins(args.scl, args.sda)
    pins.prepare()
    print(f"pins={args.scl}/{args.sda} idle_scl={pins.level(args.scl)} "
          f"idle_sda={pins.level(args.sda)}")
    if args.idle_only:
        return
    if args.scan:
        found = scan(pins, args.first, args.last)
        print("found=" + " ".join(f"0x{address:02x}" for address in found))
        if not found:
            return
    address_ack, register_ack, read_ack, value = read_register(
        pins, args.address, args.register)
    print(f"address=0x{args.address:02x} register=0x{args.register:02x} "
          f"address_ack={address_ack} register_ack={register_ack} "
          f"read_ack={read_ack} value=0x{value:02x}")


if __name__ == "__main__":
    main()
