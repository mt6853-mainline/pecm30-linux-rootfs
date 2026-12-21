"""Additional continuity evidence, never a substitute for a cold owner or a release."""

from dataclasses import dataclass
import re


ASYNCHRONOUS = {0x2f00, 0x2f01, 0x2f05, 0x2f09}
SYNCHRONOUS = {0x2f02, 0x2f03, 0x2f08, 0x2f0a, 0x2f2b, 0x2f7b}
ACTIVE_RECEIPTS = {0xaf20, *(command | 0x8000 for command in SYNCHRONOUS)}


@dataclass(frozen=True)
class SpeechSnapshot:
    epoch: int
    generation: int
    call: int
    transaction: int
    phase: int
    flags: int
    pending: int
    ack: int

    @classmethod
    def read(cls, value):
        if not isinstance(value, str) or len(value) > 128 or not re.fullmatch('held-v1(?: (?:0|[1-9][0-9]{0,19})){8}', value):
            raise ValueError('missing canonical kernel ownership snapshot')
        snapshot = cls(*map(int, value.split()[1:]))
        snapshot.validate()
        return snapshot

    def validate(self):
        if self.epoch != 1 or not 0 < self.generation < 2**31 or not self.call <= self.transaction < 2**64:
            raise ValueError('invalid speech epoch or counters')
        if not self.flags & 1 or self.flags & ~15:
            raise ValueError('not managed, cancelled, released or unknown')
        if not self.call:
            if (self.transaction, self.phase, self.flags, self.pending, self.ack) != (0, 0, 1, 0, 0):
                raise ValueError('not the initial channel')
            return
        if self.transaction < 2 * self.call - 1:
            raise ValueError('missing prior terminal transaction')
        if self.phase in (1, 2):
            valid = (self.pending == 0x2f20 and self.flags in (1, 3) and
                     self.ack == (0 if self.call == 1 else 0xaf21))
        elif self.phase == 3:
            valid = not self.pending and self.ack in ACTIVE_RECEIPTS
            if self.transaction == 2 * self.call - 1:
                valid = valid and self.ack == 0xaf20 and not self.flags & 4
        elif self.phase in (4, 5):
            valid = self.pending == 0x2f21 and self.ack in ACTIVE_RECEIPTS and self.flags == 3
        elif self.phase in (0, 6):
            valid = not self.pending and self.ack == 0xaf21 and self.flags == 3
        elif self.phase in (7, 8):
            valid = (self.ack in ACTIVE_RECEIPTS and self.flags in (1, 9) and
                     (self.pending in SYNCHRONOUS or (self.phase == 7 and self.pending in ASYNCHRONOUS)))
        else:
            valid = False
        if self.phase not in (1, 2, 3) and self.transaction < 2 * self.call:
            valid = False
        if not valid:
            raise ValueError('inconsistent managed phase, pending command or receipt')


class SpeechContinuity:
    def __init__(self, generation, initial):
        first = SpeechSnapshot.read(initial)
        if type(generation) is not int or first.generation != generation or first.call:
            raise ValueError('must start from the original idle channel')
        self.previous = first

    def observe(self, value):
        previous, self.previous = self.previous, None
        if previous is None:
            raise ValueError('speech continuity already lost')
        current = SpeechSnapshot.read(value)
        calls = current.call - previous.call
        transactions = current.transaction - previous.transaction
        if current.generation != previous.generation or calls < 0 or transactions < calls:
            raise ValueError('replaced provider or counters went backwards')
        if calls:
            required = 2 * calls - int(previous.phase in (0, 4, 5, 6)) + int(current.phase in (0, 4, 5, 6, 7, 8))
            if transactions < required:
                raise ValueError('new call without enough intervening transactions')
        elif transactions:
            if previous.phase in (0, 4, 5, 6) or current.phase in (1, 2):
                raise ValueError('unexpected transaction on the same call')
        else:
            forward = {0: (), 1: (2, 3), 2: (3,), 3: (), 4: (5, 6, 0), 5: (6, 0), 6: (0,), 7: (8, 3), 8: (3,)}
            if previous.phase != current.phase and current.phase not in forward[previous.phase]:
                raise ValueError('backwards transition on the same transaction')
            if previous.phase == current.phase and (previous.pending, previous.ack) != (current.pending, current.ack):
                raise ValueError('command changed without a transaction')
            if previous.phase == 7 and current.phase == 8 and (previous.pending, previous.ack) != (current.pending, current.ack):
                raise ValueError('changed synchronous operation during publication')
            if previous.phase in (7, 8) and current.phase == 3:
                asynchronous = previous.pending in ASYNCHRONOUS
                expected = previous.ack if asynchronous else previous.pending | 0x8000
                if bool(current.flags & 4) != asynchronous or current.ack != expected:
                    raise ValueError('control acknowledgement mismatch')
            if previous.phase == current.phase == 3 and (previous.flags ^ current.flags) & 4:
                raise ValueError('publication type changed on the same active transaction')
        if not calls and previous.flags & 2 and not current.flags & 2:
            raise ValueError('stop withdrawn on the same call')
        self.previous = current
        return current
