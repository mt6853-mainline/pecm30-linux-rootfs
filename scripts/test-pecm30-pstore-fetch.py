#!/usr/bin/env python3
"""Check PSTORE recovery with a fake SSH endpoint and local archives."""

import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "out/pecm30-pstore-local-validation"
WORK.mkdir(parents=True, exist_ok=True)


class PstoreFetchTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(self.directory.cleanup)
        self.work = Path(self.directory.name)
        self.live = self.work / "live"
        self.archived = self.work / "archived"
        self.live.mkdir()
        self.archived.mkdir()
        bindir = self.work / "bin"
        bindir.mkdir()
        ssh = bindir / "ssh"
        ssh.write_text(r'''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import shlex
import sys
import tarfile

root = Path(os.environ["FIXTURE_ROOT"])
command = sys.argv[-1]
with (root / "commands.jsonl").open("a") as stream:
    stream.write(json.dumps(command) + "\n")
if "find /sys/fs/pstore" in command:
    if os.environ.get("FAIL_LIVE") == "1":
        sys.exit(8)
    for path in sorted((root / "live").iterdir()):
        if path.is_file():
            print(path.name if '%f\\n' in command else f"{path.name} {path.stat().st_size} bytes")
elif "cat '/sys/fs/pstore/" in command:
    if os.environ.get("FAIL_LIVE_CAT") == "1":
        sys.stdout.buffer.write(b"partial")
        sys.exit(9)
    sys.stdout.buffer.write((root / "live" / Path(shlex.split(command)[-1]).name).read_bytes())
elif "find /var/lib/systemd/pstore" in command:
    if os.environ.get("FAIL_ARCHIVE_INDEX") == "1":
        sys.exit(10)
    for path in sorted((root / "archived").rglob("*")):
        if path.is_file():
            print(f"{path.relative_to(root / 'archived')} {path.stat().st_size} bytes")
elif "tar -C /var/lib/systemd/pstore" in command:
    if os.environ.get("FAIL_ARCHIVE_TRANSFER") == "1":
        sys.stdout.buffer.write(b"incomplete archive")
        sys.exit(11)
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as archive:
        archive.add(root / "archived", arcname=".")
else:
    print(f"unexpected SSH command: {command}", file=sys.stderr)
    sys.exit(12)
''')
        ssh.chmod(0o755)
        self.environment = os.environ | {
            "PATH": f"{bindir}:{os.environ['PATH']}",
            "PROJECT_ROOT": str(self.work), "FIXTURE_ROOT": str(self.work),
            "DEVICE_IP": "192.0.2.1",
        }

    def archive_record(self):
        record = self.archived / "20261202/console-ramoops-0"
        record.parent.mkdir()
        record.write_bytes(b"archived kernel evidence\x00\xff\n")
        return record.read_bytes()

    def run_fetch(self, **overrides):
        result = subprocess.run(["bash", str(ROOT / "scripts/pecm30-pstore-fetch.sh")],
                                env=self.environment | overrides,
                                capture_output=True, text=True, timeout=10)
        outputs = list((self.work / "artifacts").glob("pecm30-pstore-*"))
        self.assertEqual(len(outputs), 1, result.stderr)
        commands = [json.loads(line) for line in (self.work / "commands.jsonl").read_text().splitlines()]
        for command in commands:
            self.assertNotIn("rm ", command)
            self.assertNotIn("usb_role", command)
        return result, outputs[0], commands

    def test_archived_records_are_collected_when_live_directory_is_empty(self):
        expected = self.archive_record()
        result, output, commands = self.run_fetch()
        self.assertEqual(result.returncode, 0, result.stderr)
        with tarfile.open(output / "systemd-pstore.tar") as archive:
            self.assertEqual(archive.extractfile("./20261202/console-ramoops-0").read(), expected)
        self.assertIn("No live PSTORE records", result.stdout)
        self.assertNotIn("may not have reached pstore init", result.stdout)

    def test_live_and_archived_evidence_are_both_preserved(self):
        (self.live / "console-ramoops-0").write_bytes(b"live evidence\x00\xff")
        self.archive_record()
        result, output, commands = self.run_fetch()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((output / "console-ramoops-0").read_bytes(), b"live evidence\x00\xff")
        self.assertTrue((output / "systemd-pstore.tar").is_file())

    def test_empty_sources_do_not_claim_the_kernel_never_reached_pstore(self):
        result, output, commands = self.run_fetch()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("does not establish boot progress", (output / "index.txt").read_text())
        self.assertFalse((output / "systemd-pstore.tar").exists())

    def test_live_listing_failure_still_recovers_archive_but_returns_failure(self):
        self.archive_record()
        result, output, commands = self.run_fetch(FAIL_LIVE="1")
        self.assertEqual(result.returncode, 1)
        self.assertTrue((output / "systemd-pstore.tar").is_file())
        self.assertIn("collection incomplete", result.stderr)

    def test_failed_archive_transfer_keeps_only_a_partial_file(self):
        self.archive_record()
        result, output, commands = self.run_fetch(FAIL_ARCHIVE_TRANSFER="1")
        self.assertEqual(result.returncode, 1)
        self.assertFalse((output / "systemd-pstore.tar").exists())
        self.assertEqual((output / "systemd-pstore.tar.partial").read_bytes(), b"incomplete archive")

    def test_failed_live_transfer_does_not_publish_a_complete_record(self):
        (self.live / "console-ramoops-0").write_bytes(b"complete")
        result, output, commands = self.run_fetch(FAIL_LIVE_CAT="1")
        self.assertEqual(result.returncode, 1)
        self.assertFalse((output / "console-ramoops-0").exists())
        self.assertEqual((output / "console-ramoops-0.partial").read_bytes(), b"partial")

    def test_archive_index_failure_is_not_reported_as_no_records(self):
        result, output, commands = self.run_fetch(FAIL_ARCHIVE_INDEX="1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("archive index failed", result.stderr)
        self.assertNotIn("No archived PSTORE records", result.stdout)


if __name__ == "__main__":
    unittest.main()
