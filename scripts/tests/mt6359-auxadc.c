// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
/* Actual read callbacks with PECM30 battery samples and synthetic error cases. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

typedef uint16_t u16;
typedef uint32_t u32;
#define BIT(n) (1U << (n))
#define GENMASK(h, l) ((~0U >> (31 - (h))) & (~0U << (l)))
#define IIO_CHAN_INFO_SCALE 1
#define IIO_CHAN_INFO_RAW 0
#define IIO_VAL_INT 1
#define IIO_VAL_FRACTIONAL 2
#define MT6359_IMP0_CONV_EN BIT(0)
#define IMP_STOP_DELAY_US 150
#define scoped_guard(kind, lock) for (int once = 1; once; once = 0)
#define dev_warn(dev, ...) ((void)0)
enum {PMIC_AUXADC_ADC0, PMIC_AUXADC_IMP0, PMIC_AUXADC_IMP1,
      PMIC_AUXADC_IMP3, PMIC_FGADC_R_CON0, REG_COUNT};
enum {PMIC_AUXADC_CHAN_BATADC, PMIC_AUXADC_CHAN_VBAT, PMIC_AUXADC_CHAN_IBAT};
struct iio_chan_spec {unsigned int scan_index; struct {unsigned int realbits;} scan_type;};
struct regmap {u32 regs[256]; int fail_read; unsigned int writes;};
struct mt6359_auxadc;
struct mtk_pmic_auxadc_chan {unsigned int rdy_idx, rdy_mask; struct {int numerator, denominator;} r_ratio;};
struct mtk_pmic_auxadc_info {
    struct mtk_pmic_auxadc_chan *desc;
    const u16 *regs;
    unsigned int imp_adc_num, vref_mV;
    int (*read_imp)(struct mt6359_auxadc *, const struct iio_chan_spec *, int *, int *);
};
struct mt6359_auxadc {struct regmap *regmap; struct mtk_pmic_auxadc_info *chip_info; bool timed_out;};
struct iio_dev {struct mt6359_auxadc *data;};
static void *iio_priv(struct iio_dev *dev) {return dev->data;}
static int regmap_read(struct regmap *m, unsigned int reg, u32 *value) {
    assert(reg < 256);
    if ((int)reg == m->fail_read) return -EIO;
    *value=m->regs[reg]; return 0;
}
static int regmap_write(struct regmap *m, unsigned int reg, u32 value) {
    assert(reg < 256); m->regs[reg]=value; m->writes++; return 0;
}
#define regmap_read_poll_timeout(m,r,v,cond,delay,timeout) \
    ({int ret=regmap_read(m,r,&v);ret ? ret : ((cond) ? 0 : -ETIMEDOUT);})
static void fsleep(unsigned int us) {assert(us == IMP_STOP_DELAY_US);}
static int mt6358_start_imp_conv(struct mt6359_auxadc *adc, const struct iio_chan_spec *chan) {return 0;}
static void mt6358_stop_imp_conv(struct mt6359_auxadc *adc) {}
static int normal_raw=22353, resets;
static int mt6359_auxadc_read_adc(struct mt6359_auxadc *adc, const struct iio_chan_spec *chan, int *out) {
    *out=normal_raw;return 0;
}
static void mt6359_auxadc_reset(struct mt6359_auxadc *adc) {resets++;}
/* DRIVER_CALLBACKS */

int main(void) {
    u16 regs[REG_COUNT]={0x20,0x30,0x32,0x34,0x36};
    struct mtk_pmic_auxadc_chan desc[3]={0};
    for (unsigned int i=0;i<3;i++) {
        desc[i].rdy_idx=PMIC_AUXADC_IMP1;desc[i].rdy_mask=BIT(15);
        desc[i].r_ratio.numerator=7;desc[i].r_ratio.denominator=2;
    }
    struct mtk_pmic_auxadc_info info={.desc=desc,.regs=regs,.vref_mV=1800,
        .imp_adc_num=28,.read_imp=mt6359_read_imp};
    struct regmap map={.fail_read=-1};
    struct mt6359_auxadc adc={.regmap=&map,.chip_info=&info};
    struct iio_dev dev={.data=&adc};
    struct iio_chan_spec chan={.scan_index=PMIC_AUXADC_CHAN_VBAT,.scan_type.realbits=15};
    int val=0,val2=0;
    assert(mt6359_auxadc_read_raw(&dev,&chan,&val,&val2,IIO_CHAN_INFO_SCALE)==IIO_VAL_FRACTIONAL);
    assert(val==12600 && val2==65536);
    /* The captured IMP3 value 55120 includes bit15; the lower 15 bits are 22352. */
    map.regs[regs[PMIC_AUXADC_IMP1]]=BIT(15);
    map.regs[regs[PMIC_AUXADC_IMP3]]=55120;
    map.regs[regs[PMIC_FGADC_R_CON0]]=1;
    assert(mt6359_auxadc_read_raw(&dev,&chan,&val,&val2,IIO_CHAN_INFO_RAW)==IIO_VAL_INT);
    assert(val==22352 && map.regs[regs[PMIC_AUXADC_IMP0]]==0);
    assert(val*6300/32768==4297);
    /* Verify normal and impedance battery readings agree to one ADC count. */
    chan.scan_index=PMIC_AUXADC_CHAN_BATADC;
    assert(mt6359_auxadc_read_raw(&dev,&chan,&val,&val2,IIO_CHAN_INFO_RAW)==IIO_VAL_INT);
    assert(val==22353);
    /* Resolution and divider are both included for 12-bit and 15-bit channels. */
    for (unsigned int bits=12;bits<=15;bits+=3) {
        for (int div=1;div<=2;div++) {
            chan.scan_type.realbits=bits;desc[0].r_ratio.numerator=3;desc[0].r_ratio.denominator=div;
            assert(mt6359_auxadc_read_raw(&dev,&chan,&val,&val2,IIO_CHAN_INFO_SCALE)==IIO_VAL_FRACTIONAL);
            assert(val==5400 && val2==div*(int)(1U<<bits));
        }
    }
    chan.scan_type.realbits=15;chan.scan_index=PMIC_AUXADC_CHAN_VBAT;
    info.read_imp=mt6358_read_imp;
    map.regs[regs[PMIC_AUXADC_ADC0]+2*info.imp_adc_num]=55120;
    assert(mt6359_auxadc_read_raw(&dev,&chan,&val,&val2,IIO_CHAN_INFO_RAW)==IIO_VAL_INT && val==22352);
    info.read_imp=mt6359_read_imp;
    map.regs[regs[PMIC_AUXADC_IMP1]]=0;
    assert(mt6359_auxadc_read_raw(&dev,&chan,&val,&val2,IIO_CHAN_INFO_RAW)==-ETIMEDOUT);
    assert(adc.timed_out && !resets && map.regs[regs[PMIC_AUXADC_IMP0]]==0);
    assert(mt6359_auxadc_read_raw(&dev,&chan,&val,&val2,IIO_CHAN_INFO_RAW)==-ETIMEDOUT && resets==1);
    map.regs[regs[PMIC_AUXADC_IMP1]]=BIT(15);
    map.fail_read=regs[PMIC_AUXADC_IMP3];
    assert(mt6359_auxadc_read_raw(&dev,&chan,&val,&val2,IIO_CHAN_INFO_RAW)==-EIO);
    puts("PASS: PMIC ADC resolution/divider scales, captured 55120 -> 22352 -> 4297 mV, legacy IMP mask, timeout/reset/error paths");
}
