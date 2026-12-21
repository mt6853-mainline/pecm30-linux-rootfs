#!/usr/bin/env python3
"""Identify the actual completed systemd sleep invocation from its sealed journal, not transient unit properties."""

import json
import re


def invocation_from_journal(journal):
    records = [json.loads(line) for line in journal.splitlines() if line]
    children = [record for record in records if record.get('_SYSTEMD_UNIT') == 'systemd-suspend.service']
    identities = {record.get('_SYSTEMD_INVOCATION_ID') for record in children}
    if len(identities) != 1:
        raise ValueError('one actual systemd-suspend child invocation is required')
    invocation = identities.pop()
    if not isinstance(invocation, str) or not re.fullmatch('[0-9a-f]{32}', invocation):
        raise ValueError('actual sleep invocation identity is invalid')
    messages = [record.get('MESSAGE') for record in children]
    required = ("Successfully froze unit 'user.slice'.", "Performing sleep operation 'suspend'...",
                "System returned from sleep operation 'suspend'.", "Successfully thawed unit 'user.slice'.")
    cursor = 0
    for message in required:
        try:
            cursor = messages.index(message, cursor) + 1
        except ValueError as error:
            raise ValueError('actual user freeze/suspend/return/thaw sequence is missing or out of order') from error
    if not any(record.get('INVOCATION_ID') == invocation and record.get('MESSAGE') == 'Finished System Suspend.'
               for record in records):
        raise ValueError('PID1 did not record successful completion of this exact sleep invocation')
    return invocation
