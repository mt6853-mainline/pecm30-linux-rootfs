#!/usr/bin/env python3
"""One-shot no-IP preparation with explicitly authorized, idle-only cold recovery."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time


SPECIFICATION = importlib.util.spec_from_file_location(
    "pecm30_session_device", Path(__file__).with_name("pecm30-cellular-device-test.py"))
DEVICE = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(DEVICE)
PLAN = DEVICE.PLAN
LOADER_SHA256 = "054149a8fe2112137644f8bd63ab3b045ee8a157597faaa185637a36b7184da7"
DPMAIF_SHA256 = "c0ce9ca140b2f1ce4500924473b16496938c9ab34b6aca830746a95a6f1f0e43"


def require_idle():
    state = DEVICE.status_fields(DEVICE.read_parameter("status"))
    if (any(state.get(key) != "0" for key in ("run", "touched", "pinned")) or
            DEVICE.read_parameter("run") != "N" or DEVICE.read_parameter("probe") != "N"):
        raise PLAN.PreparationError("DMA ownership/gate not idle; do not unload or reset")
    for key in ("at_char_active", "at_tty_active"):
        if DEVICE.read_parameter(key, DEVICE.MODEM) != "N":
            raise PLAN.PreparationError("AT transport has another owner; do not reset")
    return state


def modem_state():
    data = json.loads(DEVICE.command(["mmcli", "-m", "any", "-J"]))["modem"]
    return {"state": data["generic"]["state"],
            "registration": data["3gpp"]["registration-state"],
            "packet_service": data["3gpp"]["packet-service-state"],
            "bearers": data["generic"]["bearers"]}


def registered(snapshot):
    return (snapshot.get("state") == "registered" and snapshot.get("registration") == "home" and
            snapshot.get("packet_service") == "attached" and snapshot.get("bearers") == [])


def helper_hashes():
    names = ("pecm30-cellular-prepare-session.py", "pecm30-cellular-mux-prepare.py",
             "pecm30-cellular-device-test.py", "pecm30-cellular-plan.py", "pecm30-modem-mux.py",
             "pecm30-modem-at.py", "pecm30-netagent-codec.py")
    return {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in names}


def preparation_verified(result, snapshot):
    if (result.get("preprobe_ready") is not True or result.get("replay_passed") is not True or
            result.get("real_ip_tested") is not False or result.get("cleanup_errors") != [] or
            result.get("pending_aids") != [] or result.get("retain_dma_owner") is not False or
            result.get("retain_isolation") is not False or snapshot.get("gate_closed") is not True or
            snapshot.get("tx_bytes") != 0 or not result.get("actions")):
        return False
    if any(action["operation"] in ("arm_probe", "probe") for action in result["actions"]):
        return False
    try:
        return PLAN.validate_mtu_policy(snapshot["mtu_policy"]) == result["mtu_policy"]
    except (ValueError, KeyError, TypeError):
        return False


def final_snapshot():
    state = {key: DEVICE.read_parameter(key) for key in
             ("run", "probe", "probe_source", "probe_target", "faulted", "tx_bytes", "rx_bytes", "status")}
    state["modem"] = modem_state()
    state["md_exceptions"] = DEVICE.read_parameter("md_exceptions", DEVICE.MODEM)
    state["hs2"] = DEVICE.read_parameter("ccism_hs2_seen", DEVICE.MODEM)
    state["namespaces"] = DEVICE.command(["ip", "netns", "list"]).strip()
    state["interface"] = json.loads(DEVICE.command(["ip", "-j", "address", "show", "dev", "ccmni0"]))
    state["default_routes"] = json.loads(DEVICE.command(["ip", "-j", "route", "show", "default"]))
    idle = DEVICE.status_fields(state["status"])
    if (any(idle.get(key) != "0" for key in ("run", "touched", "pinned", "budget_tx", "budget_rx")) or
            any(state[key] != "N" for key in ("run", "probe", "faulted")) or
            state["probe_source"] != "0.0.0.0" or state["hs2"] != "Y" or
            state["probe_target"] != "1.1.1.1" or not int(idle.get("md_pit_init", "0"), 16) & 0x80 or
            any(state[key] != "0" for key in ("tx_bytes", "rx_bytes", "md_exceptions")) or
            state["namespaces"] or not registered(state["modem"]) or
            len(state["interface"]) != 1 or "UP" in state["interface"][0].get("flags", []) or
            state["interface"][0].get("addr_info") != [] or not state["default_routes"] or
            any(route.get("dev") != "wlan0" for route in state["default_routes"])):
        raise PLAN.PreparationError("recovered MM/DMA/network baseline not verified")
    return state


def run_session(evidence, loader, dpmaif):
    DEVICE.AT.verify_identity(Path("/proc/cmdline").read_text())
    if os.geteuid() != 0:
        raise PLAN.PreparationError("run on target as root")
    for path, expected, name in ((loader, LOADER_SHA256, "pecm30_md_loader"),
                                 (dpmaif, DPMAIF_SHA256, "pecm30_dpmaif")):
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise PLAN.PreparationError("unverified module binary")
        if DEVICE.command(["modinfo", "-F", "name", str(path)]).strip().replace("-", "_") != name:
            raise PLAN.PreparationError("module name mismatch")
        vermagic = DEVICE.command(["modinfo", "-F", "vermagic", str(path)]).split()
        if not vermagic or vermagic[0] != os.uname().release:
            raise PLAN.PreparationError("module kernel mismatch")
    if (DEVICE.command(["ip", "netns", "list"]).strip() or
            DEVICE.read_parameter("md_exceptions", DEVICE.MODEM) != "0" or
            DEVICE.read_parameter("ccism_hs2_seen", DEVICE.MODEM) != "Y" or
            any(DEVICE.read_parameter(key) != "0" for key in ("tx_bytes", "rx_bytes")) or
            DEVICE.read_parameter("probe_source") != "0.0.0.0" or
            DEVICE.read_parameter("faulted") != "N" or not registered(modem_state())):
        raise PLAN.PreparationError("start from the verified registered, unbound baseline")
    dma = DEVICE.status_fields(DEVICE.read_parameter("status"))
    if (any(dma.get(key) != "0" for key in ("run", "touched", "pinned", "budget_tx", "budget_rx")) or
            DEVICE.read_parameter("probe") != "N" or
            DEVICE.read_parameter("at_char_active", DEVICE.MODEM) != "N"):
        raise PLAN.PreparationError("preparation conflicts with an active owner/gate")
    evidence.mkdir(mode=0o700, parents=True, exist_ok=False)
    os.chmod(evidence, 0o700)
    sources = helper_hashes()
    (evidence / "sources.json").write_text(json.dumps({
        "serial": PLAN.SERIAL, "kernel": os.uname().release, "helpers": sources,
        "loader_sha256": LOADER_SHA256, "dpmaif_sha256": DPMAIF_SHA256}, indent=2))
    report = {"mode": "no-ip-prepare-session", "preparation_verified": False,
              "real_ip_tested": False, "cold_recovery_performed": False,
              "cold_recovery_attempted": False,
              "transport_recovery_verified": False, "passed": False}
    try:
        DEVICE.command(["systemctl", "stop", "ModemManager"])
        with (evidence / "prepare.log").open("x") as log:
            completed = subprocess.run([
                sys.executable, str(Path(__file__).with_name("pecm30-cellular-mux-prepare.py")),
                "--execute", "--evidence", str(evidence / "prepare")],
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, check=False)
        report["helper_exit"] = completed.returncode
        result = json.loads((evidence / "prepare/result.json").read_text())
        snapshot_path = evidence / "prepare/preprobe.json"
        if snapshot_path.exists():
            report["preparation_verified"] = preparation_verified(result, json.loads(snapshot_path.read_text()))
        report["native_raw_restored"] = result.get("raw_restored") is True
        idle_state = require_idle()
        report["md_receive_initialized_after_stop"] = bool(int(idle_state.get("md_pit_init", "0"), 16) & 0x80)
        if DEVICE.command(["systemctl", "is-active", "ModemManager"], allowed=(0, 3, 4)).strip() != "inactive":
            raise PLAN.PreparationError("ModemManager restarted; do not reset")
        namespace_present = any(line.split()[0] == PLAN.NAMESPACE for line in DEVICE.command(["ip", "netns", "list"]).splitlines())
        if namespace_present:
            if (result.get("retain_isolation") is not True or
                    DEVICE.command(["ip", "netns", "pids", PLAN.NAMESPACE]).strip()):
                raise PLAN.PreparationError("namespace ownership/empty state not verified; do not reset")
        DEVICE.command(["rmmod", "pecm30_dpmaif"])
        if DEVICE.PARAMETERS.exists():
            raise PLAN.PreparationError("DPMAIF unload not confirmed; do not reset")
        if not report["native_raw_restored"] or not report["md_receive_initialized_after_stop"]:
            if not report["native_raw_restored"] and result.get("cold_recovery_required") is not True:
                raise PLAN.PreparationError("transport recovery request missing")
            report["cold_recovery_attempted"] = True
            with (evidence / "recovery.log").open("x") as log:
                subprocess.run(["/usr/local/sbin/pecm30-md-runtime-test", str(loader),
                                str(evidence / "recovery"), "--cold-scp"],
                               stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, check=True)
            if (DEVICE.read_parameter("md_exceptions", DEVICE.MODEM) != "0" or
                    DEVICE.read_parameter("ccism_hs2_seen", DEVICE.MODEM) != "Y"):
                raise PLAN.PreparationError("cold recovery did not restore healthy HS2")
            report["cold_recovery_performed"] = True
        if namespace_present:
            if report["cold_recovery_performed"] is not True:
                raise PLAN.PreparationError("retained PDP namespace needs proven cold recovery")
            if DEVICE.command(["ip", "netns", "pids", PLAN.NAMESPACE]).strip():
                raise PLAN.PreparationError("namespace gained an owner; leave it intact")
            DEVICE.command(["ip", "netns", "delete", PLAN.NAMESPACE])
        DEVICE.command(["insmod", str(dpmaif), "probe_target=1.1.1.1"])
        DEVICE.command(["systemctl", "start", "ModemManager"])
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            try:
                if registered(modem_state()):
                    break
            except (ValueError, OSError, TimeoutError, KeyError):
                pass
            time.sleep(2)
        state = final_snapshot()
        (evidence / "final-state.json").write_text(json.dumps(state, indent=2))
        if helper_hashes() != sources:
            raise PLAN.PreparationError("helper sources changed during the session")
        report["transport_recovery_verified"] = True
        report["passed"] = report["preparation_verified"]
    except (ValueError, OSError, TimeoutError, KeyError, subprocess.CalledProcessError) as error:
        report["error"] = str(error) if isinstance(error, PLAN.PreparationError) else type(error).__name__
    finally:
        (evidence / "result.json").write_text(json.dumps(report, indent=2))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--recover-cold", action="store_true")
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--loader", type=Path)
    parser.add_argument("--dpmaif", type=Path)
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({"hardware_access": False, "ip_probe": False, "cold_reset": False}))
        return 0
    if not arguments.recover_cold or any(value is None or not value.is_absolute() for value in
                                       (arguments.evidence, arguments.loader, arguments.dpmaif)):
        parser.error("--execute requires --recover-cold and absolute evidence/module paths")
    try:
        report = run_session(arguments.evidence, arguments.loader, arguments.dpmaif)
    except (ValueError, OSError, TimeoutError, KeyError) as error:
        parser.exit(1, f"Preparation refused: {type(error).__name__}\n")
    print(json.dumps(report, indent=2))
    return int(not report["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
