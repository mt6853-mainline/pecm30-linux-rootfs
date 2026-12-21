#!/usr/bin/env python3
"""Validate bounded radio snapshots without issuing commands or opening devices."""

import argparse
import csv
import json
from pathlib import Path
import re


OPERATORS = {"46000", "China Mobile", "中国移动"}


def records(path):
    content = Path(path).read_text()
    if len(content) > 1024 * 1024:
        raise ValueError("oversized radio snapshot")
    result = {}
    for line in content.splitlines():
        row = json.loads(line)
        if "command" not in row:
            if set(row) == {"unsolicited"}:
                continue
            raise ValueError("unknown snapshot record")
        command = row["command"]
        if command in result or row.get("terminal") != "OK" or not isinstance(row.get("response"), str):
            raise ValueError("duplicate, failed or incomplete AT response")
        result[command] = row
    return result


def fields(rows, command, prefix):
    response = rows[command]["response"]
    matches = [line.strip()[len(prefix):].strip() for line in response.splitlines()
               if line.strip().startswith(prefix)]
    if len(matches) != 1:
        raise ValueError(f"ambiguous or missing {command} result")
    return [field.strip() for field in next(csv.reader(matches, skipinitialspace=True, strict=True))]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def radio_configuration(rows, expected_mode):
    require(fields(rows, "AT+EFUN?", "+EFUN:") == ["1"], "RF power changed")
    rat = fields(rows, "AT+ERAT?", "+ERAT:")
    require(len(rat) >= 4 and rat[2:4] == [str(expected_mode), "0"], "RAT configuration mismatch")


def network_configuration(rows):
    require(fields(rows, "AT+E5GOPT?", "+E5GOPT:") == ["7"], "NR option differs from Android")
    report = fields(rows, "AT+EREG?", "+EREG:")
    require(len(report) >= 2 and report[0] == "0", "reporting mode changed")


def registration(rows, technology):
    operator = fields(rows, "AT+COPS?", "+COPS:")
    require(len(operator) == 4 and operator[0] in {"0", "1"} and operator[1] in {"0", "2"},
            "unsupported operator mode or format")
    require(operator[2] in OPERATORS and operator[3] == str(technology), "operator or actual RAT mismatch")
    packet = fields(rows, "AT+CEREG?", "+CEREG:")
    require(len(packet) >= 5 and packet[1] == "1" and packet[4] == str(technology),
            "actual home packet registration absent")
    require(all(re.fullmatch(r"[0-9A-Fa-f]+", value) for value in packet[2:4]),
            "packet registration lacks a cell identity")
    require(fields(rows, "AT+CGATT?", "+CGATT:") == ["1"], "packet attachment absent")
    return operator


def baseline(radio, network):
    radio_configuration(radio, 22)
    network_configuration(network)
    operator = registration(network, 11)
    return {"operator_mode": int(operator[0]), "operator_format": int(operator[1]),
            "operator_numeric": "46000", "rat_mode": 22, "rat_preference": 0,
            "nr_option": 7, "reporting_mode": 0}


def selected(radio, network):
    radio_configuration(radio, 3)
    network_configuration(network)
    return {"lte_preference_selected": True, "actual_lte_confirmed": False}


def lte(network):
    network_configuration(network)
    operator = registration(network, 7)
    require(operator[0] == "0", "reference comparison requires automatic selection")
    return {"actual_lte_confirmed": True, "operator_numeric": "46000", "sms_verified": False}


def restored(radio, network, original):
    current = baseline(radio, network)
    require(current == original, "original radio configuration was not restored")
    return {"original_mode_restored": True, "actual_registration": "NR/home"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("baseline", "selected", "lte", "restored"))
    parser.add_argument("snapshots", nargs="+", type=Path)
    arguments = parser.parse_args()
    count = {"baseline": 2, "selected": 2, "lte": 1, "restored": 3}[arguments.mode]
    if len(arguments.snapshots) != count:
        parser.error(f"{arguments.mode} requires {count} snapshots")
    try:
        if arguments.mode == "lte":
            result = lte(records(arguments.snapshots[0]))
        elif arguments.mode == "restored":
            result = restored(records(arguments.snapshots[0]), records(arguments.snapshots[1]),
                              json.loads(arguments.snapshots[2].read_text()))
        else:
            operation = baseline if arguments.mode == "baseline" else selected
            result = operation(records(arguments.snapshots[0]), records(arguments.snapshots[1]))
    except (OSError, ValueError, KeyError, IndexError, TypeError, csv.Error) as error:
        parser.exit(1, f"Radio snapshot rejected: {error}\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
