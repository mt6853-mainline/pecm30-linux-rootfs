#!/usr/bin/env python3
"""Exercise the actual T-PHY VBUS and role helpers against mock MMIO."""

from pathlib import Path
import re
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "out/pecm30-usb-local-validation"


def function(source, name):
    match = re.search(r"^static [^;{]*\b" + name + r"\([^;{]*\)\n\{", source, re.M)
    if match is None:
        raise ValueError(f"Cannot find driver helper {name}")
    depth = 1
    cursor = match.end()
    while depth:
        depth += (source[cursor] == "{") - (source[cursor] == "}")
        cursor += 1
    return source[match.start():cursor]


def test_controller_phy_errors(work):
    source = (ROOT / "linux/drivers/usb/mtu3/mtu3_plat.c").read_text()
    helpers = "\n".join(function(source, name) for name in (
        "ssusb_phy_init", "ssusb_phy_exit", "ssusb_phy_power_on", "ssusb_phy_power_off"))
    code = r'''
#include <assert.h>
#include <errno.h>
#include <stdio.h>
struct phy { unsigned int index, initialized, powered; };
struct ssusb_mtk { int num_phys; struct phy **phys; };
static int failed_index;
static int phy_init(struct phy *phy)
{
    if ((int)phy->index == failed_index)
        return -EIO;
    phy->initialized++;
    return 0;
}
static void phy_exit(struct phy *phy)
{
    assert(phy->initialized == 1);
    phy->initialized--;
}
static int phy_power_on(struct phy *phy)
{
    if ((int)phy->index == failed_index)
        return -EIO;
    phy->powered++;
    return 0;
}
static void phy_power_off(struct phy *phy)
{
    assert(phy->powered == 1);
    phy->powered--;
}
''' + helpers + r'''
int main(void)
{
    struct phy phys[4] = { 0 };
    struct phy *pointers[4];
    struct ssusb_mtk controller = { .phys = pointers };
    for (unsigned int index = 0; index < 4; index++) {
        phys[index].index = index;
        pointers[index] = &phys[index];
    }
    for (unsigned int count = 0; count <= 4; count++) {
        controller.num_phys = count;
        for (int failure = -1; failure < (int)count; failure++) {
            failed_index = failure;
            assert(ssusb_phy_init(&controller) == (failure < 0 ? 0 : -EIO));
            if (failure < 0)
                assert(ssusb_phy_exit(&controller) == 0);
            for (unsigned int index = 0; index < 4; index++)
                assert(phys[index].initialized == 0);
            assert(ssusb_phy_power_on(&controller) == (failure < 0 ? 0 : -EIO));
            if (failure < 0)
                ssusb_phy_power_off(&controller);
            for (unsigned int index = 0; index < 4; index++)
                assert(phys[index].powered == 0);
        }
    }
    puts("PASS: MTU3 PHY init/power errors propagate and roll back every earlier PHY");
    return 0;
}
'''
    (work / "controller.c").write_text(code)
    subprocess.run([
        "cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-sign-compare",
        "-fsanitize=undefined,bounds", "-fno-sanitize-recover=all",
        str(work / "controller.c"), "-o", str(work / "controller")], check=True)
    subprocess.run([str(work / "controller")], check=True)


def main():
    source = (ROOT / "linux/drivers/phy/mediatek/phy-mtk-tphy.c").read_text()
    constants = "\n".join(re.findall(
        r"^#define (?:U3P_U2PHYDTM1|P2C_(?:FORCE|RG)_(?:VBUSVALID|AVALID|SESSEND|IDDIG))\s+[^\n]+",
        source, re.M))
    helpers = "\n".join(function(source, name) for name in (
        "u2_phy_set_vbus_signals", "u2_phy_instance_set_mode"))
    platform_data = source.split("static const struct mtk_phy_pdata mt6853_pdata = {", 1)[1]
    assert ".force_vbus_signals = true" in platform_data.split("};", 1)[0]
    assert '"mediatek,mt6853-tphy", .data = &mt6853_pdata' in source
    for name, on in (("u2_phy_instance_power_on", "true"),
                     ("u2_phy_instance_power_off", "false")):
        assert f"u2_phy_set_vbus_signals(tphy, instance, {on})" in function(source, name)
    code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#define __iomem
