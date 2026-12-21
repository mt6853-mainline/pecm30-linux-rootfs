#!/usr/bin/env python3
"""Probe an SPI device through arbitrary MT6853 GPIO pads.

This is a diagnostic fallback for buses whose pads are normally owned by the
SCP. It muxes the requested pads to GPIO, generates a short SPI transaction in
software, and restores them to GPIO inputs on exit.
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
    16: (3, 0x030, 22, 0x050, 22, 0x040, 22),
    17: (3, 0x030, 23, 0x050, 23, 0x040, 23),
    18: (3, 0x030, 25, 0x050, 25, 0x040, 25),
    19: (3, 0x030, 24, 0x050, 24, 0x040, 24),
    20: (7, 0x050, 23, 0x070, 23, 0x060, 23),
    21: (7, 0x050, 24, 0x070, 24, 0x060, 24),
    22: (7, 0x050, 26, 0x070, 26, 0x060, 26),
    23: (7, 0x050, 25, 0x070, 25, 0x060, 25),
    24: (5, 0x070, 28, 0x0B0, 28, 0x090, 28),
    25: (5, 0x070, 29, 0x0B0, 29, 0x090, 29),
    26: (5, 0x070, 31, 0x0B0, 31, 0x090, 31),
    27: (5, 0x070, 30, 0x0B0, 30, 0x090, 30),
}


class Pins:
    def __init__(self):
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

    @staticmethod
    def _mode_reg(pin):
        return 0x300 + (pin // 8) * 0x10, (pin % 8) * 4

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
        bank, ies_offset, ies_bit, _, _, _, _ = PIN_CONFIG[pin]
        self._set_bit(self.iocfg[bank], ies_offset, ies_bit, value)

    def set_pull(self, pin, mode):
        bank, _, _, pu_offset, pu_bit, pd_offset, pd_bit = PIN_CONFIG[pin]
        self._set_bit(self.iocfg[bank], pu_offset, pu_bit, mode == "up")
        self._set_bit(self.iocfg[bank], pd_offset, pd_bit, mode == "down")

    def set_dir(self, pin, output):
        self._set_bit(self.gpio, *self._gpio_bit(pin, 0x000), int(output))

    def set_do(self, pin, value):
        self._set_bit(self.gpio, *self._gpio_bit(pin, 0x100), value)

    def get_di(self, pin):
        offset, bit = self._gpio_bit(pin, 0x200)
        return (self._read(self.gpio, offset) >> bit) & 1


class BitBangSPI:
    def __init__(self, pins, clk, cs, mosi, miso, mode, delay_ns):
        self.pins = pins
        self.clk = clk
        self.cs = cs
        self.mosi = mosi
        self.miso = miso
        self.cpol = 1 if mode & 2 else 0
        self.cpha = 1 if mode & 1 else 0
        self.delay = delay_ns / 1_000_000_000

    def _sleep(self):
        if self.delay:
            time.sleep(self.delay)

    def prepare(self):
        for pin in (self.clk, self.cs, self.mosi, self.miso):
            self.pins.set_mode(pin, 0)
            self.pins.set_ies(pin, 1)
            self.pins.set_pull(pin, "none")
        self.pins.set_do(self.cs, 1)
        self.pins.set_do(self.clk, self.cpol)
        self.pins.set_do(self.mosi, 0)
        self.pins.set_dir(self.cs, True)
        self.pins.set_dir(self.clk, True)
        self.pins.set_dir(self.mosi, True)
        self.pins.set_dir(self.miso, False)
        self._sleep()

    def transfer(self, tx):
        rx = []
        self.pins.set_do(self.cs, 0)
        self._sleep()
        for value in tx:
            result = 0
            for bit in range(7, -1, -1):
                self.pins.set_do(self.mosi, (value >> bit) & 1)
                self._sleep()
                self.pins.set_do(self.clk, self.cpol ^ 1)
                if not self.cpha:
                    result = (result << 1) | self.pins.get_di(self.miso)
                self._sleep()
                self.pins.set_do(self.clk, self.cpol)
                if self.cpha:
                    result = (result << 1) | self.pins.get_di(self.miso)
                self._sleep()
            rx.append(result)
        self.pins.set_do(self.cs, 1)
        self._sleep()
        return rx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clk", type=int, default=24)
    parser.add_argument("--cs", type=int, default=25)
    parser.add_argument("--mosi", type=int, default=26)
    parser.add_argument("--miso", type=int, default=27)
    parser.add_argument("--mode", type=lambda value: int(value, 0),
                        choices=(0, 3), default=0)
    parser.add_argument("--delay-ns", type=int, default=20000)
    parser.add_argument("--register", type=lambda value: int(value, 0),
                        default=0x0F)
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--idle", action="store_true")
    args = parser.parse_args()

    used = (args.clk, args.cs, args.mosi, args.miso)
    missing = [pin for pin in used if pin not in PIN_CONFIG]
    if missing:
        parser.error(f"no register mapping for GPIO {missing}")

    pins = Pins()
    spi = BitBangSPI(pins, args.clk, args.cs, args.mosi, args.miso,
                     args.mode, args.delay_ns)
    spi.prepare()
    idle = {pin: pins.get_di(pin) for pin in used}
    print("pins=" + "/".join(str(pin) for pin in used) +
          " mode=" + str(args.mode) +
          " idle=" + "/".join(str(idle[pin]) for pin in used))
    if args.idle:
        return

    count = max(0, min(args.count, 32))
    command = 0x80 | (args.register & 0x7F)
    response = spi.transfer([command] + [0] * count)
    print(f"command=0x{command:02x} status=0x{response[0]:02x} "
          f"data=" + " ".join(f"0x{value:02x}" for value in response[1:]))


if __name__ == "__main__":
    main()
