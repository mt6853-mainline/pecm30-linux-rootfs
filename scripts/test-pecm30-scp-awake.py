#!/usr/bin/env python3
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "out/pecm30-scp-ccism-20261209/module/pecm30-scp-probe.c"


def function_text(source, name):
    match = re.search(rf"static (?:int|void) {name}\([^;]*?\)\n\{{", source)
    if match is None:
        raise ValueError(f"missing actual function {name}")
    depth = 1
    position = match.end()
    while depth:
        depth += (source[position] == "{") - (source[position] == "}")
        position += 1
    return source[match.start():position]


class ScpAwakeTests(unittest.TestCase):
    def test_actual_handshake_and_state_sender(self):
        source = SOURCE.read_text()
        functions = "\n\n".join(function_text(source, name) for name in (
            "awake_handshake", "awake_lock", "awake_unlock", "validate_async_shm",
            "shm_receive_result", "shm_receive_finish", "shm_receive_work",
            "shm_receive_cancel", "send_shm_init",
            "send_md_state_msg"))
        with tempfile.TemporaryDirectory(dir=ROOT / "out") as directory:
            directory = Path(directory)
            (directory / "actual-functions.inc").write_text(functions)
            executable = directory / "test"
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=undefined,bounds", "-fno-sanitize-recover=all",
                            "-I", str(directory), str(ROOT / "scripts/tests/pecm30-scp-awake.c"),
                            "-o", str(executable)], check=True)
            subprocess.run([str(executable)], check=True)

    def test_shm_sender_also_uses_real_unlock(self):
        source = SOURCE.read_text()
        sender = function_text(source, "send_shm_init")
        self.assertEqual(sender.count("awake_lock()"), 1)
        self.assertEqual(sender.count("awake_unlock()"), 1)
        self.assertNotIn("send_md_state_msg()", sender)
        sender = function_text(source, "send_md_state_msg")
        self.assertEqual(sender.count("awake_lock()"), 1)
        self.assertEqual(sender.count("awake_unlock()"), 1)
        for forbidden in ("assert_reset", "start_scp_core", "arm_smccc", "clear_ccism", "memset_io"):
            self.assertNotIn(forbidden, sender)

    def test_init_propagates_handshake_errors_and_unmaps(self):
        source = SOURCE.read_text()
        start = source.index("static int __init scp_probe_init(")
        end = source.index("static void scp_probe_unmap(void)\n{", start)
        initializer = source[start:end]
        for name in ("send_shm_init", "send_md_state_msg"):
            self.assertRegex(initializer, rf"ret = {name}\(\);[\s\S]*?if \(ret\)\n\t\t\tgoto failed;")
        self.assertIn("failed:\n\tscp_probe_unmap();\n\treturn ret;", initializer)
        self.assertNotIn("awake_unlock()", initializer)
        for name in ("shm_init_ok", "md_state_ok"):
            self.assertIn(f"module_param({name}, bool, 0444);", source)

    def test_unload_drains_worker_before_unmapping(self):
        source = SOURCE.read_text()
        unmap = function_text(source, "scp_probe_unmap")
        self.assertLess(unmap.index("shm_receive_cancel()"), unmap.index("iounmap("))
        self.assertIn("disable_delayed_work_sync(&shm_work)", function_text(source, "shm_receive_cancel"))
        initializer = source[source.index("static int __init scp_probe_init("):]
        self.assertLess(initializer.index("validate_async_shm()"), initializer.index("ioremap("))


if __name__ == "__main__":
    unittest.main()
