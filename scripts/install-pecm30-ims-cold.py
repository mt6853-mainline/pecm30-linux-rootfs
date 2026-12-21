#!/usr/bin/env python3
"""File-only cold IMS install/rollback in a new masked boot; never resets or starts hardware."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import uuid


SOURCE = Path(__file__).resolve().parent
STATE_PARENT = Path('/var/lib/pecm30-ims-cold-upgrades')
UNITS = ('pecm30-radio-start.service', 'pecm30-radio-ready.service', 'pecm30-gsm-mux.service', 'ModemManager.service')
PROVIDERS = ('pecm30_md_resource_owner', 'pecm30_md_loader', 'n_gsm', 'scp_pwr2', 'pecm30_scp_logger',
             'pecm30_scp_sensor_event', 'pecm30_dpmaif', 'pecm30_scp_probe', 'pecm30_modem_brom_live')


def command(arguments):
    environment = {name: value for name, value in os.environ.items()
                   if not name.startswith(('DBUS_', 'SYSTEMD_BUS_', 'SYSTEMD_HOST', 'SYSTEMD_MACHINE', 'SYSTEMD_SCOPE'))}
    environment['LC_ALL'] = 'C'
    return subprocess.check_output(arguments, text=True, env=environment, timeout=15).strip()


def inactive_boot(reference, expected, root=Path('/'), run=command, kernel=None):
    if os.geteuid() != 0:
        raise ValueError('root is required for cold file installation')
    boot = (root / 'proc/sys/kernel/random/boot_id').read_text().strip()
    if str(uuid.UUID(boot)) != boot or expected != boot:
        raise ValueError('explicit current diagnostic boot ID mismatch')
    if boot == reference['boot']:
        raise ValueError('a new masked diagnostic boot is required; the old uncertain IMS owner must not be touched')
    tokens = (root / 'proc/cmdline').read_text().split()
    serials = [token.split('=', 1)[1] for token in tokens
               if token.startswith(('androidboot.serialno=', 'oplusboot.serialno='))]
    if serials != [reference['serial']] or tokens.count('pecm30.radio=1') != 1:
        raise ValueError('fixed target serial or radio boot policy mismatch')
    if any(tokens.count('systemd.mask=' + unit) != 1 for unit in UNITS):
        raise ValueError('all four radio/MM units must be masked by this diagnostic kernel command line')
    if (kernel or os.uname().release) != reference['kernel']:
        raise ValueError('diagnostic kernel differs from the accepted radio kernel')
    mounts = (root / 'proc/self/mountinfo').read_text().splitlines()
    separated = [line.split(' - ', 1) for line in mounts]
    if not any(len(parts) == 2 and len(parts[0].split()) >= 5 and parts[1].split() and
               parts[0].split()[4] == '/run' and parts[1].split()[0] == 'tmpfs' for parts in separated):
        raise ValueError('runtime must be a fresh per-boot tmpfs')
    if any((root / 'sys/module' / name).exists() for name in PROVIDERS) or (root / 'sys/class/net/ccmni0').exists():
        raise ValueError('radio/SCP/data providers already exist; no live replacement or cold-reset replay')
    if any((root / 'run' / name).exists() for name in ('pecm30-ims-control', 'pecm30-ims-notification', 'pecm30-ereg', 'pecm30-gsm-mux')):
        raise ValueError('radio runtime ownership exists; it must not be erased or relabeled')
    for unit in UNITS:
        properties = dict(line.split('=', 1) for line in run(
            ['/usr/bin/systemctl', 'show', unit, '-p', 'ActiveState', '-p', 'MainPID']).splitlines())
        if properties != {'ActiveState': 'inactive', 'MainPID': '0'}:
            raise ValueError('a masked radio/MM unit is not inactive: ' + unit)
    profiles = run(['/usr/bin/nmcli', '-t', '-f', 'TYPE,AUTOCONNECT', 'connection', 'show']).splitlines()
    if any(line.startswith('gsm:') and line != 'gsm:no' for line in profiles):
        raise ValueError('cellular autoconnect must remain disabled')
    return {'boot': boot, 'source_boot': reference['boot'], 'installation': 'masked-files-only',
            'hardware_started': False, 'MD_cold_witness_proven': False, 'ordinary_data': False}


def head(core, transaction):
    path = transaction.state.parent / 'active.json'
    core.protected(path, missing=True)
    if not path.exists():
        return None
    value = core.read_json(path)
    if set(value) != {'transaction', 'package'} or str(uuid.UUID(value['transaction'])) != value['transaction']:
        raise ValueError('invalid cold deployment head')
    return value


def operate(release, transaction, expected, rollback=False, guard=None):
    core = release.CORE
    reference = release.verify_handoff(core.read_json(transaction.source / 'handoff.json'))
    guard = guard or (lambda: inactive_boot(reference, expected))
    guard()
    transaction.state.parent.mkdir(mode=0o700, exist_ok=True)
    core.protected(transaction.state.parent)
    with transaction.lock(global_scope=True):
        runtime = guard()
        wanted = {'transaction': transaction.state.name, 'package': transaction.package_hash}
        active = head(core, transaction)
        if rollback:
            if active != wanted:
                raise ValueError('cold rollback does not own the deployment head')
        elif transaction.state.exists():
            if active != wanted:
                raise ValueError('existing cold transaction no longer owns the deployment head')
        else:
            if active:
                prior = transaction.state.parent / active['transaction'] / 'journal.json'
                core.protected(prior)
                previous = core.read_json(prior)
                if previous['package'] != active['package'] or previous['phase'] not in ('installed-inactive', 'restored-inactive'):
                    raise ValueError('an earlier cold file transaction is incomplete')
            if shutil.disk_usage(transaction.state.parent).free < 256 * 1024 * 1024:
                raise ValueError('insufficient durable rollback headroom')
            transaction.prepare(runtime)
            core.save(transaction.state.parent / 'active.json', wanted)
        with transaction.lock():
            journal = transaction.journal()
            if journal['runtime']['source_boot'] != reference['boot']:
                raise ValueError('cold transaction source reference changed')
            if journal['phase'] not in ('prepared', 'applying', 'applied', 'installed-inactive', 'restoring', 'restored', 'restored-inactive'):
                raise ValueError('unknown cold transaction phase')
            if rollback:
                guard()
                transaction.restore()
                transaction.record(phase='restored-inactive', last_diagnostic_boot=runtime['boot'])
                return
            if journal['phase'] in ('restored', 'restored-inactive', 'restoring'):
                raise ValueError('a reverted cold transaction cannot be reapplied; use a new transaction')
            if journal['phase'] == 'installed-inactive':
                transaction.verify(True)
                return
            try:
                guard()
                transaction.apply()
                guard()
                transaction.record(phase='installed-inactive', last_diagnostic_boot=runtime['boot'])
            except BaseException:
                guard()
                transaction.restore()
                transaction.record(phase='restored-inactive', last_diagnostic_boot=runtime['boot'])
                raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--check-package', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    action.add_argument('--execute', action='store_true')
    action.add_argument('--rollback', action='store_true')
    parser.add_argument('--expect-package-sha256')
    parser.add_argument('--expect-boot-id')
    parser.add_argument('--transaction', type=Path)
    arguments = parser.parse_args(argv)
    if not any((arguments.check_package, arguments.preflight_only, arguments.execute, arguments.rollback)):
        print(json.dumps({'hardware_access': False, 'install': False, 'reset': False, 'activation': False,
                          'required': 'new masked diagnostic boot; explicit package SHA256 and boot ID'}))
        return 0
    if not arguments.expect_package_sha256 or (not arguments.check_package and not arguments.expect_boot_id):
        parser.error('explicit cold package SHA256 and current diagnostic boot ID are required')
    manifest_path = SOURCE / 'cold-package.json'
    if hashlib.sha256(manifest_path.read_bytes()).hexdigest() != arguments.expect_package_sha256:
        raise ValueError('explicit cold package SHA256 mismatch before dependency import')
    inventory = json.loads(manifest_path.read_text())['files']
    for name in ('cold-package.json', 'install-pecm30-ims-cold.py', 'pecm30-ims-cold-release.py', 'pecm30-ims-release.py'):
        path = SOURCE / name
        for component in (path, *path.parents):
            metadata = component.lstat()
            if metadata.st_uid not in (0, os.geteuid()) or metadata.st_mode & 0o022 or stat.S_ISLNK(metadata.st_mode):
                raise ValueError('untrusted cold controller path')
        if name != 'cold-package.json' and hashlib.sha256(path.read_bytes()).hexdigest() != inventory[name]:
            raise ValueError('cold controller dependency mismatch before import')
    specification = importlib.util.spec_from_file_location('ims_cold_install_release', SOURCE / 'pecm30-ims-cold-release.py')
    release = importlib.util.module_from_spec(specification)
    exec(compile((SOURCE / 'pecm30-ims-cold-release.py').read_bytes(), str(SOURCE / 'pecm30-ims-cold-release.py'), 'exec'), release.__dict__)
    release.verify_package(SOURCE, arguments.expect_package_sha256)
    if arguments.check_package:
        print(json.dumps({'package': 'verified', 'hardware_access': False, 'installation': 'not-attempted'}))
        return 0
    reference = release.verify_handoff(release.CORE.read_json(SOURCE / 'handoff.json'))
    runtime = inactive_boot(reference, arguments.expect_boot_id)
    if arguments.preflight_only:
        print(json.dumps({'preflight': 'passed', 'runtime': runtime, 'files_changed': False}))
        return 0
    state = arguments.transaction or STATE_PARENT / str(uuid.uuid4())
    if state.parent != STATE_PARENT or str(uuid.UUID(state.name)) != state.name:
        raise ValueError('cold transaction must be in the fixed private directory')
    transaction = release.ColdFileTransaction(SOURCE, arguments.expect_package_sha256, state)
    operate(release, transaction, arguments.expect_boot_id, rollback=arguments.rollback)
    print(json.dumps({'installed': not arguments.rollback, 'restored': arguments.rollback, 'transaction': str(state),
                      'hardware_started': False, 'IMS_registered': False, 'requires_ordered_cold_startup': True}))
    return 0


if __name__ == '__main__':
    os.umask(0o077)
    raise SystemExit(main())
