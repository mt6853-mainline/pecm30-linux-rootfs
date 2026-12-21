#!/usr/bin/env python3
"""Host-only validation of a late reply without replaying its SHM_INIT request."""

import importlib.util
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "artifacts/pecm30-lte-reference-20261209/late-shm-resume-once.py"
SPEC = importlib.util.spec_from_file_location("late_reply", SOURCE)
LATE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LATE)


class LateReplyTests(unittest.TestCase):
    def test_exact_real_reply_is_required(self):
        LATE.validate_mailbox((0x20000, 0x8e0bd000, 0, 2, 0, 512))

    def test_every_mailbox_word_is_verified(self):
        for index in range(len(LATE.EXPECTED_MAILBOX)):
            changed = list(LATE.EXPECTED_MAILBOX)
            changed[index] ^= 1
            with self.subTest(index=index), self.assertRaises(ValueError):
                LATE.validate_mailbox(changed)

    def test_other_notifications_cannot_be_discarded(self):
        for irq in (0, 1, 1 << 15, 512 | 4, 512 | (1 << 15)):
            changed = list(LATE.EXPECTED_MAILBOX)
            changed[-1] = irq
            with self.subTest(irq=irq), self.assertRaises(ValueError):
                LATE.validate_mailbox(changed)

    def test_no_reset_shared_memory_clear_or_shm_replay(self):
        source = SOURCE.read_text()
        for forbidden in ("send=1", "clear_ccism=1", "--cold-scp", "0x1209", "power_off_only=1"):
            self.assertNotIn(forbidden, source)
        self.assertIn("'clear_ccism=0'", source)
        self.assertLess(source.index("result['remaining_irq']"), source.index("write_text('1\\n')"))


if __name__ == "__main__":
    unittest.main()
