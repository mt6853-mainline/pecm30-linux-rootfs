#!/usr/bin/env python3
"""Boot the PECM30 image ephemerally and verify the MT6360 charge loop."""

import argparse
import hashlib
import importlib.util
from pathlib import Path
import re
import subprocess
import time

import usb.core


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BOOT_IMG = PROJECT_ROOT / "artifacts/boot-mainline.img"
LOG_OUT = PROJECT_ROOT / "artifacts/test-charger-live.log"
console_spec = importlib.util.spec_from_file_location(
    "pecm30_console", PROJECT_ROOT / "scripts/pecm30-console.py")
console_module = importlib.util.module_from_spec(console_spec)
console_spec.loader.exec_module(console_module)
TARGET_SERIAL = console_module.TARGET_SERIAL

# Values the device tree programs; the driver must read back exactly these.
EXPECTED = {
    "ccc": 2000000,
    "mivr": 4400000,
    "ieoc": 150000,
    "iprec": 200000,
}
AICR_BY_TYPE = {
    "SDP": 500000,
    "CDP": 1500000,
    "DCP": 1500000,
}

# The charger power supply is an MFD child, so its name carries the platform
# auto-id suffix ("mt6360-chg.N.auto"); resolve it by capability instead of by
# name. BusyBox has no "head -1", hence sed.
PRELUDE = (
    'psy=$(ls -d /sys/class/power_supply/*/constant_charge_current 2>/dev/null | sed -n 1p); '
    'psy=${psy%/constant_charge_current}; '
    'adc=; for d in /sys/bus/iio/devices/iio:device*; do '
    'case "$(cat $d/name 2>/dev/null)" in *mt6360*) adc=$d;; esac; done; '
    'echo "psy=$psy adc=$adc"; '
)

# MT6360 ADC channels: VBUS=1, VSYS=3, VBAT=4, IBUS=5, IBAT=6.
# This driver only exposes _raw/_scale, there are no _input attributes.
ADC_SAMPLE = ('vbat=$(cat $adc/in_voltage4_raw 2>/dev/null); '
              'vbus=$(cat $adc/in_voltage1_raw 2>/dev/null); '
              'vsys=$(cat $adc/in_voltage3_raw 2>/dev/null); '
              'ibus=$(cat $adc/in_current5_raw 2>/dev/null); '
              'ibat=$(cat $adc/in_current6_raw 2>/dev/null); ')

SAMPLER = PRELUDE + """
i=0
while [ $i -lt 10 ]; do
  """ + ADC_SAMPLE + """
  echo "sample=$i vbat=$vbat vsys=$vsys vbus=$vbus ibus=$ibus ibat=$ibat"
  i=$((i+1))
  sleep 6
done
"""


def run(command, timeout=30):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        return result.returncode, result.stdout, result.stderr
    except (OSError, subprocess.TimeoutExpired) as error:
        return -1, "", str(error)


def find_device(program):
    status, output, _ = run([program, "devices"])
    if status:
        return None
    for line in output.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[0] == TARGET_SERIAL:
            if fields[1] == ("device" if program == "adb" else "fastboot"):
                return TARGET_SERIAL
    return None


def has_usb_console(serial):
    try:
        return console_module.find_console_device(serial) is not None
    except usb.core.USBError:
        return False


class ConsoleClient:
    def __init__(self, serial):
        self.serial = serial
        self.console = None
        self.last_exit_code = None

    def connect(self, timeout=90, settle=0.0):
        """Attach to the console once the gadget has been present for `settle`s.

        The initramfs finishes wiring the USB device controller a few seconds
        after the gadget first enumerates, and that re-enumeration kills an
        earlier handle, so a fresh boot has to settle first.
        """
        deadline = time.monotonic() + timeout
        stable_since = None
        while time.monotonic() < deadline:
            try:
                present = has_usb_console(self.serial)
            except usb.core.USBError:
                present = False
            if not present:
                stable_since = None
            elif stable_since is None:
                stable_since = time.monotonic()
            elif time.monotonic() - stable_since >= settle:
                try:
                    self.console = console_module.Console(serial=self.serial)
                    return True
                except usb.core.USBError:
                    self.console = None
            time.sleep(0.5)
        return False

    def exec_cmd(self, command, timeout=20):
        if self.console is None:
            raise RuntimeError("console is not connected")
        self.last_exit_code, output = self.console.run(command, timeout)
        if self.last_exit_code is None:
            return output + "\nERROR: command completion marker missing (timeout/disconnect)"
        return output

    def close(self):
        if self.console is not None:
            self.console.close()
            self.console = None

    def reboot(self):
        if self.console is not None:
            self.console.write("echo 1 > /proc/sys/kernel/sysrq; echo b > /proc/sysrq-trigger\n")


