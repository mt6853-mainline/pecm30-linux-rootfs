#!/usr/bin/env python3
"""Explicit future bounded IPv4 test over MUX; default never accesses hardware."""

import argparse
import importlib.util
import json
from pathlib import Path
import sys


SPECIFICATION = importlib.util.spec_from_file_location(
    "pecm30_probe_mux_prepare", Path(__file__).with_name("pecm30-cellular-mux-prepare.py"))
PREPARE = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(PREPARE)
DEVICE = PREPARE.DEVICE
PLAN = PREPARE.PLAN


class MuxProbeBackend(PREPARE.MuxDeviceBackend):
    def __init__(self, target, evidence):
        super().__init__(target, evidence)
        self.preprobe_verified = False
        self.arm_attempted = False

    def health(self):
        gate = DEVICE.read_parameter("probe")
        if gate not in ("N", "Y") or gate == "Y" and (not self.arm_attempted or self.tearing_down):
            raise PLAN.PreparationError("IP gate has no explicitly authorized live test window")
        self.transport_health()

    def perform(self, operation, timeout, **arguments):
        if operation == "arm_probe":
            if (not self.preprobe_verified or self.arm_attempted or self.tearing_down or
                    arguments != {"seconds": 10, "byte_budget": PLAN.BYTE_BUDGET}):
                raise PLAN.PreparationError("probe requires a verified, single-use bounded window")
            self.arm_attempted = True
            return DEVICE.DeviceBackend.perform(self, operation, timeout, **arguments)
        if operation == "probe":
            if (not self.arm_attempted or self.probe_attempted or self.tearing_down or
                    DEVICE.read_parameter("probe") != "Y" or timeout != 6 or
                    arguments != {"command": PLAN.probe_command("ccmni0", self.target)}):
                raise PLAN.PreparationError("only the fixed three-packet IPv4 diagnostic is permitted")
            return DEVICE.DeviceBackend.perform(self, operation, timeout, **arguments)
        result = super().perform(operation, timeout, **arguments)
        if operation == "verify_preprobe":
            self.preprobe_verified = True
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--probe-ip", action="store_true")
    parser.add_argument("--accept-byte-budget", type=int)
    parser.add_argument("--evidence", type=Path)
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({"hardware_access": False, "ip_probe": False,
                          "future_probe": {"packets": 3, "payload": 16, "identifier": 6853,
                                           "seconds": 10, "combined_byte_budget": PLAN.BYTE_BUDGET}}))
        return 0
    if (not arguments.probe_ip or arguments.accept_byte_budget != PLAN.BYTE_BUDGET or
            arguments.evidence is None or not arguments.evidence.is_absolute()):
        parser.error("--execute requires --probe-ip, --accept-byte-budget 65536 and new absolute --evidence")
    backend = MuxProbeBackend("1.1.1.1", arguments.evidence)
    result = None
    try:
        result = PLAN.Session(backend, "1.1.1.1").run(probe=True)
    finally:
        backend.close()
        if result is not None:
            result.update({"mode": "mux-bounded-ip-test", "real_ip_tested": backend.probe_attempted,
                           "raw_restored": backend.transport_restored,
                           "cold_recovery_required": bool(backend.mux and backend.mux.needs_reset),
                           "netagent_down_acknowledged": backend.down_acknowledged,
                           "down_ack_terminal": backend.down_ack_terminal,
                           "down_completed_by_deactivation": backend.down_completed_by_deactivation,
                           "actions": backend.calls})
            if "simulated_probe" in result:
                result["probe_summary"] = result.pop("simulated_probe")
            result["passed"] = bool(result.get("replay_passed") and result["raw_restored"])
            (arguments.evidence / "result.json").write_text(json.dumps(result, indent=2))
    print(json.dumps({key: value for key, value in result.items() if key != "actions"}, indent=2))
    return int(not result["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
