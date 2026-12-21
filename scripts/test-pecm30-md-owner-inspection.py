#!/usr/bin/env python3
"""Check the actual one-shot provider inspector before the read-only live-module validation."""

import hashlib
import json
from pathlib import Path
import re
import subprocess
import tarfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'artifacts/pecm30-md-resource-owner-20261210/inspect-providers-once.sh'


class InspectionTests(unittest.TestCase):
    def test_real_default_and_wrong_identity_do_not_reach_privileged_module_loading(self):
        result = subprocess.check_output(['bash', str(SCRIPT)], text=True)
        self.assertEqual(json.loads(result), {'hardware_access': False, 'module_loaded': False})
        result = subprocess.run(['bash', str(SCRIPT), '--execute', 'wrong-boot'], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(result.stdout)

    def test_actual_binary_and_predecessor_hashes_match_the_reviewed_assets(self):
        source = SCRIPT.read_text()
        with tarfile.open(ROOT / 'artifacts/pecm30-radio-long-sleep-20261210/device-completed.tar.gz') as archive:
            previous = archive.extractfile('0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f/02-300s/after.json').read()
        self.assertIn(hashlib.sha256(previous).hexdigest(), source)
        binary = ROOT / 'out/pecm30-md-resource-owner-20261210/module/pecm30-md-resource-owner.ko'
        self.assertIn(hashlib.sha256(binary.read_bytes()).hexdigest(), source)
        for value in re.findall(r"'([0-9a-f]{60,})'", source):
            self.assertEqual(len(value), 64)

    def test_cleanup_never_forces_an_active_or_pinned_resource_owner_to_unload(self):
        source = SCRIPT.read_text()
        guard = source[source.index('idle_owner()'):source.index('\nfinish()')]
        self.assertIn('/refcnt)" = 0 || return 1', guard)
        self.assertIn('$PARAMETERS/pinned', guard)
        self.assertIn('$PARAMETERS/release_attempted', guard)
        self.assertIn('clock_enables rail_enables source_touched', guard)
        cleanup = source[source.index('finish()'):source.index('\ntrap finish EXIT')]
        self.assertIn('if idle_owner; then', cleanup)
        self.assertIn('rmmod pecm30_md_resource_owner || result=1', cleanup)
        self.assertNotIn('rmmod -f', source)

    def test_real_controller_is_once_only_locked_and_never_requests_a_resource_lease(self):
        source = SCRIPT.read_text()
        self.assertIn('flock -n 9', source)
        self.assertIn('mkdir -m 700 "$EVIDENCE"', source)
        self.assertIn('test ! -e /sys/module/pecm30_md_resource_owner', source)
        self.assertIn('timeout 20s insmod "$MODULE" inspect=1', source)
        self.assertIn('snapshot > "$EVIDENCE/before.json"', source)
        self.assertIn('snapshot > "$EVIDENCE/after.json"', source)
        self.assertNotIn('release_generation', source)
        self.assertNotIn('pecm30-md-loader.ko', source)

    def test_actual_live_archive_preserves_native_owners_and_zero_resource_enables(self):
        path = ROOT / 'artifacts/pecm30-md-resource-owner-20261210/device-providers-inspection.tar.gz'
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),
                         '516ee0b063b404f73345bb3cebf6da1bfa91781424597784d204eedd64fd6739')
        proof_path = path.parent / 'provider-inspection-proof.json'
        proof = json.loads(proof_path.read_text())
        with tarfile.open(path) as archive:
            raw = {member.name: archive.extractfile(member).read() for member in archive.getmembers()
                   if member.isfile()}
        for name, expected in proof['input_sha256'].items():
            self.assertEqual(hashlib.sha256(raw[name]).hexdigest(), expected)
        prefix = '0e02a3ca-3b6f-4ed3-acaa-29cc4a3ab35f/'
        before, after = (json.loads(raw[prefix + name]) for name in ('before.json', 'after.json'))
        self.assertEqual(before['invariants'], after['invariants'])
        self.assertEqual(before['stats'], after['stats'])
        loaded = dict(line.split('=', 1) for line in raw[prefix + 'loaded-owner.txt'].decode().splitlines())
        self.assertEqual(loaded['pinned'], 'N')
        for name in ('clock_enables', 'rail_enables', 'generation', 'source_touched'):
            self.assertEqual(loaded[name], '0')
        for counts in proof['regulator_open_before_loaded_after'].values():
            self.assertEqual(counts, [1, 2, 1])
        self.assertFalse(proof['resource_lease_requested'])
        self.assertEqual(raw[prefix + 'exit-status'].strip(), b'0')


if __name__ == '__main__':
    unittest.main()
