#!/usr/bin/env python3
"""Bind an ordered cold handoff to the actual new-plugin PM8 predecessor, without changing historical gates."""

from contextlib import contextmanager
import hashlib
import importlib.util
import json
from pathlib import Path


BOOT_ID = '86fddef6-2174-497c-8e7f-bdc8b8f74797'
BASE = Path('/var/lib/pecm30-recovery-budget-20261210')
RADIO = Path('/var/lib/pecm30-radio-startup')
MANIFEST_HASH = '33c8a4cde642c5844d4f397070a9d3eea02d591128f49a8fc0eed124b43537d5'
OBSERVER = BASE / 'logind-tools-v1/pecm30-budget-logind-once.py'
OBSERVER_HASH = 'f48d070bdd84a8d5e84cdf10fcbb49eb85115e53b1637a4b5abe7f2d134ac986'
CHECKPOINT = BASE / 'checkpoint-budget-PM8-v1/health.json'
CHECKPOINT_HASH = '9c78dec51544e514d19868bc22a7a97d3187131a84ea189bada3691e06db87ef'
COMPONENTS = None


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def components():
    global COMPONENTS
    if COMPONENTS is None:
        if digest(OBSERVER) != OBSERVER_HASH:
            raise ValueError('actual PM8 budget-plugin observer changed')
        specification = importlib.util.spec_from_file_location('budget_cold_actual_PM8', OBSERVER)
        observer = importlib.util.module_from_spec(specification)
        specification.loader.exec_module(observer)
        current = observer.dependencies()
        observer.run(current, observe=True)
        COMPONENTS = current
    return COMPONENTS


def assets():
    control, factory, core, device, pm, initial, reader, backend, journal, deep = components()
    if device.radio.identity() != BOOT_ID or digest(RADIO / 'bundle.json') != MANIFEST_HASH:
        raise ValueError('actual new-plugin cold-handoff target or software changed')
    device.radio.verify_bundle()
    device.radio.data_guard()
    return None, device.radio, None, device.radio.load_startup().SOURCE_POLICY


@contextmanager
def power_lock(radio):
    with components()[3].lock():
        yield


def projection(snapshot):
    changing = {'source_requests_on', 'source_requests_off', 'source_users', 'source_pending', 'source_awake'}
    return {'owner': {name: value for name, value in snapshot['source']['owner'].items() if name not in changing},
            'owners': snapshot['owners'], 'modules': snapshot['invariants']['modules'],
            'records': snapshot['invariants']['records'], 'stats': snapshot['stats'],
            'PM': {name: snapshot['parameters'][name] for name in
                   ('svc_pm_attempts', 'svc_pm_refused', 'svc_pm_suspends', 'svc_pm_resumes', 'svc_pm_noirq_count')}}


def native_state(old, radio, policy):
    current = components()[6].snapshot()
    return {'native': projection(current), 'source': current['source'], 'manifest_sha256': MANIFEST_HASH}


def require_continuity(current, before):
    if current['native'] != before['native'] or current['manifest_sha256'] != before['manifest_sha256']:
        raise ValueError('actual native PM8 predecessor changed')
    for name in ('source_requests_on', 'source_requests_off'):
        if int(current['source']['owner'][name]) < int(before['source']['owner'][name]):
            raise ValueError('actual source history decreased before cold handoff')


def require_checkpoint(current):
    radio = components()[3].radio
    radio.protected(CHECKPOINT)
    if digest(CHECKPOINT) != CHECKPOINT_HASH:
        raise ValueError('actual new-plugin PM8 checkpoint changed')
    before = json.loads(CHECKPOINT.read_text())
    if before['stats']['success'] != '8' or before['parameters']['svc_pm_noirq_count'] != '7':
        raise ValueError('actual new-plugin PM8/noirq7 checkpoint is absent')
    require_continuity(current, {'native': projection(before), 'source': before['source'], 'manifest_sha256': MANIFEST_HASH})
