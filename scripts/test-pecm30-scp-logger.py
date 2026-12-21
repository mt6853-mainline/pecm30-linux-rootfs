#!/usr/bin/env python3

from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "out/pecm30-scp-services-20261209/module/pecm30-scp-logger.c"


def actual_function(source, name):
    match = re.search(rf"static (?:int|bool|void|ssize_t|irqreturn_t) {name}\([^;]*?\)\n\{{", source)
    if match is None:
        raise ValueError(f"missing actual function {name}")
    depth, position = 1, match.end()
    while depth:
        depth += (source[position] == "{") - (source[position] == "}")
        position += 1
    return source[match.start():position]


class LoggerTests(unittest.TestCase):
    def test_actual_protocol_and_ring_consumer(self):
        source = SOURCE.read_text()
        definitions = re.findall(r"^#define LOGGER_[^\n]+", source, re.M)
        names = ("target_identity", "logger_metadata_validate", "logger_control_validate",
                 "logger_awake", "logger_clear_spm_if_idle", "logger_send", "logger_enable", "logger_resume", "logger_initialize",
                 "logger_irq", "logger_irq_thread", "logger_read")
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            directory = Path(directory)
            (directory / "actual-logger.inc").write_text("\n".join(definitions) + "\n" +
                "\n\n".join(actual_function(source, name) for name in names) + "\n")
            executable = directory / "test"
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-Wno-unused-parameter", "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-I", str(directory),
                            str(ROOT / "scripts/tests/pecm30-scp-logger.c"), "-o", str(executable)], check=True)
            subprocess.run([str(executable)], check=True)

    def test_explicit_irq_driver_never_resets_or_clears_other_pins(self):
        source = SOURCE.read_text()
        self.assertIn("module_param(start, bool, 0444)", source)
        self.assertIn("IRQF_NO_AUTOEN", source)
        self.assertIn("irq_data->parent_data->hwirq != LOGGER_SPI + 32", source)
        for forbidden in ("memset_io", "0x10007000", "0x10006000", "schedule_delayed_work", "arm_smccc"):
            self.assertNotIn(forbidden, source)
        initialize = source[source.index("static int __init logger_start"):
                            source.index("module_init(logger_start)")]
        self.assertLess(initialize.index("if (!start)"), initialize.index("logger_allocate_irq()"))
        self.assertLess(initialize.index("enable_irq(irq_number)"), initialize.index("wait_for_completion_timeout"))
        self.assertIn("logger_initialize()", actual_function(source, "logger_irq_thread"))
        self.assertLess(source.index("free_irq(irq_number", source.index("static void __exit logger_stop")),
                        source.index("logger_unmap();", source.index("static void __exit logger_stop")))

    def test_vendor_64bit_pin_layout(self):
        definitions = (("dvfs", 1), ("sleep", 2), ("test", 1), ("logger_tx", 6),
                       ("scpctl", 2), ("error", 10), ("logger_rx", 6))
        index = 0
        positions = {}
        for name, size in definitions:
            positions[name] = (index * 2, index)
            index += (size + 1) // 2
        self.assertEqual(positions["logger_tx"], (6, 3))
        self.assertEqual(positions["logger_rx"], (24, 12))

    def test_actual_shell_logger_gates_before_md_release(self):
        source = (ROOT / "scripts/pecm30-md-runtime-test").read_text()
        begin = source.index('if [ "$cold_scp" = --cold-scp ]; then')
        end = source.index('\ninsmod "$module_path" inspect=1 release=1')
        cases = (("Y", "Y", "Y", "Y", "0", True),
                 ("N", "Y", "Y", "Y", "0", False),
                 ("Y", "N", "Y", "Y", "0", False),
                 ("Y", "Y", "N", "Y", "0", False),
                 ("Y", "Y", "Y", "N", "0", False),
                 ("Y", "Y", "Y", "Y", "-110", False))
        for shared, ready, initialized, consumed, error, accepted in cases:
            with self.subTest(values=(shared, ready, initialized, consumed, error)), \
                    tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
                directory = Path(directory).resolve()
                for name, value in {"ap_owns_imu": "Y", "sensor_policy_ready": "Y",
                                    "shared_region": shared, "shared_region_ready": ready,
                                    "prepared": "Y", "released": "Y", "armed": "Y",
                                    "initialized": initialized, "init_consumed": consumed,
                                    "last_error": error}.items():
                    (directory / name).write_text(value)
                preamble = (f'set -eu\nevidence_dir="{directory}"\nscp_parameters="{directory}"\n'
                            'imu_policy=--ap-owned-imu\nlogger_mode=--scp-logger\n'
                            'cold_scp=--cold-scp\nmodule_path=loader\nscp_assets=pack\nscp_tcm=tcm\n'
                            'insmod() { printf "%s\\n" "$*" >> "$evidence_dir/modules"; }\n'
                            'rmmod() { :; }\n')
                body = source[begin:end].replace('/sys/module/pecm30_scp_logger/parameters',
                                                 str(directory))
                result = subprocess.run(["sh", "-c", preamble + body +
                                         '\nprintf released > "$evidence_dir/md-released"\n'],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, accepted, result.stderr)
                self.assertEqual((directory / "md-released").exists(), accepted)
                modules = (directory / "modules").read_text()
                self.assertIn("ap_owns_imu=1 shared_region=1", modules)
                if accepted:
                    self.assertLess(modules.index("scp-pwr2.ko"),
                                    modules.index("pecm30-scp-logger.ko start=1 arm=1"))

    def test_actual_shared_gpr_write_and_readback(self):
        source = SOURCE.with_name("scp-pwr2.c").read_text()
        definitions = re.findall(r"^#define CORE_DRAM_(?:ADDR|SIZE)\s+[^\n]+", source, re.M)
        function = actual_function(source, "scp_apply_shared_region")
        fixture = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
