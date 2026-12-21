#!/usr/bin/env python3
"""Prove that the same MM instance stopped IMS without retiring the speech channel."""


def require(condition, message):
    if not condition:
        raise ValueError(message)


def standby(client, status, expected):
    field = client['field']
    flags = client['switches']
    require(client['generations'](status) == expected, 'changed IMS owners')
    flags(status, True, 'registration-known', 'sms-submit-quiet')
    flags(status, False, 'registered', 'voice-available', 'sms-available', 'shutdown-requested')
    require(field(status, 'reporting-mode', 'i') == 0, 'unexpected CIREG reporting mode')
    control = field(status, 'configuration-control', 'a{sv}')
    bearer = field(status, 'bearer-control', 'a{sv}')
    speech = field(status, 'speech-audio', 'a{sv}')
    require(all('failure' not in group for group in (control, bearer, speech)), 'failed IMS shutdown')
    require(field(control, 'mode', 's') == 'stopped', 'IMS controller not stopped')
    flags(control, True, 'engine-off-proved', 'engine-known')
    flags(control, False, 'durable-intent', 'command-pending', 'engine-enabled', 'shutdown-contradicted',
          'configuration-accepted', 'private-interface-pending', 'private-interface-rejected',
          'private-global-confirmed', 'private-prefix-waiting', 'registration-recheck-scheduled',
          'registration-recheck-deferred', 'speech-stop-pending')
    for key in ('active-services', 'private-interface-confirmed', 'private-interface-generation'):
        require(field(control, key, 'u') == 0, 'unreleased control state: ' + key)
    flags(bearer, False, 'write-pending', 'durable-intent', 'notification-mode-uncertain')
    require(not field(bearer, 'mode', 'u') and not field(bearer, 'queued', 'u'), 'remaining subscription')
    apn = field(status, 'apn-preparation', 'a{sv}')
    flags(apn, False, 'pending', 'faulted', 'durable-intent', 'lock-uncertain')
    flags(speech, True, 'backend-attached')
    flags(speech, False, 'attempted', 'operation-pending', 'audio-ready', 'shutdown-requested', 'channel-retired')
    require(field(speech, 'phase', 's') == 'idle' and
            field(field(speech, 'cold-platform', 'a{sv}'), 'state', 's') == 'claimed-idle', 'speech not idle')
    return field(status, 'revision', 't')


def verify_pair(client, expected, first, last):
    before = standby(client, first, expected)
    after = standby(client, last, expected)
    require(after >= before, 'status revision regressed')
    return after
