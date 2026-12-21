#!/usr/bin/env python3
"""Boot-bound two-stage IMS maintenance; default is passive and execution needs fresh approval."""

import argparse
import array
from contextlib import contextmanager
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import uuid


sys.dont_write_bytecode = True
SOURCE = Path(__file__).resolve().parent
STATE = Path('/var/lib/pecm30-ims-apn-maintenance-20261212')
RADIO = Path('/var/lib/pecm30-radio-startup')
SERIAL = 'PECM30TEST000001'
PACKAGE = 'eb24217635e077b61a185ecda201dc702e973e458d618735ce5450e437666a8b'
HANDOFF = 'cda6abb0a23b1259a96e6eb31d197cfc90353242d7f9c5709b5a1780d378e5ce'
CONTROLLER = 'c22f250bbc6ef47784b581b40baccadd6a22eff91ed4e703ee7ce44905febb80'
STOP_CONTROL = '7febf3f3ea1f75894f9715e089e6122f492c517a52d5caf9dafda9b38168b969'
SCOPE = {'boots': 2, 'IMS_initialization_registration_only': True, 'SMS_tests': False,
         'call_audio_tests': False, 'ordinary_data': False, 'partition_flashing': False,
         'USB_role_changes': False, 'original_NV_writes': False, 'COW_merge': False,
         'automatic_retry': False, 'automatic_third_boot': False}
LEASES = {'configuration': 'pecm30-ims-control', 'notification': 'pecm30-ims-notification', 'EREG': 'pecm30-ereg'}
ROUTING_PREFIXES = ('DBUS_', 'SYSTEMD_BUS_', 'SYSTEMD_HOST', 'SYSTEMD_MACHINE', 'SYSTEMD_SCOPE')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def protected(path, private=False):
    for component in (path, *path.parents):
        metadata = component.lstat()
        if metadata.st_uid not in (0, os.geteuid()) or metadata.st_mode & 0o022 or stat.S_ISLNK(metadata.st_mode):
            raise ValueError('untrusted APN maintenance path: ' + str(component))
        if component == path and private and not stat.S_ISREG(metadata.st_mode):
            raise ValueError('private maintenance input must be a regular file')
        if component == path and stat.S_ISREG(metadata.st_mode):
            if metadata.st_nlink != 1 or private and stat.S_IMODE(metadata.st_mode) != 0o600:
                raise ValueError('maintenance input must be a unique protected file')