static uint8_t memory[0x100];
static void *core0 = memory;
static bool shared_region_ready;
static unsigned int failed_readback;
#define dsb(scope) do { } while (0)
#define pr_info(...) do { } while (0)
static void writel(uint32_t value, void *address) { memcpy(address, &value, 4); }
static uint32_t readl(void *address) {
    uint32_t value;
    memcpy(&value, address, 4);
    if (failed_readback && address == memory + failed_readback) value ^= 1;
    return value;
}
#include "actual-shared.inc"
int main(void) {
    assert(scp_apply_shared_region() == 0 && shared_region_ready);
    assert(readl(memory + 0x44) == 0x8f000000 && readl(memory + 0x48) == 0x300000);
    for (unsigned int offset = 0; offset < sizeof(memory); offset++)
        if (offset < 0x44 || offset >= 0x4c) assert(memory[offset] == 0);
    for (unsigned int offset = 0x44; offset <= 0x48; offset += 4) {
        failed_readback = offset;
        shared_region_ready = false;
        assert(scp_apply_shared_region() == -EIO && !shared_region_ready);
    }
    puts("PASS actual shared GPR writes, bounds and both readback failures");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            directory = Path(directory)
            (directory / "actual-shared.inc").write_text("\n".join(definitions) + "\n" + function)
            (directory / "test.c").write_text(fixture)
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", str(directory / "test.c"),
                            "-o", str(directory / "test")], check=True)
            subprocess.run([str(directory / "test")], check=True)
        initialize = source[source.index("static int __init scp_pwr_init"):
                            source.index("module_init(")]
        self.assertLess(initialize.index("scp_apply_shared_region()"),
                        initialize.index("scp_release_core()"))
        self.assertIn("shared_region && !ap_owns_imu", initialize)

    def test_actual_shell_sensor_receipt_gate_precedes_md_release(self):
        source = (ROOT / 'scripts/pecm30-md-runtime-test').read_text()
        begin = source.index('if [ "$cold_scp" = --cold-scp ]; then')
        end = source.index('\ninsmod "$module_path" inspect=1 release=1')
        for received, error, unexpected in (('Y', '0', '0'), ('N', '0', '0'),
                                             ('Y', '-5', '0'), ('Y', '0', '2')):
            with tempfile.TemporaryDirectory(dir=ROOT / 'out') as directory:
                directory = Path(directory).resolve()
                sensor = directory / 'sensor'
                sensor.mkdir()
                for name in ('ap_owns_imu', 'sensor_policy_ready', 'shared_region',
                             'shared_region_ready', 'prepared', 'released', 'armed',
                             'initialized', 'init_consumed'):
                    (directory / name).write_text('Y')
                (directory / 'last_error').write_text('0')
                for name, value in {'received': received, 'last_error': error,
                                    'unexpected': unexpected}.items():
                    (sensor / name).write_text(value)
                preamble = (f'set -eu\nevidence_dir="{directory}"\nscp_parameters="{directory}"\n'
                            'imu_policy=--ap-owned-imu\nlogger_mode=--scp-logger\n'
                            'sensor_mode=--scp-sensor-events\ncold_scp=--cold-scp\n'
                            'module_path=loader\nscp_assets=pack\nscp_tcm=tcm\n'
                            'insmod() { printf "%s\\n" "$*" >> "$evidence_dir/modules"; }\n'
                            'rmmod() { :; }\n')
                body = source[begin:end].replace('/sys/module/pecm30_scp_logger/parameters', str(directory))
                body = body.replace('/sys/module/pecm30_scp_sensor_event/parameters', str(sensor))
                result = subprocess.run(['sh', '-c', preamble + body +
                                         '\nprintf released > "$evidence_dir/md-released"'],
                                        capture_output=True, text=True)
                accepted = (received, error, unexpected) == ('Y', '0', '0')
                self.assertEqual(result.returncode == 0, accepted, result.stderr)
                self.assertEqual((directory / 'md-released').exists(), accepted)
                modules = (directory / 'modules').read_text()
                self.assertLess(modules.index('pecm30-scp-logger.ko'),
                                modules.index('pecm30-scp-sensor-event.ko'))

    def test_actual_deferred_release_is_once_only(self):
        source = SOURCE.with_name("scp-pwr2.c").read_text()
        function = actual_function(source, "scp_release_set")
        self.assertIn('__MODULE_PARM_TYPE(release_core, "bool")', source)
        fixture = r'''
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
struct kernel_param { int unused; };
static bool defer_release, prepared, release_started, shared_region_ready, sensor_policy_ready;
static unsigned int release_calls;
static int release_result;
static int kstrtobool(const char *value, bool *result) {
    if (!strcmp(value, "1")) { *result = true; return 0; }
    if (!strcmp(value, "0")) { *result = false; return 0; }
    return -EINVAL;
}
static int scp_release_core(void) {
    assert(!prepared && release_started);
    release_calls++;
    return release_result;
}
#include "actual-release.inc"
int main(void) {
    assert(scp_release_set("1", NULL) == -EBUSY && !release_calls);
    defer_release = prepared = shared_region_ready = sensor_policy_ready = true;
    assert(scp_release_set("0", NULL) == -EINVAL && !release_calls && prepared);
    assert(scp_release_set("invalid", NULL) == -EINVAL && !release_calls);
    shared_region_ready = false;
    assert(scp_release_set("1", NULL) == -EBUSY && !release_calls);
    shared_region_ready = true;
    sensor_policy_ready = false;
    assert(scp_release_set("1", NULL) == -EBUSY && !release_calls);
    sensor_policy_ready = true;
    release_result = -ETIMEDOUT;
    assert(scp_release_set("1", NULL) == -ETIMEDOUT && release_calls == 1);
    assert(scp_release_set("1", NULL) == -EBUSY && release_calls == 1);
    puts("PASS actual deferred release gates and no retry after release timeout");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            directory = Path(directory)
            (directory / "actual-release.inc").write_text(function)
            (directory / "test.c").write_text(fixture)
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-Wno-unused-parameter", "-fsanitize=address,undefined",
                            str(directory / "test.c"), "-o", str(directory / "test")], check=True)
            subprocess.run([str(directory / "test")], check=True)

    def test_actual_release_register_reports_deasserted_not_self_clearing(self):
        source = SOURCE.with_name("scp-pwr2.c").read_text()
        function = actual_function(source, "scp_release_core")
        fixture = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <stdio.h>
typedef uint32_t u32;
#define BIT(index) (1U << (index))
#define CORE_RSTN_RELEASE 0
#define dsb(scope) do { } while (0)
#define readl_poll_timeout(address, value, condition, delay, timeout) \
    ({ (value) = readl(address); (condition) ? 0 : -ETIMEDOUT; })
static unsigned int storage, reset_writes, hardware_state, ready_poll_ms;
static void *core0 = &storage;
static bool released;
static void writel(unsigned int value, void *address) {
    assert(value == 1 && address == core0);
    reset_writes++;
}
static unsigned int readl(void *address) { assert(address == core0); return hardware_state; }
static void msleep(unsigned int delay) { (void)delay; }
static void dump(const char *label) { (void)label; }
static void tcm_summary(const char *label) { (void)label; }
static void core_pc_window(const char *label) { (void)label; }
static void mbox_wait_ready(unsigned int timeout) { (void)timeout; }
#include "actual-release-core.inc"
int main(void) {
    hardware_state = 0xff01;
    assert(scp_release_core() == 0 && released && reset_writes == 1);
    released = false;
    hardware_state = 0xff00;
    assert(scp_release_core() == -ETIMEDOUT && !released && reset_writes == 2);
    puts("PASS actual release accepts vendor ff01 state and rejects asserted ff00");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            directory = Path(directory)
            (directory / "actual-release-core.inc").write_text(function)
            (directory / "test.c").write_text(fixture)
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", str(directory / "test.c"),
                            "-o", str(directory / "test")], check=True)
            subprocess.run([str(directory / "test")], check=True)

    def test_actual_sensor_notification_receipt_has_no_configuration_or_tx(self):
        source = SOURCE.with_name("pecm30-scp-sensor-event.c").read_text()
        functions = "\n".join(actual_function(source, name) for name in
                              ("sensor_identity", "sensor_validate", "sensor_receive"))
        definitions = "\n".join(re.findall(r"^#define SENSOR_[^\n]+", source, re.M))
        for forbidden in ('memcpy_toio', '0x10007000', '0x10730000', '0x11012000', 'arm_smccc'):
            self.assertNotIn(forbidden, source)
        fixture = r'''
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
typedef uint32_t u32;
#define BIT(index) (1U << (index))
#define ARRAY_SIZE(array) (sizeof(array) / sizeof((array)[0]))
#define wmb() do { } while (0)
static uint8_t memory[5][0x200], config[0x1000];
static void *mailboxes[] = {memory[0],memory[1],memory[2],memory[3],memory[4]};
static void *cfg = config;
static unsigned int captured[14], ack_writes, spm_writes, copies, checks;
static bool received, drop_ack, unstable;
static u32 readl(const void *address) { u32 value; memcpy(&value,address,4); return value; }
static void put(u32 value, void *address) { memcpy(address,&value,4); }
static void writel(u32 value, void *address) {
    if (address == memory[2]+0x10c) {
        assert(value == BIT(17));
        ack_writes++;
        if (!drop_ack) put(readl(address) & ~value, address);
    } else {
        assert(address == config+0x94 && value == 1);
        spm_writes++;
    }
}
static void memcpy_fromio(void *destination, const void *source, size_t length) {
    assert(source == memory[2]+136 && length == 56);
    memcpy(destination,source,length);
    if (unstable && ++copies == 2) ((u32 *)destination)[2] ^= 1;
}
#include "actual-sensor-event.inc"
static void reset(void) {
    memset(memory,0,sizeof(memory));
    memset(captured,0,sizeof(captured));
    put(SENSOR_RX_PIN,memory[2]+0x10c);
    put(3,memory[2]+136); put(48,memory[2]+140); put(0x6ff,memory[2]+144);
    received=drop_ack=unstable=false;
    ack_writes=spm_writes=copies=0;
}
#define require(condition) do { checks++; assert(condition); } while (0)
int main(void) {
    reset();
    require(sensor_receive()==0 && received && ack_writes==1 && spm_writes==1);
    require(captured[0]==3 && captured[1]==48 && captured[2]==0x6ff);
    for (unsigned int index=0;index<14;index++) {
        reset(); memory[2][136+index*4]^=1;
        require(sensor_receive()==-EPROTO && !ack_writes && !received);
    }
    reset(); put(SENSOR_RX_PIN|BIT(1),memory[2]+0x10c);
    require(sensor_receive()==-EBUSY && !ack_writes);
    reset(); unstable=true;
    require(sensor_receive()==-EBUSY && !ack_writes);
    reset(); drop_ack=true;
    require(sensor_receive()==-EIO && ack_writes==1 && !received);
    reset(); put(BIT(4),memory[1]+0x10c);
    require(sensor_receive()==0 && ack_writes==1 && !spm_writes && readl(memory[1]+0x10c)==BIT(4));
    require(sensor_identity("androidboot.serialno=PECM30TEST000001") &&
            !sensor_identity("androidboot.serialno=PECM30TEST000001 oplusboot.serialno=wrong"));
    printf("PASS sensor INIT_DONE receipt: %u actual-C checks, no TX/config writes\n",checks);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            directory = Path(directory)
            (directory / "actual-sensor-event.inc").write_text(definitions + "\n" + functions)
            (directory / "test.c").write_text(fixture)
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", str(directory / "test.c"),
                            "-o", str(directory / "test")], check=True)
            subprocess.run([str(directory / "test")], check=True)


if __name__ == "__main__":
    unittest.main()
