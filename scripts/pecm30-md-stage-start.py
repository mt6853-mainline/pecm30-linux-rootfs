#!/usr/bin/env python3
"""One-shot PECM30 MD startup after verified LK release; default is an offline plan."""

import argparse
import array
from contextlib import ExitStack
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import uuid


def load_tool(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


STAGE = load_tool("stage_evidence", "pecm30-modem-lk-stage-status.py")
BROM = load_tool("brom_evidence", "pecm30-modem-brom-probe.py")
PACK = Path(__file__).resolve().parent
PARAMETERS = Path("/sys/module/pecm30_md_loader/parameters")
OWNERS = ("pecm30_md_loader", "pecm30_dpmaif", "pecm30_scp_probe", "scp_pwr2",
          "pecm30_scp_logger", "pecm30_scp_sensor_event")
PARTITIONS = ("nvdata", "protect1", "protect2", "nvcfg")
NV_PARTITIONS = {"nvram": 64 * 1024 * 1024, "nvdata": 64 * 1024 * 1024,
                 "nvcfg": 32 * 1024 * 1024, "protect1": 8 * 1024 * 1024,
                 "protect2": 8 * 1024 * 1024}
NV_DEVICE_ROOT = Path("/dev/disk/by-partlabel")
NV_SYSFS_ROOT = Path("/sys/dev/block")
NV_MOUNTINFO = Path("/proc/self/mountinfo")
BLKROSET = 0x125D
BLKROGET = 0x125E
BLKGETSIZE64 = 0x80081272
MODULES = ("pecm30-md-loader.ko", "pecm30-scp-probe.ko", "pecm30-modem-brom-live.ko", "scp-pwr2.ko")
OPTIONAL_MODULES = ("pecm30-scp-logger.ko", "pecm30-scp-sensor-event.ko")
FILES = (*MODULES, "scp-tcm-good.bin", "scp-dram-full.bin", "pecm30-md-runtime-test",
         "pecm30-scp-wait.py",
         "pecm30-md-stage-start.py", "pecm30-modem-lk-stage-status.py",
         "pecm30-modem-brom-probe.py", "pecm30-modem-lk-read.py", "pecm30-modem-bootinfo.py")
RUNTIME_PARAMETERS = ("ccism_hs2_seen", "md_exceptions", "fs_requests", "at_rx_pkts", "at_tx_pkts")
RUNTIME_TIMEOUT = 780


def protected(path):
    if not path.is_absolute():
        raise ValueError("protected path must be absolute")
    for component in (path, *path.parents):
        metadata = component.lstat()
        if metadata.st_uid or metadata.st_mode & 0o022 or stat.S_ISLNK(metadata.st_mode):
            raise ValueError("startup pack must be root-owned, protected and non-symlink")


def verify_pack(pack):
    protected(pack / "pins.json")
    pins = json.loads((pack / "pins.json").read_text())
    if set(pins) not in (set(FILES), set(FILES) | {OPTIONAL_MODULES[0]},
                         set(FILES) | set(OPTIONAL_MODULES)):
        raise ValueError("startup pack file inventory mismatch")
    optional = tuple(name for name in OPTIONAL_MODULES if name in pins)
    for name in (*FILES, *optional):
        path = pack / name
        protected(path)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != pins[name]:
            raise ValueError(f"startup pack SHA256 mismatch: {name}")
    for name in (*MODULES, *optional):
        release = subprocess.check_output(["modinfo", "-F", "vermagic", str(pack / name)], text=True)
        if release.split()[0] != os.uname().release:
            raise ValueError(f"startup module kernel release mismatch: {name}")
    return pins


def no_existing_owner():
    if any((Path("/sys/module") / name).exists() for name in OWNERS):
        raise ValueError("MD/SCP owner already exists; refusing a reset or second startup")


def validate_reserved_memory():
    snapshot = STAGE.BOOT.inventory()
    iomem = Path("/proc/iomem").read_text()
    for region in snapshot["reservations"].values():
        if (not region["reg_matches"] or not region["no_map"] or region["reusable"] or
                not region["available"] or (region["expected_compatible"] is not None and
                region["expected_compatible"] not in region["compatible"])):
            raise ValueError("MD memory reservation is incomplete or changed")
        STAGE.BOOT.validate_iomem(iomem, int(region["base"], 16), region["size"])


def preflight(boot_id, pack):
    if os.geteuid() != 0:
        raise ValueError("root required")
    if str(uuid.UUID(boot_id)) != boot_id:
        raise ValueError("expected boot ID must be a canonical UUID")
    STAGE.BOOT.verify_identity(boot_id)
    raw = STAGE.read_status(boot_id)
    STAGE.validate_release(raw)
    validate_reserved_memory()
    no_existing_owner()
    pins = verify_pack(pack)
    BROM.verify_tee()
    return raw, pins


def prepare_mounts():
    for partition in PARTITIONS:
        target = Path("/mnt") / partition
        target.mkdir(parents=True, exist_ok=True)
        mounted = subprocess.run(["mountpoint", "-q", str(target)], check=False).returncode
        if mounted:
            protected(target)
            subprocess.run(["mount", "-o", "ro,noload", f"/dev/disk/by-partlabel/{partition}",
                            str(target)], check=True, timeout=20)
        else:
            protected(target.parent)
            if target.is_symlink():
                raise ValueError(f"mounted partition path must not be a symlink: {partition}")
        info = subprocess.check_output(["findmnt", "-n", "-o", "SOURCE,OPTIONS", "--target",
                                        str(target)], text=True).split()
        if len(info) != 2 or not Path(info[0]).samefile(Path("/dev/disk/by-partlabel") / partition):
            raise ValueError(f"wrong mounted partition: {partition}")
        options = set(info[1].split(","))
        if "ro" not in options or not options.intersection({"noload", "norecovery"}):
            raise ValueError(f"partition must remain ro,noload: {partition}")


def protect_nv_partitions(boot_id):
    if os.geteuid() != 0:
        raise ValueError("root required for original NV block protection")
    STAGE.BOOT.verify_identity(boot_id)
    no_existing_owner()
    with ExitStack() as descriptors:
        partitions = {}
        devices = set()
        mount_rows = [line.split() for line in NV_MOUNTINFO.read_text().splitlines()]
        for name, expected_size in NV_PARTITIONS.items():
            device = (NV_DEVICE_ROOT / name).resolve(strict=True)
            descriptor = os.open(device, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
            descriptors.callback(os.close, descriptor)
            metadata = os.fstat(descriptor)
            if not stat.S_ISBLK(metadata.st_mode) or metadata.st_uid or metadata.st_mode & 0o002:
                raise ValueError(f"original NV device must be a root-owned protected block: {name}")
            major_minor = f"{os.major(metadata.st_rdev)}:{os.minor(metadata.st_rdev)}"
            if major_minor in devices:
                raise ValueError("original NV partition labels alias one block device")
            devices.add(major_minor)
            uevent = (NV_SYSFS_ROOT / major_minor / "uevent").read_text().splitlines()
            if [line for line in uevent if line.startswith("PARTNAME=")] != [f"PARTNAME={name}"]:
                raise ValueError(f"original NV partition label mismatch: {name}")
            size = array.array("Q", [0])
            fcntl.ioctl(descriptor, BLKGETSIZE64, size, True)
            if size[0] != expected_size:
                raise ValueError(f"original NV partition size mismatch: {name}")
            for fields in mount_rows:
                if len(fields) < 10 or "-" not in fields:
                    raise ValueError("invalid mount inventory before original NV protection")
                if fields[2] != major_minor:
                    continue
                separator = fields.index("-")
                if separator + 3 >= len(fields):
                    raise ValueError("incomplete original NV mount inventory")
                options = set(fields[5].split(","))
                super_options = set(fields[separator + 3].split(","))
                if (name == "nvram" or fields[separator + 1] != "ext4" or
                        "ro" not in options or "rw" in options or
                        "ro" not in super_options or "rw" in super_options or
                        not super_options.intersection({"noload", "norecovery"})):
                    raise ValueError(f"original NV filesystem is not isolated ro,noload: {name}")
            partitions[name] = {"device": str(device), "major_minor": major_minor,
                                "size": size[0], "descriptor": descriptor}
        STAGE.BOOT.verify_identity(boot_id)
        no_existing_owner()
        for name, partition in partitions.items():
            readonly = array.array("i", [0])
            fcntl.ioctl(partition["descriptor"], BLKROGET, readonly, True)
            if readonly[0] not in (0, 1):
                raise ValueError(f"invalid original NV block read-only state: {name}")
            if readonly[0] != 1:
                fcntl.ioctl(partition["descriptor"], BLKROSET, array.array("i", [1]), True)
            fcntl.ioctl(partition["descriptor"], BLKROGET, readonly, True)
            if readonly[0] != 1:
                raise ValueError(f"original NV block read-only verification failed: {name}")
            partition["block_readonly"] = True
        STAGE.BOOT.verify_identity(boot_id)
        return {name: {key: value for key, value in partition.items() if key != "descriptor"}
                for name, partition in partitions.items()}


def run_runtime(arguments, output):
    with subprocess.Popen(arguments, stdout=output, stderr=subprocess.STDOUT,
                          start_new_session=True) as process:
        try:
            process.wait(timeout=RUNTIME_TIMEOUT)
        except BaseException:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait(timeout=10)
            raise
        if process.returncode:
            raise subprocess.CalledProcessError(process.returncode, arguments)


def cancel_pending_shm(boot_id, evidence):
    STAGE.BOOT.verify_identity(boot_id)
    parameters = Path("/sys/module/pecm30_scp_probe/parameters")
    if not parameters.exists():
        return
    if ((parameters / "async_shm").read_text().strip() == "Y" and
            (parameters / "shm_init_pending").read_text().strip() == "Y"):
        status = {name: (parameters / name).read_text().strip() for name in (
            "shm_init_pending", "shm_init_ok", "shm_init_error", "shm_tx_consumed", "shm_init_elapsed_ms")}
        (evidence / "parent-cancel-before.json").write_text(json.dumps(status, indent=2) + "\n")
        subprocess.run(["rmmod", "pecm30_scp_probe"], check=True, timeout=10)
        (evidence / "parent-cancelled.txt").write_text("receiver drained and unmapped\n")


def scp_ownership_status():
    parameters = Path("/sys/module/scp_pwr2/parameters")
    status = {name: (parameters / name).read_text().strip()
              for name in ("ap_owns_imu", "sensor_policy_ready")}
    if any(value != "Y" for value in status.values()):
        raise ValueError("AP IMU ownership was not verified")
    return status


def scp_logger_status():
    parameters = Path("/sys/module/pecm30_scp_logger/parameters")
    status = {name: (parameters / name).read_text().strip() for name in
              ("initialized", "init_consumed", "irq_events", "last_error", "unexpected")}
    if (status["initialized"] != "Y" or status["init_consumed"] != "Y" or
            int(status["irq_events"]) < 1 or status["last_error"] != "0" or status["unexpected"] != "0"):
        raise ValueError("SCP logger IRQ/INIT was not verified")
    return status


def scp_sensor_event_status():
    parameters = Path("/sys/module/pecm30_scp_sensor_event/parameters")
    status = {name: (parameters / name).read_text().strip() for name in
              ("received", "irq_events", "last_error", "unexpected", "captured")}
    expected = [3, 48, 0x6ff, *([0] * 11)]
    if (status["received"] != "Y" or int(status["irq_events"]) < 1 or
            status["last_error"] != "0" or status["unexpected"] != "0" or
            [int(value) for value in status["captured"].split(",")] != expected):
        raise ValueError("SCP sensor INIT_DONE receipt was not verified")
    return status


def boot_service_quiescent():
    policies = [token for token in Path('/proc/cmdline').read_text().split()
                if token.startswith('pecm30.radio=')]
    if policies != ['pecm30.radio=1']:
        raise ValueError('automatic startup requires the explicit kernel command-line policy')
    main_pid = subprocess.check_output(['systemctl', 'show', 'pecm30-radio-start.service',
                                        '-p', 'MainPID', '--value'], text=True).strip()
    if main_pid != str(os.getpid()):
        raise ValueError('boot-service mode must run inside its ordered startup unit')
    for service in ('ModemManager', 'pecm30-gsm-mux'):
        main_pid = subprocess.check_output(['systemctl', 'show', service, '-p', 'MainPID', '--value'],
                                           text=True).strip()
        if main_pid != '0':
            raise ValueError(f'boot-service predecessor already running: {service}')


def start(boot_id, pack, ap_owned_imu=False, scp_logger=False, scp_sensor_events=False,
          boot_service=False):
    if scp_logger and not ap_owned_imu:
        raise ValueError("SCP logger candidate requires explicit AP-owned IMU mode")
    if scp_sensor_events and not scp_logger:
        raise ValueError("SCP sensor-event receipt requires explicit logger mode")
    if boot_service:
        if not (ap_owned_imu and scp_logger and scp_sensor_events):
            raise ValueError('automatic startup requires all verified SCP services')
        boot_service_quiescent()
    raw, pins = preflight(boot_id, pack)
    if scp_logger and "pecm30-scp-logger.ko" not in pins:
        raise ValueError("SCP logger module is not in the pinned pack")
    if scp_sensor_events and "pecm30-scp-sensor-event.ko" not in pins:
        raise ValueError("SCP sensor-event module is not in the pinned pack")
    runs = pack / "runs"
    runs.mkdir(mode=0o700, exist_ok=True)
    protected(runs)
    evidence = runs / boot_id
    evidence.mkdir(mode=0o700)
    result = {"boot_id": boot_id, "serial": STAGE.BOOT.SERIAL,
              "stage_status_hex": raw.hex(), "state": "attempted-no-automatic-retry",
              "data_enabled": False, "modem_start_authorized": False,
              "imu_policy_requested": "ap-owned" if ap_owned_imu else "firmware-default",
              "scp_logger_requested": scp_logger,
              "scp_sensor_events_requested": scp_sensor_events,
              "boot_service_requested": boot_service}
    result_path = evidence / "result.json"
    result_path.write_text(json.dumps(result, indent=2) + "\n")
    runtime_started = False
    try:
        result["original_nv_readonly"] = protect_nv_partitions(boot_id)
        brom = BROM.probe(pack / "pecm30-modem-brom-live.ko",
                          pins["pecm30-modem-brom-live.ko"], boot_id)
        (evidence / "brom.json").write_text(json.dumps(brom, indent=2) + "\n")
        if not brom["snapshot_valid"] or not brom["brom_ready"]:
            raise ValueError("BROM not ready; refusing MD/SCP initialization")
        no_existing_owner()
        if boot_service:
            boot_service_quiescent()
        else:
            subprocess.run(["systemctl", "mask", "--runtime", "ModemManager"], check=True, timeout=15)
            subprocess.run(["systemctl", "stop", "ModemManager", "pecm30-gsm-mux"], check=True, timeout=20)
        prepare_mounts()
        STAGE.BOOT.verify_identity(boot_id)
        with (evidence / "runtime.log").open("x") as output:
            runtime_started = True
            arguments = ["sh", str(pack / "pecm30-md-runtime-test"),
                         str(pack / "pecm30-md-loader.ko"), str(evidence / "runtime"),
                         "--cold-scp", str(pack / "pecm30-scp-probe.ko"), str(pack)]
            if ap_owned_imu:
                arguments.append("--ap-owned-imu")
            if scp_logger:
                arguments.append("--scp-logger")
            if scp_sensor_events:
                arguments.append("--scp-sensor-events")
            run_runtime(arguments, output)
        STAGE.BOOT.verify_identity(boot_id)
        if ap_owned_imu:
            result["scp_ownership"] = scp_ownership_status()
        if scp_logger:
            result["scp_logger"] = scp_logger_status()
        if scp_sensor_events:
            result["scp_sensor_event"] = scp_sensor_event_status()
        result["parameters"] = {name: (PARAMETERS / name).read_text().strip()
                                for name in RUNTIME_PARAMETERS}
        if result["parameters"]["ccism_hs2_seen"] != "Y" or result["parameters"]["md_exceptions"] != "0":
            raise ValueError("MD readiness changed after runtime validation")
        result["state"] = "HS2-and-AT-verified-not-registered"
        return result
    except BaseException as error:
        result["state"] = "failed-no-automatic-retry"
        result["error"] = str(error)
        if runtime_started:
            try:
                cancel_pending_shm(boot_id, evidence)
            except Exception as cancel_error:
                result["cancel_error"] = str(cancel_error)
        raise
    finally:
        result_path.write_text(json.dumps(result, indent=2) + "\n")
        with (evidence / "dmesg.log").open("w") as output:
            subprocess.run(["dmesg"], stdout=output, stderr=subprocess.STDOUT, check=False, timeout=10)


def main():
    def interrupted(signum, frame):
        raise InterruptedError(f"startup interrupted by signal {signum}")

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true")
    mode.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--expect-boot-id")
    parser.add_argument("--ap-owned-imu", action="store_true")
    parser.add_argument("--scp-logger", action="store_true")
    parser.add_argument("--scp-sensor-events", action="store_true")
    parser.add_argument("--boot-service", action="store_true")
    arguments = parser.parse_args()
    if not arguments.execute and not arguments.preflight_only:
        print(json.dumps({"mode": "offline-plan", "serial": STAGE.BOOT.SERIAL,
                          "stages": ["identity", "LK release", "pinned pack", "original NV block read-only", "once-only BROM",
                                     "readonly NV mounts", "once-only SCP/MD init", "HS2", "AT"],
                          "reboot": False, "data_enabled": False, "sms_sent": False,
                          "ap_owned_imu": arguments.ap_owned_imu,
                          "scp_logger": arguments.scp_logger,
                          "scp_sensor_events": arguments.scp_sensor_events,
                          "boot_service": arguments.boot_service}, indent=2))
        return
    if not arguments.expect_boot_id:
        parser.error("--expect-boot-id is required for device access")
    try:
        if arguments.preflight_only:
            if arguments.boot_service:
                boot_service_quiescent()
            preflight(arguments.expect_boot_id, PACK)
            print(json.dumps({"preflight": "passed", "modem_start_authorized": False}))
        else:
            print(json.dumps(start(arguments.expect_boot_id, PACK,
                                   ap_owned_imu=arguments.ap_owned_imu,
                                   scp_logger=arguments.scp_logger,
                                   scp_sensor_events=arguments.scp_sensor_events,
                                   boot_service=arguments.boot_service), indent=2))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"MD staged startup stopped; do not automatically repeat: {error}\n")


if __name__ == "__main__":
    main()
