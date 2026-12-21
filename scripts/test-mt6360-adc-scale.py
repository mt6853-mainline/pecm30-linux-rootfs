#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Check actual MT6360 ADC scale/offset callbacks against documented IIO units."""
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    driver = (ROOT / 'linux/drivers/iio/adc/mt6360-adc.c').read_text()
    header = driver[driver.index('#define MT6360_REG_PMUCHGCTRL3'):driver.index('struct mt6360_adc_data')]
    funcs = driver[driver.index('static int mt6360_adc_read_scale'):driver.index('static int mt6360_adc_read_raw')]
    code = r'''
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <math.h>
#define GENMASK(h,l) ((~0U >> (31-(h))) & (~0U << (l)))
#define BIT(n) (1U << (n))
#define IIO_VAL_INT 1
#define IIO_VAL_FRACTIONAL 2
struct regmap { unsigned int aicr; int error; };
struct mt6360_adc_data { struct regmap *regmap; };
static int regmap_read(struct regmap *map, unsigned int reg, unsigned int *val) {
    if (map->error) return map->error;
    *val = map->aicr;
    return 0;
}
'''+header+funcs+r'''
static double value(int type, int val, int val2) {
    assert(type == IIO_VAL_INT || type == IIO_VAL_FRACTIONAL);
    return type == IIO_VAL_INT ? val : (double)val / val2;
}
int main(void) {
    struct regmap map = {0};
    struct mt6360_adc_data adc = {.regmap = &map};
    const double expected[] = {1.25,6.25,2.5,1.25,1.25,1.9,2.5,1.25,1050,1.25,1.25};
    for (int ch = 0; ch < MT6360_CHAN_MAX; ch++) {
        int val=0,val2=0;
        int ret=mt6360_adc_read_scale(&adc,ch,&val,&val2);
        assert(fabs(value(ret,val,val2)-expected[ch]) < 1e-9);
        ret=mt6360_adc_read_offset(&adc,ch,&val,&val2);
        double offset=value(ret,val,val2);
        assert(fabs(offset-(ch == MT6360_CHAN_TEMP_JC ? -1600.0/21 : 0)) < 1e-9);
        if (ch == MT6360_CHAN_TEMP_JC) {
            const int raw[] = {0,76,108,200,65535};
            for (unsigned int n=0;n<sizeof(raw)/sizeof(raw[0]);n++)
                assert(fabs((raw[n]+offset)*expected[ch]-(raw[n]*1050.0-80000)) < 1e-6);
        }
    }
    for (int setting=0; setting<64; setting++) {
        int val=0,val2=0;
        map.aicr=setting << MT6360_AICR_SHFT;
        int ret=mt6360_adc_read_scale(&adc,MT6360_CHAN_IBUS,&val,&val2);
        assert(fabs(value(ret,val,val2)-(setting < MT6360_AICR_400MA ? 1.9 : 2.5)) < 1e-9);
    }
    map.error=-EIO;
    int val=0,val2=0;
    assert(mt6360_adc_read_scale(&adc,MT6360_CHAN_IBUS,&val,&val2) == -EIO);
    assert(mt6360_adc_read_scale(&adc,MT6360_CHAN_MAX,&val,&val2) == -EINVAL);
    assert(808*expected[MT6360_CHAN_VBUSDIV5] == 5050);
    puts("PASS: all 11 ADC scales in mV/mA/mC, temperature intercept, all 64 AICR settings, regmap failure");
}
'''
    with tempfile.TemporaryDirectory(prefix='mt6360-adc-test-') as d:
        path=Path(d)
        (path/'test.c').write_text(code)
        subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-parameter',
                        '-fsanitize=undefined,bounds','-fno-sanitize-recover=all',
                        str(path/'test.c'),'-o',str(path/'test')],check=True)
        subprocess.run([str(path/'test')],check=True)


if __name__ == '__main__':
    main()