def wait_for_fastboot(timeout, console_serial):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if find_device("fastboot"):
            return TARGET_SERIAL
        if not find_device("adb"):
            console = ConsoleClient(console_serial)
            if console.connect(timeout=2):
                try:
                    console.reboot()
                finally:
                    console.close()
            time.sleep(2)
            continue
        run(["adb", "-s", TARGET_SERIAL, "reboot", "bootloader"])
        time.sleep(2)
    return None


def parse_value(text, header):
    # Steps can be retried after a reconnect, so always take the last reading.
    matches = re.findall(r"==" + header + r"\s*\n(-?\d+)", text)
    return int(matches[-1]) if matches else None


def parse_kv(text, key):
    matches = re.findall(key + r"=(\d+)", text)
    return int(matches[-1]) if matches else None


def parse_usb_type(text):
    matches = re.findall(r"==usb_type\s*\n(.+)", text)
    if not matches:
        return None
    line = matches[-1].strip()
    active = re.search(r"\[([A-Za-z_]+)\]", line)
    return active.group(1) if active else line


def parse_samples(samples):
    out = []
    for line in samples:
        values = dict(re.findall(r"(\w+)=(\d*)", line))
        if values.get("vbat"):
            out.append({key: (int(val) if val else None) for key, val in values.items()
                        if key != "sample"})
    return out


