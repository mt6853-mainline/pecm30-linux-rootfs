#!/usr/bin/env python3
"""Exception-safe cleanup for a guarded, once-only radio diagnostic controller."""

import json
from pathlib import Path
import subprocess


def mm_debug_enabled(controller):
    pid = controller.command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value'])
    return '--debug' in Path('/proc', pid, 'cmdline').read_bytes().decode().split('\0')


def cleanup(controller, manual=False):
    evidence = controller.EVIDENCE
    if not evidence.exists():
        return
    utility = controller.load('transaction_utility', controller.BASE / 'network-staging/upgrade-pecm30-radio-plugin.py')
    with utility.transaction_lock(evidence):
        if (evidence / 'cleanup-complete').exists():
            return
        owner = controller.owner_tools()
        controller.guard(owner)
        if controller.DEBUG.exists() and controller.DEBUG.read_text() != controller.DEBUG_CONTENT:
            raise ValueError('unexpected runtime debug override; refusing removal')
        if manual:
            (evidence / 'watchdog-intervened').touch(exist_ok=True)
        errors = []
        debug_ok = False
        try:
            if (evidence / 'injection-intent').exists():
                try:
                    registered = owner.registered(owner.modem()) and (evidence / 'automatic-core-verified').exists()
                except subprocess.CalledProcessError:
                    registered = False
                if not registered and not (evidence / 'manual-network-restore').exists():
                    controller.command(['systemctl', 'start', 'ModemManager'])
                    (evidence / 'manual-network-restore').touch(exist_ok=False)
                    output = controller.command(['mmcli', '--timeout=160', '-m', '0', '--3gpp-register-home'], timeout=165)
                    (evidence / 'manual-network-restore.txt').write_text(output + '\n')
        except (OSError, subprocess.SubprocessError) as error:
            errors.append({'phase': 'network-restore', 'error': str(error),
                           'output': str(getattr(error, 'output', ''))})
        finally:
            try:
                if controller.DEBUG.exists():
                    if controller.DEBUG.read_text() != controller.DEBUG_CONTENT:
                        raise ValueError('runtime debug override changed; refusing removal')
                    (evidence / 'debug-cleanup-started').touch(exist_ok=True)
                    controller.DEBUG.unlink()
                if ((evidence / 'debug-cleanup-started').exists() and
                        not (evidence / 'debug-cleanup-complete').exists()):
                    controller.command(['systemctl', 'daemon-reload'])
                    controller.command(['systemctl', 'restart', 'ModemManager'], timeout=45)
                if mm_debug_enabled(controller):
                    raise ValueError('temporary MM debug mode remains enabled')
                (evidence / 'debug-cleanup-complete').touch(exist_ok=True)
                debug_ok = True
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                errors.append({'phase': 'debug-cleanup', 'error': str(error)})
        try:
            modem = controller.wait_registered(owner)
            controller.guard(owner)
            if not debug_ok:
                raise ValueError('normal MM debug cleanup is unproven')
            (evidence / 'normal-modem.json').write_text(json.dumps(modem, indent=2) + '\n')
            (evidence / 'cleanup-complete').touch(exist_ok=True)
        except (OSError, ValueError, TimeoutError, subprocess.SubprocessError) as error:
            errors.append({'phase': 'normal-registration', 'error': str(error)})
        if errors:
            descriptor = evidence / 'cleanup-errors.jsonl'
            with descriptor.open('a') as output:
                for error in errors:
                    output.write(json.dumps(error) + '\n')
            raise RuntimeError('; '.join(error['phase'] + ': ' + error['error'] for error in errors))
