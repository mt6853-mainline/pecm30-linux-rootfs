#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Check the MT6360 charge policy callbacks against a mocked register map."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def slice_between(text, start, end):
    begin = text.index(start)
    return text[begin:text.index(end, begin)]


def main():
    driver = (ROOT / 'linux/drivers/power/supply/mt6360_charger.c').read_text()
    defines = slice_between(driver, '#define MT6360_PMU_CHG_CTRL1',
                            'static const struct linear_range mt6360_chg_range')
    ranges = slice_between(driver, 'static const struct linear_range mt6360_chg_range',
                           '\nstruct mt6360_chg_info')
    getters = slice_between(driver, 'static int mt6360_charger_get_ichg',
                            'static int mt6360_charger_set_online')
    chrdet = slice_between(driver, 'static int mt6360_get_chrdet_ext_stat',
                           'static int mt6360_charger_get_online')
    setters = slice_between(driver, 'static int mt6360_charger_set_online',
                            'static const char *mt6360_charger_usb_type_name')
    policy = slice_between(driver, 'static const char *mt6360_charger_usb_type_name',
                           'static int mt6360_charger_get_property')
    setprop = slice_between(driver, 'static int mt6360_charger_set_property',
                            'static int mt6360_charger_property_is_writeable')
    supply = (ROOT / 'linux/include/linux/power_supply.h').read_text()
    usb_types = slice_between(supply, 'POWER_SUPPLY_USB_TYPE_UNKNOWN = 0,',
                              '};')

    code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

#define GENMASK(h,l) ((~0U >> (31 - (h))) & (~0U << (l)))
#define BIT(n) (1U << (n))
typedef unsigned int u32;
typedef unsigned char u8;

struct device { const char *name; };
#define dev_warn(dev, fmt, ...) do { printf("WARN: " fmt, ##__VA_ARGS__); } while (0)
#define dev_info(dev, fmt, ...) do { printf("INFO: " fmt, ##__VA_ARGS__); } while (0)

struct linear_range {
	unsigned int min, min_sel, max_sel, step;
};
#define LINEAR_RANGE(_min,_min_sel,_max_sel,_step) { .min = _min, .min_sel = _min_sel, \
	.max_sel = _max_sel, .step = _step }
#define LINEAR_RANGE_IDX(_idx,_min,_min_sel,_max_sel,_step) [_idx] = \
	LINEAR_RANGE(_min,_min_sel,_max_sel,_step)

static int linear_range_get_value(const struct linear_range *r, unsigned int selector,
				  unsigned int *val)
{
	if (r->min_sel > selector || r->max_sel < selector)
		return -EINVAL;
	*val = r->min + (selector - r->min_sel) * r->step;
	return 0;
}

static unsigned int max_value(const struct linear_range *r)
{
	return r->min + (r->max_sel - r->min_sel) * r->step;
}

static void linear_range_get_selector_within(const struct linear_range *r, unsigned int val,
					     unsigned int *selector)
{
	if (r->min > val) {
		*selector = r->min_sel;
		return;
	}
	if (max_value(r) < val) {
		*selector = r->max_sel;
		return;
	}
	*selector = r->step ? (val - r->min) / r->step + r->min_sel : r->min_sel;
}

union power_supply_propval { int intval; };

enum {''' + usb_types + r'''};

#define REGS 0x400
struct regmap {
	u32 reg[REGS];
	u32 seq[64];
	int seq_len;
};

static int regmap_read(struct regmap *m, unsigned int r, u32 *val)
{
	*val = m->reg[r];
	return 0;
}

static int regmap_update_bits(struct regmap *m, unsigned int r, u32 mask, u32 val)
{
	assert(r < REGS);
	m->reg[r] = (m->reg[r] & ~mask) | (val & mask);
	if (m->seq_len < (int)(sizeof(m->seq) / sizeof(m->seq[0])))
		m->seq[m->seq_len++] = r;
	return 0;
}

struct mt6360_chg_info {
	struct device *dev;
	struct regmap *regmap;
	u32 ichg, aicr_sdp, aicr_cdp, aicr_dcp, aicr_pd, mivr, ieoc, iprec;
	int psy_usb_type;
	int chgdet_lock;
};

struct power_supply { int id; };

enum power_supply_property {
	POWER_SUPPLY_PROP_ONLINE = 0,
	POWER_SUPPLY_PROP_CONSTANT_CHARGE_CURRENT,
	POWER_SUPPLY_PROP_CONSTANT_CHARGE_VOLTAGE,
	POWER_SUPPLY_PROP_INPUT_CURRENT_LIMIT,
	POWER_SUPPLY_PROP_INPUT_VOLTAGE_LIMIT,
	POWER_SUPPLY_PROP_PRECHARGE_CURRENT,
	POWER_SUPPLY_PROP_CHARGE_TERM_CURRENT,
};