#define BIT(position) (1U << (position))
typedef uint32_t u32;
struct mtk_phy_pdata { bool force_vbus_signals; };
struct mtk_tphy { const struct mtk_phy_pdata *pdata; };
struct u2phy_banks { void *com; };
struct mtk_phy_instance { struct u2phy_banks u2_banks; };
enum phy_mode { PHY_MODE_USB_DEVICE, PHY_MODE_USB_HOST, PHY_MODE_USB_OTG, PHY_MODE_OTHER };
static void *expected_register;
static unsigned int writes;
static u32 readl(void *address)
{
    assert(address == expected_register);
    return *(u32 *)address;
}
static void writel(u32 value, void *address)
{
    assert(address == expected_register);
    writes++;
    *(u32 *)address = value;
}
''' + constants + "\n" + helpers + r'''
int main(void)
{
    u32 registers[64] = { 0 };
    struct mtk_phy_pdata data = { 0 };
    struct mtk_tphy tphy = { .pdata = &data };
    struct mtk_phy_instance instance = { .u2_banks = { .com = registers } };
    u32 *dtm1 = &registers[U3P_U2PHYDTM1 / sizeof(u32)];
    const u32 force_mask = P2C_FORCE_VBUSVALID | P2C_FORCE_AVALID | P2C_FORCE_SESSEND;
    const u32 status_mask = P2C_RG_VBUSVALID | P2C_RG_AVALID | P2C_RG_SESSEND;
    const u32 unrelated[] = { 0, 0xffffffff, 0x5a5a5a5a, 0xa5a5a5a5 };
    expected_register = dtm1;
    assert(force_mask == (BIT(13) | BIT(12) | BIT(10)));
    for (unsigned int enabled = 0; enabled < 2; enabled++) {
        data.force_vbus_signals = enabled;
        for (unsigned int pattern = 0; pattern < 4; pattern++) {
            for (unsigned int setting = 0; setting < 256; setting++) {
                u32 original = (unrelated[pattern] & ~(force_mask | status_mask |
                                P2C_FORCE_IDDIG | P2C_RG_IDDIG));
                const u32 varied[] = {
                    P2C_FORCE_VBUSVALID, P2C_FORCE_AVALID, P2C_FORCE_SESSEND,
                    P2C_RG_VBUSVALID, P2C_RG_AVALID, P2C_RG_SESSEND,
                    P2C_FORCE_IDDIG, P2C_RG_IDDIG,
                };
                for (unsigned int position = 0; position < 8; position++)
                    if (setting & BIT(position))
                        original |= varied[position];
                for (unsigned int on = 0; on < 2; on++) {
                    *dtm1 = original;
                    writes = 0;
                    u2_phy_set_vbus_signals(&tphy, &instance, on);
                    u32 expected = original & ~status_mask;
                    if (enabled)
                        expected |= force_mask;
                    expected |= on ? P2C_RG_VBUSVALID | P2C_RG_AVALID : P2C_RG_SESSEND;
                    assert(*dtm1 == expected);
                    assert(writes == 1);
                    for (enum phy_mode mode = PHY_MODE_USB_DEVICE;
                         mode <= PHY_MODE_OTHER; mode++) {
                        *dtm1 = expected;
                        writes = 0;
                        u2_phy_instance_set_mode(&tphy, &instance, mode);
                        u32 role = expected;
                        switch (mode) {
                        case PHY_MODE_USB_DEVICE:
                            role |= P2C_FORCE_IDDIG | P2C_RG_IDDIG;
                            break;
                        case PHY_MODE_USB_HOST:
                            role = (role | P2C_FORCE_IDDIG) & ~P2C_RG_IDDIG;
                            break;
                        case PHY_MODE_USB_OTG:
                            role &= ~(P2C_FORCE_IDDIG | P2C_RG_IDDIG);
                            break;
                        default:
                            break;
                        }
                        assert(*dtm1 == role);
                        assert(writes == (mode != PHY_MODE_OTHER));
                        assert((*dtm1 & (force_mask | status_mask)) ==
                               (expected & (force_mask | status_mask)));
                    }
                }
            }
        }
    }
    puts("PASS: 4096 VBUS transitions, 16384 role checks, unrelated bits preserved");
    return 0;
}
'''
    WORK.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="tphy-vbus-", dir=WORK) as directory:
        work = Path(directory)
        (work / "test.c").write_text(code)
        subprocess.run([
            "cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
            "-fsanitize=undefined,bounds", "-fno-sanitize-recover=all",
            str(work / "test.c"), "-o", str(work / "test")], check=True)
        subprocess.run([str(work / "test")], check=True)
        test_controller_phy_errors(work)


if __name__ == "__main__":
    main()
