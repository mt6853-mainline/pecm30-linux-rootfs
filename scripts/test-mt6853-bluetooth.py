#!/usr/bin/env python3
"""Compile the production STP and calibration helpers against wire fixtures."""

from pathlib import Path
import re
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def extract_function(source, name):
    match = re.search(r"^static [^;{]*\b" + name + r"\([^;{]*\)\n\{", source, re.M)
    if match is None:
        raise ValueError(f"Cannot find driver function {name}")
    depth = 1
    end = match.end()
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[match.start():end]


def main():
    source = (ROOT / "linux/drivers/bluetooth/btmtkuart.c").read_text()
    helpers = ["btmtkuart_stp_crc", "btmtkuart_stp_wrap",
               "btmtkuart_calibration_result", "btmtkuart_recv_wmt", "mtk_stp_split",
               "btmtkuart_stp_send_ack", "btmtkuart_send_frame", "btmtkuart_recv"]
    sync_source = (ROOT / "linux/net/bluetooth/hci_sync.c").read_text()
    with tempfile.TemporaryDirectory(prefix="mt6853-bt-test-") as directory:
        directory = Path(directory)
        (directory / "btmtkuart-helpers.inc").write_text(
            "\n\n".join(extract_function(source, name) for name in helpers)
            + "\n\n" + extract_function(sync_source, "hci_read_sync_train_params_sync"))
        binary = directory / "test"
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=address,undefined", "-g", "-I", str(directory),
                        str(ROOT / "scripts/tests/mt6853-bluetooth.c"),
                        "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    main()