static struct mt6360_chg_info *mci_global;

static void *power_supply_get_drvdata(struct power_supply *psy)
{
	(void)psy;
	return mci_global;
}

#define mutex_lock(m) do { (void)(m); } while (0)
#define mutex_unlock(m) do { (void)(m); } while (0)

''' + defines + ranges + chrdet + getters + setters + policy + setprop + r'''
static struct device fake_dev = { .name = "mt6360-chg" };

static void reset(struct mt6360_chg_info *mci)
{
	memset(mci->regmap->reg, 0, sizeof(mci->regmap->reg));
	mci->regmap->seq_len = 0;
}

static void defaults(struct mt6360_chg_info *mci)
{
	mci->ichg = 2000000;
	mci->aicr_sdp = 500000;
	mci->aicr_cdp = 1500000;
	mci->aicr_dcp = 1500000;
	mci->mivr = 4400000;
	mci->ieoc = 150000;
	mci->iprec = 200000;
}

static void check_limits(struct mt6360_chg_info *mci, u32 aicr_selector)
{
	struct regmap *m = mci->regmap;

	/* ICHG 2.0A -> (2000000-100000)/100000 = 19, bits 7:2 */
	assert((m->reg[MT6360_PMU_CHG_CTRL7] & MT6360_ICHG_MASK) >> MT6360_ICHG_SHFT == 19);
	/* AICR per source type, bits 7:2 */
	assert((m->reg[MT6360_PMU_CHG_CTRL3] & MT6360_IAICR_MASK) >> MT6360_IAICR_SHFT ==
	       aicr_selector);
	/* MIVR 4.4V -> (4400000-3900000)/100000 = 5, bits 7:1 of CTRL6 */
	assert((m->reg[MT6360_PMU_CHG_CTRL6] & MT6360_VMIVR_MASK) >> MT6360_VMIVR_SHFT == 5);
	/* precharge 200mA -> selector 2, bits 3:0 */
	assert((m->reg[MT6360_PMU_CHG_CTRL8] & MT6360_IPREC_MASK) >> MT6360_IPREC_SHFT == 2);
	/* termination 150mA -> selector 1, bits 7:4 */
	assert((m->reg[MT6360_PMU_CHG_CTRL9] & MT6360_IEOC_MASK) >> MT6360_IEOC_SHFT == 1);
	/* charging must be enabled: not force-sleeping and CHG_EN set */
	assert(!(m->reg[MT6360_PMU_CHG_CTRL1] & MT6360_FSLP_MASK));
	assert(m->reg[MT6360_PMU_CHG_CTRL2] & MT6360_CHG_EN_MASK);
	/* ... and enabling must be the last thing done, after the input limit */
	assert(m->seq[m->seq_len - 1] == MT6360_PMU_CHG_CTRL2);
	assert(m->seq[m->seq_len - 2] == MT6360_PMU_CHG_CTRL1);
	assert(m->seq[m->seq_len - 3] == MT6360_PMU_CHG_CTRL3);
}

