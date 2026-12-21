#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Execute PMIC ADC callbacks against captured PECM30 data and mocked register I/O."""
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    driver = (ROOT / 'linux/drivers/iio/adc/mt6359-auxadc.c').read_text()
    callbacks = driver[driver.index('static int mt6358_read_imp('):driver.index('static const struct mtk_pmic_auxadc_info mt6357_chip_info')]
    read_raw = driver[driver.index('static int mt6359_auxadc_read_raw('):driver.index('static const struct iio_info mt6359_auxadc_iio_info')]
    harness = (ROOT / 'scripts/tests/mt6359-auxadc.c').read_text()
    harness = harness.replace('/* DRIVER_CALLBACKS */', callbacks + read_raw)
    with tempfile.TemporaryDirectory(prefix='mt6359-auxadc-') as d:
        path = Path(d)
        (path / 'test.c').write_text(harness)
        subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                        '-Wno-unused-parameter', '-fsanitize=undefined,bounds',
                        '-fno-sanitize-recover=all', str(path / 'test.c'),
                        '-o', str(path / 'test')], check=True)
        subprocess.run([str(path / 'test')], check=True)


if __name__ == '__main__':
    main()
