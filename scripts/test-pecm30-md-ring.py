#!/usr/bin/env python3
"""Exercise the bring-up module's actual encoders against CCIF wire fixtures."""

from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "out/pecm30-md-loader/module/pecm30-md-loader.c"
OUTPUT = ROOT / "out/pecm30-md-ring-tests"


def function_source(source, name):
    match = re.search(rf"^static [^;{{}}]*\b{re.escape(name)}\([^;{{}}]*\)\n\{{", source, re.M)
    if not match:
        raise ValueError(f"Function missing: {name}")
    end = source.index("\n}", match.end()) + 2
    return source[match.start():end]


class RingTests(unittest.TestCase):
    def test_actual_encoders(self):
        OUTPUT.mkdir(parents=True, exist_ok=True)
        source = MODULE.read_text()
        names = ("rpc_param_buf", "rpc_lhif_remap", "queue_tx_fragment", "queue_reply_params", "rpc_reply",
                 "fs_reply", "q_send_raw",
                 "at_send_packet", "at_send", "at_dev_open", "at_dev_release",
                 "at_tty_activate", "at_tty_shutdown", "enable_md_boot_rails")
        with tempfile.TemporaryDirectory(prefix="native-", dir=OUTPUT) as directory:
            directory = Path(directory)
            (directory / "encoders.inc").write_text(
                "\n\n".join(function_source(source, name) for name in names)
            )
            binary = directory / "test-ring"
            subprocess.run([
                "cc", "-std=gnu11", "-O2", "-Wall", "-Werror",
                "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                "-I", str(directory), str(ROOT / "scripts/tests/pecm30-md-ring.c"),
                "-o", str(binary),
            ], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
