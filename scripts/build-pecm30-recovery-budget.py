#!/usr/bin/env python3
"""Keep the native recovery budget and backoff across modem recreation without changing the live plugin."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'artifacts/pecm30-md-recovery-20261210/ereg-lease-v12-source'
SOURCE_HASH = 'c963a7b76cd05cd7f5cc62df427d61d064560095ca61bf50c0c10eb7ab60036d'
POLICY_HASH = '999e2ed4c59b06994a5fd9b6411d85563d8bb19ec439ac25c863746b37a8e615'
PLUGIN_HASH = '99a1569315e895c1a7b075e08bc20e22affbf5fcf0bec9d73b8c1cd4d61f2a7b'
POLICY = '''

static Pecm30RadioRecovery process_recovery;

static gboolean
process_recovery_due (Pecm30Radio *ports, gint64 now,
                      gboolean registered, gboolean unregistered, gboolean eligible)
{
    ports->recovery.attempts = MAX (ports->recovery.attempts, process_recovery.attempts);
    if (!pecm30_radio_recovery_due (&ports->recovery, now, registered, unregistered, eligible))
        return FALSE;
    return now >= process_recovery.next_attempt;
}

static gboolean
process_recovery_step (Pecm30Radio *ports, gint64 now,
                       gboolean registered, gboolean unregistered, gboolean eligible)
{
    if (!process_recovery_due (ports, now, registered, unregistered, eligible) ||
        !pecm30_radio_recovery_step (&ports->recovery, now, registered, unregistered, eligible))
        return FALSE;
    process_recovery.attempts = ports->recovery.attempts;
    process_recovery.next_attempt = ports->recovery.next_attempt;
    return TRUE;
}
'''


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace(source, before, after):
    if source.count(before) != 1:
        raise ValueError('actual native recovery specialization site changed')
    return source.replace(before, after)


def build(destination):
    for path, expected in ((SOURCE / 'mm-radio-pecm30.c', SOURCE_HASH),
                           (SOURCE / 'pecm30-radio-recovery.h', POLICY_HASH),
                           (SOURCE / 'libmm-plugin-pecm30.so', PLUGIN_HASH)):
        if digest(path) != expected:
            raise ValueError('actual deployed native recovery baseline changed')
    destination = destination.resolve()
    destination.relative_to(ROOT / 'out')
    destination.mkdir(mode=0o700)
    copied = {}
    for path in SOURCE.iterdir():
        if path.suffix in ('.c', '.h') or path.name == 'build-pecm30-modemmanager-plugin.sh':
            shutil.copyfile(path, destination / path.name)
            copied[path.name] = digest(path)
    path = destination / 'mm-radio-pecm30.c'
    source = path.read_text()
    source = replace(source, 'pecm30_radio_recovery_due (&ports->recovery, now, registered, unregistered, eligible)',
                     'process_recovery_due (ports, now, registered, unregistered, eligible)')
    source = replace(source, 'pecm30_radio_recovery_step (&ports->recovery, now, registered, unregistered, eligible)',
                     'process_recovery_step (ports, now, registered, unregistered, eligible)')
    source = replace(source, '} Pecm30Radio;', '} Pecm30Radio;' + POLICY)
    path.write_text(source)
    manifest = {'baseline_plugin': PLUGIN_HASH, 'baseline_source': copied,
                'candidate_source': {name: digest(destination / name) for name in copied},
                'policy': 'three-native-recoveries-per-MM-process-with-cross-object-backoff',
                'live_deployment': False, 'hardware_access': False}
    (destination / 'source-manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.output), indent=2, sort_keys=True))