def fields(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError('duplicate maintenance JSON field')
        result[name] = value
    return result


def read_json(path):
    protected(path)
    if not path.is_file():
        raise ValueError('maintenance JSON must be a regular file')
    return json.loads(path.read_text(), object_pairs_hook=fields)


def same_json(first, second):
    return json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def load(name, path, expected):
    protected(path)
    if not path.is_file():
        raise ValueError('maintenance dependency must be a regular file')
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != expected:
        raise ValueError('pinned maintenance dependency changed before import: ' + str(path))
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    exec(compile(content, str(path), 'exec'), module.__dict__)
    return module


def verify_window(source, expected):
    manifest = source / 'window.json'
    protected(manifest, private=True)
    if digest(manifest) != expected:
        raise ValueError('explicit maintenance window SHA256 mismatch')
    window = read_json(manifest)
    fixed = {'version': 1, 'kind': 'pecm30-shared-apn-two-stage-window', 'serial': SERIAL,
             'package': PACKAGE, 'handoff': HANDOFF, 'controller': CONTROLLER,
             'stop_control': STOP_CONTROL, 'scope': SCOPE}
    if (set(window) != set(fixed) | {'files'} or
            any(not same_json(window.get(name), value) for name, value in fixed.items())):
        raise ValueError('unexpected maintenance scope or release identity')
    for name, expected_hash in window['files'].items():
        path = Path(name)
        if not name or path.is_absolute() or '..' in path.parts or '\\' in name or str(path) != name:
            raise ValueError('noncanonical maintenance file inventory')
        protected(source / path)
        if not (source / path).is_file() or digest(source / path) != expected_hash:
            raise ValueError('maintenance file changed: ' + name)
    if window['files'].get('pecm30-ims-maintenance-reboot.py') != CONTROLLER or \
            window['files'].get('pecm30-ims-mdota-maintenance.py') != STOP_CONTROL or \
            window['files'].get('cold-package/cold-package.json') != PACKAGE:
        raise ValueError('physical controller or paired release inventory is missing')
    for path in source.rglob('*'):
        protected(path)
        if not path.is_dir() and (not path.is_file() or str(path.relative_to(source)) not in set(window['files']) | {'window.json', 'SHA256SUMS'}):
            raise ValueError('unlisted maintenance file')
    package = source / 'cold-package'
    release = load('apn_maintenance_release', package / 'pecm30-ims-cold-release.py',
                   window['files']['cold-package/pecm30-ims-cold-release.py'])
    release.verify_package(package, PACKAGE)
    inventory = read_json(package / 'cold-package.json')['files']
    expected_files = {'pecm30-ims-apn-maintenance.py', 'pecm30-ims-maintenance-reboot.py',
                      'pecm30-ims-mdota-maintenance.py', 'cold-package/cold-package.json', 'cold-package/SHA256SUMS',
                      *('cold-package/' + name for name in inventory)}
    if set(window['files']) != expected_files:
        raise ValueError('maintenance window inventory is not the exact paired capsule')
    if digest(package / 'handoff.json') != HANDOFF:
        raise ValueError('this window belongs to another source handoff')
    return window, release


def identity(boot, kernel, root=Path('/')):
    serials = [token.split('=', 1)[1] for token in (root / 'proc/cmdline').read_text().split()
               if token.startswith(('androidboot.serialno=', 'oplusboot.serialno='))]
    if (os.geteuid() != 0 or serials != [SERIAL] or str(uuid.UUID(boot)) != boot or
            (root / 'proc/sys/kernel/random/boot_id').read_text().strip() != boot or os.uname().release != kernel):
        raise ValueError('root, unique target serial, explicit current boot and kernel are required')


def readonly_nv(expected, root=Path('/'), hashes=False):
    result = {}
    devices = set()
    mounts = [line.split() for line in (root / 'proc/self/mountinfo').read_text().splitlines()]
    for name, wanted in expected.items():
        path = (root / 'dev/disk/by-partlabel' / name).resolve(strict=True)
        descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            metadata = os.fstat(descriptor)
            if not stat.S_ISBLK(metadata.st_mode) or metadata.st_uid or metadata.st_mode & 0o002 or metadata.st_rdev in devices:
                raise ValueError('untrusted or aliased original NV block')
            devices.add(metadata.st_rdev)
            major_minor = f'{os.major(metadata.st_rdev)}:{os.minor(metadata.st_rdev)}'
            labels = (root / 'sys/dev/block' / major_minor / 'uevent').read_text().splitlines()
            if [line for line in labels if line.startswith('PARTNAME=')] != ['PARTNAME=' + name]:
                raise ValueError('original NV partition label changed')
            size, readonly = array.array('Q', [0]), array.array('i', [0])
            fcntl.ioctl(descriptor, 0x80081272, size, True)
            fcntl.ioctl(descriptor, 0x125e, readonly, True)
            if size[0] != wanted['size'] or readonly[0] != 1:
                raise ValueError('original NV size or block read-only protection changed')
            for row in mounts:
                if len(row) < 10 or '-' not in row:
                    raise ValueError('invalid mount inventory during NV maintenance guard')
                if row[2] != major_minor:
                    continue
                separator = row.index('-')
                if separator + 3 >= len(row):
                    raise ValueError('incomplete original NV mount record')
                options, super_options = set(row[5].split(',')), set(row[separator + 3].split(','))
                if (name == 'nvram' or row[separator + 1] != 'ext4' or 'ro' not in options or 'rw' in options or
                        'ro' not in super_options or 'rw' in super_options or not super_options.intersection({'noload', 'norecovery'})):
                    raise ValueError('original NV mount is not isolated read-only without journal replay')
            if hashes:
                hasher, total = hashlib.sha256(), 0
                while block := os.read(descriptor, 1024 * 1024):
                    hasher.update(block)
                    total += len(block)
                if total != size[0] or hasher.hexdigest() != wanted['sha256']:
                    raise ValueError('original NV hash differs from the archived source')
            fcntl.ioctl(descriptor, 0x125e, readonly, True)
            if readonly[0] != 1:
                raise ValueError('original NV protection changed during inspection')
            result[name] = {'device': str(path), 'rdev': metadata.st_rdev, 'size': size[0], 'readonly': True}
        finally:
            os.close(descriptor)
    return result


class NvPolicy:
    def __init__(self, reference):
        self.reference = reference
        self.baseline = readonly_nv(reference['nv_original'], hashes=True)

    def check(self):
        if readonly_nv(self.reference['nv_original']) != self.baseline:
            raise ValueError('original NV device identity changed during physical maintenance')


def command(arguments):
    return subprocess.check_output(arguments, text=True, timeout=15).strip()


def source_gate(reference, root=Path('/'), run=command):
    if os.path.lexists(root / 'run/pecm30-apn') or (root / 'sys/class/net/ccmni0').exists():
        raise ValueError('an APN or ordinary-data owner exists')
    for name, directory in LEASES.items():
        path = root / 'run' / directory / 'lease'
        protected(path, private=True)
        if path.read_text() != reference['intents'][name]:
            raise ValueError('one of the three faulted source leases changed')
    if int((root / 'sys/module/pecm30_md_resource_owner/parameters/generation').read_text()) != reference['generation']:
        raise ValueError('source resource generation changed')
    for name in ('md_exceptions', 'md_src_error', 'svc_irq_fault', 'svc_pm_fault', 'at_tty_tx_fault', 'fs_write_inplace'):
        if (root / 'sys/module/pecm30_md_loader/parameters' / name).read_text().strip() != '0':
            raise ValueError('source modem health or NV isolation changed')
    service, path = 'org.freedesktop.ModemManager1', '/org/freedesktop/ModemManager1/Modem/0'
    status = json.loads(run(['busctl', '--json=short', 'call', service, path,
                             service + '.Modem.Pecm30.Ims', 'GetStatus']))['data'][0]
    control = status['configuration-control']['data']
    observed = {name: control[name.replace('_', '-')]['data'] for name in reference['IMS_cached_control']}
    if control['mode']['data'] != 'faulted' or status['registered']['data'] is not False or not same_json(observed, reference['IMS_cached_control']):
        raise ValueError('source IMS state differs from the exact archived fault')
    for interface, property_name in ((service + '.Modem.Voice', 'Calls'), (service + '.Modem', 'Bearers')):
        if json.loads(run(['busctl', '--json=short', 'get-property', service, path, interface, property_name]))['data'] != []:
            raise ValueError('source calls or bearers are not empty')


def approval(path, expected, window_hash, reference):
    protected(path, private=True)
    if digest(path) != expected:
        raise ValueError('explicit new authorization SHA256 mismatch')
    value = read_json(path)
    wanted = {'schema': 'pecm30-apn-maintenance-authorization-v1', 'approved': True, 'window': window_hash,
              'package': PACKAGE, 'source_boot': reference['boot'], 'scope': SCOPE}
    if not same_json(value, wanted):
        raise ValueError('a fresh authorization for this exact two-stage window is required')
    return value


def controller(source, reference, bundle, nv):
    module = load('apn_physical_controller', source / 'pecm30-ims-maintenance-reboot.py', CONTROLLER)
    stop = load('apn_normal_exit', source / 'pecm30-ims-mdota-maintenance.py', STOP_CONTROL)
    module.BASE = STATE / 'physical'
    module.REFERENCE = source / 'cold-package/handoff.json'
    module.REFERENCE_HASH = HANDOFF
    module.prepare_normal_stop = stop.prepare_stop
    original_load = module.load

    def guarded_load(name, path, expected):
        tool = original_load(name, path, expected)
        if name == 'radio':
            verifier = tool.verify_bundle
            def verify_bundle(*arguments, **options):
                result = verifier(*arguments, **options)
                if digest(RADIO / 'bundle.json') != bundle:
                    raise ValueError('active bundle changed during maintenance')
                if os.path.lexists('/run/pecm30-apn'):
                    raise ValueError('an APN intent appeared during physical maintenance')
                nv.check()
                return result
            tool.verify_bundle = verify_bundle
        return tool

    def stop_control(device, archived, evidence):
        nv.check()
        if os.path.lexists('/run/pecm30-apn'):
            raise ValueError('an APN intent appeared before normal MM exit')
        stop.stop_control(device, archived, evidence)
        if os.path.lexists('/run/pecm30-apn'):
            raise ValueError('an APN intent appeared during normal MM exit')
        nv.check()

    module.load = guarded_load
    module.graceful_stop = stop_control
    return module


def durable(path, value):
    with path.open('x') as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(json.dumps(value, indent=2, sort_keys=True) + '\n')
        stream.flush()
        os.fsync(stream.fileno())
    descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


@contextmanager
def window_lock(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    protected(directory)
    descriptor = os.open(directory / 'window.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, 0o600)
    try:
        metadata = os.fstat(descriptor)
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1 or
                metadata.st_uid not in (0, os.geteuid()) or stat.S_IMODE(metadata.st_mode) != 0o600):
            raise ValueError('untrusted maintenance window lock')
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(descriptor)


def source_proof(directory, window_hash, reference, authorization_hash):
    attempt = read_json(directory / 'source-attempt.json')
    wanted = {'phase': 'source', 'boot': reference['boot'], 'window': window_hash, 'package': PACKAGE,
              'authorization': authorization_hash, 'automatic_retry': False}
    if not same_json(attempt, wanted):
        raise ValueError('isolated phase lacks the exact source-window attempt')
    physical = directory / 'physical' / ('handoff-' + reference['boot'] + '-v3')
    if os.path.lexists(physical / 'failure.json'):
        raise ValueError('failed source physical shutdown cannot authorize a second handoff')
    result = read_json(physical / 'result.json')
    if (result.get('boot_id') != reference['boot'] or result.get('isolated') is not False or
            result.get('IMS_quiet_proven') is not False or result.get('ordinary_data') is not False or
            result.get('state') != 'MD-off-SCP-reset-RTC-WDT-verified-before-one-reset' or
            not result.get('completed') or result['completed'][-1] != 'prepare-RTC-fastboot-marker'):
        raise ValueError('source physical shutdown and one-reset boundary were not witnessed')
    released = read_json(physical / 'physical-released.json')
    owner, registers = released['owner'], released['registers']
    if (owner['generation'] != str(reference['generation']) or owner['released_generation'] != owner['generation'] or
            any(owner[name] != '0' for name in ('stage', 'clock_enables', 'rail_enables', 'source_users', 'refcnt')) or
            any(owner[name] != 'N' for name in ('pinned', 'client_ready', 'source_pending', 'source_awake')) or
            owner['source_requests_on'] != owner['source_requests_off'] or
            registers['0x1000616c'] & 1 or registers['0x10006300'] & 5 or registers['0x10006398'] & 3 != 3 or
            registers['0x10001228'] & 0x80 != 0x80 or registers['0x10001b90'] & 0x101004 != 0x101004 or
            registers['0x10006430'] & 1 or
            any(registers[hex(base + offset)] & 1 for base in (0x10730000, 0x10740000) for offset in (0, 4))):
        raise ValueError('source owner release, MD-off or dual-SCP-reset proof is incomplete')


def isolated_gate(reference, boot, root=Path('/')):
    parent = root / 'var/lib/pecm30-ims-cold-upgrades'
    journal = read_json(parent / 'active.json')
    if journal.get('package') != PACKAGE or str(uuid.UUID(journal['transaction'])) != journal['transaction']:
        raise ValueError('isolated install does not own the paired cold deployment head')
    transaction = read_json(parent / journal['transaction'] / 'journal.json')
    if (transaction.get('package') != PACKAGE or transaction.get('phase') != 'installed-inactive' or
            transaction.get('last_diagnostic_boot') != boot or transaction['runtime'].get('source_boot') != reference['boot']):
        raise ValueError('paired installation was not completed in this masked boot')


def run(boot, bundle, window_hash, execute=False, isolated=False, authorization=None, authorization_hash=None):
    if any(name.startswith(ROUTING_PREFIXES) for name in os.environ):
        raise ValueError('foreign D-Bus or systemd routing overrides are forbidden during physical maintenance')
    _, release = verify_window(SOURCE, window_hash)
    reference = release.read_handoff(SOURCE / 'cold-package/handoff.json')
    package = release.verify_package(SOURCE / 'cold-package', PACKAGE)
    expected_bundle = package['candidate'] if isolated else reference['bundle']
    if bundle != expected_bundle or (boot == reference['boot']) == isolated:
        raise ValueError('incorrect boot or bundle for this maintenance phase')
    identity(boot, reference['kernel'])
    phase = 'isolated' if isolated else 'source'
    directory = STATE / window_hash
    if execute:
        if authorization is None or authorization_hash is None:
            raise ValueError('execution requires a new explicit window authorization')
        approval(authorization, authorization_hash, window_hash, reference)
    if isolated:
        if authorization_hash is None:
            raise ValueError('isolated preflight must identify the authorized source attempt')
        source_proof(directory, window_hash, reference, authorization_hash)
        isolated_gate(reference, boot)
    else:
        source_gate(reference)
    nv = NvPolicy(reference)
    module = controller(SOURCE, reference, bundle, nv)
    module.BASE = directory / 'physical'
    if not execute:
        return module.run(boot, bundle, execute=False, isolated=isolated)
    with window_lock(directory):
        approval(authorization, authorization_hash, window_hash, reference)
        if isolated:
            source_proof(directory, window_hash, reference, authorization_hash)
        attempt = directory / (phase + '-attempt.json')
        if os.path.lexists(attempt):
            raise FileExistsError('this maintenance phase was already attempted; no replay or third boot')
        module.run(boot, bundle, execute=False, isolated=isolated)
        durable(attempt, {'phase': phase, 'boot': boot, 'window': window_hash, 'package': PACKAGE,
                          'authorization': authorization_hash, 'automatic_retry': False})
        durable(directory / (phase + '-nv-before.json'), {'original_nv': nv.baseline, 'full_hashes_checked': True})
        return module.run(boot, bundle, execute=True, isolated=isolated)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--isolated', action='store_true')
    parser.add_argument('--expect-boot-id')
    parser.add_argument('--expect-bundle-sha256')
    parser.add_argument('--expect-window-sha256')
    parser.add_argument('--authorization', type=Path)
    parser.add_argument('--expect-authorization-sha256')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only):
        print(json.dumps({'hardware_access': False, 'reset_sent': False, 'new_authorization_required': True}))
        return
    if not arguments.expect_boot_id or not arguments.expect_bundle_sha256 or not arguments.expect_window_sha256:
        parser.error('explicit boot, phase bundle and window SHA256 required')
    if arguments.execute and (not arguments.authorization or not arguments.expect_authorization_sha256):
        parser.error('a new authorization file and its SHA256 are required')
    print(json.dumps(run(arguments.expect_boot_id, arguments.expect_bundle_sha256, arguments.expect_window_sha256,
                         arguments.execute, arguments.isolated, arguments.authorization, arguments.expect_authorization_sha256)))


if __name__ == '__main__':
    os.umask(0o077)
    main()