int main(void)
{
	struct regmap map;
	struct mt6360_chg_info info = { .dev = &fake_dev, .regmap = &map };
	struct mt6360_chg_info *mci = &info;
	struct power_supply psy = { .id = 0 };

	mci_global = mci;

	/* set_mivr must touch CHG_CTRL6 and must not disturb the IAICR field. */
	reset(mci);
	mci->mivr = 4400000;
	{
		union power_supply_propval val = { .intval = 4400000 };
		assert(mt6360_charger_set_mivr(mci, &val) == 0);
	}
	assert(map.reg[MT6360_PMU_CHG_CTRL3] == 0);
	assert((map.reg[MT6360_PMU_CHG_CTRL6] & MT6360_VMIVR_MASK) >> MT6360_VMIVR_SHFT == 5);

	/* Round trip through getters. */
	{
		union power_supply_propval val;
		assert(mt6360_charger_get_mivr(mci, &val) == 0);
		assert(val.intval == 4400000);
	}

	/* SDP: 500mA -> selector 8. */
	reset(mci);
	defaults(mci);
	mci->psy_usb_type = POWER_SUPPLY_USB_TYPE_SDP;
	mt6360_charger_apply_policy(mci, true);
	check_limits(mci, 8);

	/* CDP and DCP: 1.5A -> selector 28. */
	reset(mci);
	defaults(mci);
	mci->psy_usb_type = POWER_SUPPLY_USB_TYPE_CDP;
	mt6360_charger_apply_policy(mci, true);
	check_limits(mci, 28);

	reset(mci);
	defaults(mci);
	mci->psy_usb_type = POWER_SUPPLY_USB_TYPE_DCP;
	mt6360_charger_apply_policy(mci, true);
	check_limits(mci, 28);

	/* Unknown source must fall back to the SDP budget. */
	reset(mci);
	defaults(mci);
	mci->psy_usb_type = POWER_SUPPLY_USB_TYPE_UNKNOWN;
	mt6360_charger_apply_policy(mci, true);
	check_limits(mci, 8);

	/* Detach: force sleep, no other register touched. */
	reset(mci);
	mt6360_charger_apply_policy(mci, false);
	assert(map.reg[MT6360_PMU_CHG_CTRL1] & MT6360_FSLP_MASK);
	assert(!(map.reg[MT6360_PMU_CHG_CTRL2] & MT6360_CHG_EN_MASK));
	assert(map.seq_len == 2 && map.seq[0] == MT6360_PMU_CHG_CTRL1 &&
	       map.seq[1] == MT6360_PMU_CHG_CTRL2);
	assert(map.reg[MT6360_PMU_CHG_CTRL7] == 0);
	assert(map.reg[MT6360_PMU_CHG_CTRL6] == 0);

	/* Values outside the programmable range must clamp, not wrap. */
	reset(mci);
	mci->ichg = 9000000;
	mci->aicr_sdp = 9000000;
	mci->psy_usb_type = POWER_SUPPLY_USB_TYPE_SDP;
	mt6360_charger_apply_policy(mci, true);
	assert((map.reg[MT6360_PMU_CHG_CTRL7] & MT6360_ICHG_MASK) >> MT6360_ICHG_SHFT == 0x31);
	assert((map.reg[MT6360_PMU_CHG_CTRL3] & MT6360_IAICR_MASK) >> MT6360_IAICR_SHFT == 0x3f);

	/*
	 * Writing 1 to "online" must restore the whole policy, so leftover
	 * limits from a previous run cannot survive a start/stop cycle. Here a
	 * CDP source is attached while the input limit still says SDP (500 mA).
	 */
	reset(mci);
	defaults(mci);
	mci->psy_usb_type = POWER_SUPPLY_USB_TYPE_CDP;
	map.reg[MT6360_PMU_CHG_CTRL3] = 8 << MT6360_IAICR_SHFT;	/* stale 500 mA */
	map.reg[MT6360_PMU_FOD_STAT] = MT6360_CHRDET_EXT_MASK;	/* VBUS present */
	map.seq_len = 0;
	{
		union power_supply_propval val = { .intval = 1 };

		assert(mt6360_charger_set_property(&psy, POWER_SUPPLY_PROP_ONLINE, &val) == 0);
	}
	check_limits(mci, 28);

	/* Enabling with no VBUS must keep the path off and touch nothing else. */
	reset(mci);
	defaults(mci);
	mci->psy_usb_type = POWER_SUPPLY_USB_TYPE_UNKNOWN;
	{
		union power_supply_propval val = { .intval = 1 };

		assert(mt6360_charger_set_property(&psy, POWER_SUPPLY_PROP_ONLINE, &val) == 0);
	}
	assert(map.reg[MT6360_PMU_CHG_CTRL1] & MT6360_FSLP_MASK);
	assert(!(map.reg[MT6360_PMU_CHG_CTRL2] & MT6360_CHG_EN_MASK));
	assert(map.reg[MT6360_PMU_CHG_CTRL7] == 0);
	assert(map.reg[MT6360_PMU_CHG_CTRL3] == 0);

	/* Writing 0 only stops the path; programmed limits stay readable. */
	reset(mci);
	defaults(mci);
	mci->psy_usb_type = POWER_SUPPLY_USB_TYPE_CDP;
	mt6360_charger_apply_policy(mci, true);
	{
		union power_supply_propval val = { .intval = 0 };

		assert(mt6360_charger_set_property(&psy, POWER_SUPPLY_PROP_ONLINE, &val) == 0);
	}
	assert(map.reg[MT6360_PMU_CHG_CTRL1] & MT6360_FSLP_MASK);
	assert(!(map.reg[MT6360_PMU_CHG_CTRL2] & MT6360_CHG_EN_MASK));
	assert((map.reg[MT6360_PMU_CHG_CTRL7] & MT6360_ICHG_MASK) >> MT6360_ICHG_SHFT == 19);
	assert((map.reg[MT6360_PMU_CHG_CTRL3] & MT6360_IAICR_MASK) >> MT6360_IAICR_SHFT == 28);

	printf("mt6360 charge policy: all checks passed\n");
	return 0;
}
'''
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "harness.c"
        binary = Path(tmp) / "harness"
        source.write_text(code)
        subprocess.run(["gcc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-function", "-Wno-unused-parameter", "-O1",
                        "-o", str(binary), str(source)], check=True)
        result = subprocess.run([str(binary)], capture_output=True, text=True)
        print(result.stdout, end="")
        if result.returncode:
            print(result.stderr, end="")
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