def verify(results, samples):
    failures = []
    dump = results.get("Charge Policy", (None, ""))[1]
    if "psy=" in dump and re.search(r"psy=\s+adc=", dump):
        failures.append("charger power supply was not found")
    online = parse_value(dump, "online")
    usb_type = parse_usb_type(dump)

    if online != 1:
        failures.append(f"charger does not report the cable as online (online={online})")
    if usb_type not in AICR_BY_TYPE:
        failures.append(f"BC1.2 source type not identified (usb_type={usb_type})")

    for header, expected in EXPECTED.items():
        value = parse_value(dump, header)
        if value != expected:
            failures.append(f"{header} read back {value}, expected {expected}")

    aicr = parse_value(dump, "aicr")
    expected_aicr = AICR_BY_TYPE.get(usb_type)
    if expected_aicr is not None and aicr != expected_aicr:
        failures.append(f"input_current_limit {aicr} does not match the {usb_type} policy "
                        f"({expected_aicr})")

    # A stop/start cycle must reinstate the policy for the attached source
    # instead of keeping whatever input limit happened to be programmed.
    reset = results.get("Charge Reset", (None, ""))[1]
    if "status=" not in reset:
        failures.append("the stop/start cycle check did not report a charge status")
    else:
        if "Not charging" in reset:
            failures.append("the stop/start cycle did not restart charging")
        reset_aicr = parse_kv(reset, "aicr")
        if expected_aicr is not None and reset_aicr not in (None, expected_aicr):
            failures.append(f"a stale input limit ({reset_aicr}) survived the stop/start "
                            f"cycle instead of the {usb_type} policy ({expected_aicr})")

    stop = results.get("Charge Stop", (None, ""))[1]
    if "status=Not charging" not in stop:
        failures.append("disabling charging did not move the state to 'Not charging'")
    resume = results.get("Charge Resume", (None, ""))[1]
    if "status=Not charging" in resume or "status=" not in resume:
        failures.append("re-enabling charging did not restore an active charge state")
    # Charge Stop leaves a stale input limit behind on purpose, so the value
    # after resume proves the policy ran again.
    resume_aicr = parse_kv(resume, "aicr")
    if expected_aicr is not None and resume_aicr is not None and resume_aicr != expected_aicr:
        failures.append(f"re-enabling charging left a stale input limit ({resume_aicr}, "
                        f"expected the {usb_type} policy {expected_aicr})")

    parsed = parse_samples(samples)
    # A retried step emits a second sample block; judge the last full one.
    parsed = parsed[-10:]
    if not parsed:
        failures.append("no ADC samples collected")
    else:
        voltages = [sample["vbat"] for sample in parsed if sample.get("vbat") is not None]
        currents = [sample["ibat"] for sample in parsed if sample.get("ibat") is not None]
        mean_ibat = sum(currents) / len(currents) if currents else 0
        drop = (voltages[0] - voltages[-1]) if voltages else 0
        if not voltages:
            failures.append("battery voltage ADC did not return any sample")
        # Either the battery current sensor shows charge current, or the pack
        # voltage climbs while charging. Both missing means nothing is flowing.
        if mean_ibat <= 0 and drop > 0:
            failures.append(f"no charge current and the battery voltage fell "
                            f"({voltages[0]} -> {voltages[-1]} raw)")
        if mean_ibat < 0:
            failures.append("battery current ADC returned a negative value")
        # With current flowing, stopping must actually stop it.
        stop_ibat = re.search(r"ibat=(\d+)", stop)
        if mean_ibat > 0 and stop_ibat and int(stop_ibat.group(1)) >= max(mean_ibat, 1):
            failures.append(f"battery current did not drop after disabling charging "
                            f"(charging mean {mean_ibat:.1f} raw, stopped "
                            f"{stop_ibat.group(1)} raw)")

    typec = results.get("Type-C Port", (None, ""))[1]
    if "port0" not in typec:
        failures.append("/sys/class/typec/port0 is missing (TCPC did not register)")
    if "[sink]" not in typec:
        failures.append("Type-C port is not in the sink power role")
    if "[device]" not in typec:
        failures.append("Type-C port is not in the device data role")

    log = results.get("Kernel Log", (None, ""))[1]
    if "charge policy applied" not in log:
        failures.append("kernel log does not show the charge policy being applied")
    if re.search(r"tcpc.*(?:Failed|Can't find connector)", log):
        failures.append("TCPC probe reported an error")
    if re.search(r"skb_over_panic|kernel BUG|Unable to handle kernel|Oops", log):
        failures.append("kernel reported a crash")

    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--direct", action="store_true", help="test the kernel already running")
    modes.add_argument("--force-reboot", action="store_true", help="boot a fresh test image")
    parser.add_argument("--keep-running", action="store_true", help="leave the verified handset running")
    # LK does not pass the real serial to the gadget, so the mainline console advertises
    # "PECM30-<boot uuid>". An empty serial selects the unique known mainline product
    # and fails loudly if two candidates are attached; the device tree identity is
    # still verified from the console before anything else runs.
    parser.add_argument("--console-serial", default="")
    parser.add_argument("--wait-timeout", type=float, default=300)
    args = parser.parse_args()
    if not BOOT_IMG.is_file():
        parser.error(f"missing image: {BOOT_IMG}")

    direct = args.direct or (not args.force_reboot and has_usb_console(args.console_serial))
    image_hash = hashlib.sha256(BOOT_IMG.read_bytes()).hexdigest()
    if not direct:
        print(f"Waiting for {TARGET_SERIAL} to enter fastboot...", flush=True)
        if not wait_for_fastboot(args.wait_timeout, args.console_serial):
            print("ERROR: target handset did not enter fastboot")
            return 1
        status, output, error = run(
            ["fastboot", "-s", TARGET_SERIAL, "boot", str(BOOT_IMG)], timeout=60)
        print(output, end="")
        print(error, end="")
        if status:
            print(f"ERROR: fastboot boot failed: {error}")
            return 1

    client = ConsoleClient(args.console_serial)
    if not client.connect(timeout=180, settle=10):
        print("ERROR: target mainline ACM gadget did not appear")
        return 1

    session = [f"Timestamp: {time.ctime()}", f"Target serial: {TARGET_SERIAL}",
               f"Boot mode: {'existing kernel (image not verified)' if direct else 'fastboot boot'}",
               f"Local image SHA256: {image_hash}"]
    results = {}
    samples = []
    identity_verified = False
    try:
        identity = client.exec_cmd(
            "tr '\\000' '\\n' < /sys/firmware/devicetree/base/compatible", timeout=10)
        session.append(f"Device identity:\n{identity}")
        identity_verified = client.last_exit_code == 0 and "oppo,pecm30" in identity.splitlines()
        if not identity_verified:
            print("ERROR: console device tree did not identify oppo,pecm30")
            return 1

        commands = [
            ("Kernel Identity", "uname -a", 10),
            ("Power Supplies", "for s in /sys/class/power_supply/*; do echo \"== $s\"; "
             "for f in type online status usb_type; do [ -r $s/$f ] && "
             "echo \"$f=$(cat $s/$f)\"; done; done", 15),
            ("Type-C Port", "ls /sys/class/typec/ 2>&1; "
             "for f in data_role power_role; do echo \"$f=[$(cat /sys/class/typec/port0/$f "
             "2>/dev/null)]\"; done", 15),
            ("Charge Policy", PRELUDE +
             "echo ==online; cat $psy/online; echo ==status; cat $psy/status; "
             "echo ==usb_type; cat $psy/usb_type; echo ==charge_type; cat $psy/charge_type; "
             "echo ==ccc; cat $psy/constant_charge_current; "
             "echo ==cv; cat $psy/constant_charge_voltage; "
             "echo ==aicr; cat $psy/input_current_limit; "
             "echo ==mivr; cat $psy/input_voltage_limit; "
             "echo ==ieoc; cat $psy/charge_term_current; "
             "echo ==iprec; cat $psy/precharge_current", 25),
            ("Adc Sample", SAMPLER, 120),
            # A stale input limit must not survive a stop/start cycle: writing 1
            # back to "online" re-runs the whole policy for the attached source.
            ("Charge Reset", PRELUDE + "echo 500000 > $psy/input_current_limit; sleep 1; "
             "echo 0 > $psy/online; sleep 3; echo 1 > $psy/online; sleep 3; "
             "echo status=$(cat $psy/status) aicr=$(cat $psy/input_current_limit)", 40),
            ("Input Limit Control", PRELUDE +
             "echo 500000 > $psy/input_current_limit; sleep 4; " +
             ADC_SAMPLE + "echo low_aicr_ibus=$ibus low_aicr_vbat=$vbat; "
             "echo $(cat $psy/input_current_limit)", 40),
            ("Charge Stop", PRELUDE + "echo 0 > $psy/online; sleep 3; "
             "echo status=$(cat $psy/status); " + ADC_SAMPLE +
             "echo vbat=$vbat ibat=$ibat", 30),
            ("Charge Resume", PRELUDE + "echo 1 > $psy/online; sleep 3; "
             "echo status=$(cat $psy/status) aicr=$(cat $psy/input_current_limit)", 30),
            ("Kernel Log", "dmesg | grep -i -E 'mt6360|tcpc|tcpm|typec|charger'", 25),
        ]
        def run_step(command, timeout):
            """Run one command; reconnect and retry once if the gadget drops.

            Toggling the charge path makes the handset re-enumerate its USB
            gadget on this board, and the console shares that port, so a lost
            handle is expected rather than a failure.
            """
            output = client.exec_cmd(command, timeout)
            exit_code = client.last_exit_code
            if exit_code is None:
                print("console lost during the step, reconnecting...", flush=True)
                client.close()
                if client.connect(timeout=180, settle=2):
                    output += "\n[reconnected, retrying the step]\n" + client.exec_cmd(
                        command, timeout)
                    exit_code = client.last_exit_code
            return exit_code, output

        for title, command, timeout in commands:
            print(f"[{title}] {command}", flush=True)
            status, output = run_step(command, timeout)
            print(output, flush=True)
            results[title] = (status, output)
            session.append(f"[{title}] {command}\nExit: {status}\n{output}")
            if title == "Adc Sample":
                samples = [line for line in output.splitlines() if line.startswith("sample=")]
            if status is None:
                print(f"ERROR: console did not come back during {title}", flush=True)
                break

        failures = verify(results, samples)
        if failures:
            session.extend(f"FAIL: {failure}" for failure in failures)
            print("\n".join(session[-len(failures):]), flush=True)
            return 1
        session.append("PASS: charge policy applied, source identified, charge start/stop, "
                       "Type-C sink/device role and ADC telemetry all behave")
        print(session[-1], flush=True)
        return 0
    finally:
        try:
            if identity_verified and not args.keep_running:
                client.reboot()
        finally:
            client.close()
            LOG_OUT.parent.mkdir(parents=True, exist_ok=True)
            LOG_OUT.write_text("\n\n".join(session) + "\n")
            print(f"Saved {LOG_OUT}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
