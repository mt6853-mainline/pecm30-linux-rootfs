#!/usr/bin/env python3
"""Check receipt and access validation offline, without a system bus or a modem."""

import hashlib
import json
from pathlib import Path
import runpy
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock


ROOT = Path(__file__).resolve().parents[1]
CHECK = runpy.run_path(str(ROOT / 'scripts/pecm30-ims-registered-check.py'))
ENTRY = ROOT / 'out/pecm30-ims-prefix-sync-20261214' / CHECK['ENTRY'].parent.name / CHECK['ENTRY'].name
if hashlib.sha256(ENTRY.read_bytes()).hexdigest() != CHECK['CLIENT_SHA']:
    raise ValueError('need frozen registration client')
CLIENT = runpy.run_path(str(ENTRY))


def report(rat, hint):
    fields = {'observed': ('b', True), 'field-count': ('u', 8), 'registration-state': ('i', 1),
              'registration-type': ('i', 0), 'extension-1': ('i', 2), 'deregistration-cause': ('i', 0),
              'rat': ('i', rat), 'reported-access-hint': ('s', hint)}
    return {key: dict(type=kind, data=value) for key, (kind, value) in fields.items()}


class Access(unittest.TestCase):
    def test_both_accesses(self):
        for access, rat, hint in ((16384, 0, 'lte'), (32768, 5, 'nr')):
            self.assertEqual(CHECK['reported_access'](report(rat, hint), access, CLIENT['field']), hint)

    def test_mismatched_or_nonregistration_report(self):
        for key, value in (('rat', 0), ('reported-access-hint', 'lte'), ('observed', False), ('field-count', 7),
                           ('registration-state', 0), ('registration-type', 1), ('extension-1', 1),
                           ('deregistration-cause', 1)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                wrong = report(5, 'nr')
                wrong[key]['data'] = value
                CHECK['reported_access'](wrong, 32768, CLIENT['field'])

    def test_ambiguous_or_cross_rat(self):
        for access in (0, 16384, 49152):
            with self.subTest(access=access), self.assertRaises(ValueError):
                CHECK['reported_access'](report(5, 'nr'), access, CLIENT['field'])


class Receipt(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.context = dict(boot='sample', manager=(42, 314), ordinary_data=False)
        self.client = dict(CLIENT, private=Mock())
        for index, phase in enumerate(CLIENT['Attempt'].sequence, 1):
            (self.directory / phase).write_text(json.dumps(dict(phase=phase, context=self.context, monotonic_ns=index)))

    def check(self):
        return CHECK['receipt'](self.client, self.directory, self.context)

    def test_exact_sequence(self):
        self.assertEqual(tuple(self.check()), CLIENT['Attempt'].sequence)

    def test_owner_drift(self):
        self.context['manager'] = (42, 315)
        with self.assertRaisesRegex(ValueError, 'different registration context'):
            self.check()

    def test_missing_or_extra_record(self):
        (self.directory / 'registered').rename(self.directory / 'foreign')
        with self.assertRaisesRegex(ValueError, 'incomplete attempt'):
            self.check()

    def test_reordered(self):
        path = self.directory / 'registered'
        path.write_text(json.dumps(dict(json.loads(path.read_text()), monotonic_ns=1)))
        with self.assertRaisesRegex(ValueError, 'invalid receipt order'):
            self.check()

    def test_no_positive_result_after_nv_or_mapping_change(self):
        baseline = dict.fromkeys(range(5), 'hash')
        for matches in (False, True):
            maint = SimpleNamespace(NvPolicy=lambda reference: SimpleNamespace(baseline=baseline),
                                    readonly_nv=Mock(return_value=baseline if matches else {}))
            model = SimpleNamespace(sample=Mock(side_effect=[('listener', dict(mapping=1, revision=12)),
                                                            ('listener', dict(mapping=2, revision=13))]),
                                    client=self.client, times=self.check(), context=self.context,
                                    directory=self.directory, reference={'nv_original': []}, maintenance=maint)
            with self.assertRaisesRegex(ValueError, 'session changed' if matches else 'NV verification failed'):
                CHECK['Registered'].check(model)
            maint.readonly_nv.assert_called_once_with([], hashes=True)


if __name__ == '__main__':
    unittest.main()
