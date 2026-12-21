#!/usr/bin/env python3
"""Read-only check of a normal PECM30 boot after the withdraw cold exchange."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import stat
import subprocess
import sys
import uuid


STAGE = Path('/var/lib/pecm30-ims-withdraw-a3b32c6c')
INSTALLER = '9fc1caeb0f64fc1cdd0990661028141457d328970df3def7ab5d909607b10fd4'
DELTA = 'a3b32c6cc0f88a5f5ac3e424c1e2264bcb72cab5ac4bba201a8799f8db0216d9'
SERIAL = 'PECM30TEST000001'
RELEASE = '7.3.0-00055-g3eb8974ab7f6-dirty'
VERSION = '#305 SMP PREEMPT Sun Dec 13 03:22:00 CST 2026'
NOTES = '7134d375f8ce44cde63b064f67830ee65f1635c8208f9da7d189186916efc33c'
MDOTA = Path('/var/lib/pecm30-ims-v24-maintenance-20261211/window-v1/install-pecm30-mdota.py')
MDOTA_SHA = 'c1a7fffcf01541a4411dc1d2ad64db8026190530f6bddce5bdd42ada83502b32'
MANAGER = 'org.freedesktop.ModemManager1'
MODEM = '/org/freedesktop/ModemManager1/Modem/0'
BUS = ('busctl', '--system', '--auto-start=no', '--json=short', '--timeout=8s')
BUILDS = {
    'pecm30_md_resource_owner': '4c7e71299eae8072bd0328a1996377db338e0711cd0daf259658aac3fd7df8a7',
    'pecm30_md_loader': 'e6d4e5ee9b80e54b621023009b4bc816d1e05163efd906ea0f431784438c1ae3',
    'n_gsm': 'a428b771ae477cbe441ae1f977fc73b98f72be3ba79a964d1e7f45fc40ae0924',
    'scp_pwr2': '576045c048801bc1ef1c60e30f5e1460b8e82d62d324f5b62d6db8872b4f5361',
    'pecm30_scp_logger': 'a468a37ee8513dda705ff68294d3300712559a626765fdd00ecce1a818a0d123',
    'pecm30_scp_sensor_event': 'a966bf9e8e7686ef1ce895cc0fd6eb6917bdfe4a8f0327c270194f4b79190420',
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def command(*args):
    return subprocess.check_output(args, text=True, timeout=12).strip()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identity(boot, masked, root=Path('/')):
    tokens = (root / 'proc/cmdline').read_text().split()
    require([token.split('=', 1)[1] for token in tokens if token.startswith(
        ('androidboot.serialno=', 'oplusboot.serialno='))] == [SERIAL], 'wrong or ambiguous serial')
    require(all(str(uuid.UUID(value)) == value for value in (boot, masked)) and boot != masked and
            (root / 'proc/sys/kernel/random/boot_id').read_text().strip() == boot, 'wrong boot pair')
    kernel = os.uname()
    require((kernel.release, kernel.version) == (RELEASE, VERSION) and
            digest(root / 'sys/kernel/notes') == NOTES, 'expected NV-protected #305')
    require((root / 'proc/device-tree/compatible').read_bytes() == b'oppo,pecm30\0mediatek,mt6853\0', 'wrong board')
    for prefix, value in [('root=', 'PARTLABEL=linux'), ('init=', '/sbin/init'), ('systemd.unit=', 'graphical.target'),
                          ('pecm30.radio=', '1')]:
        require([item for item in tokens if item.startswith(prefix)] == [prefix + value], 'unexpected normal boot policy')
    require(sorted(token for token in tokens if token.startswith(('systemd.mask=', 'systemd.unmask=', 'rdinit='))) ==
            ['systemd.mask=serial-getty@ttyGS0.service', 'systemd.mask=systemd-vconsole-setup.service'], 'unexpected masks')
    paths = ['sys/module/' + name for name in ('pecm30_dpmaif', 'pecm30_md_source_probe', 'pecm30_scp_stop',
                                                'pecm30_fastboot_handoff', 'pecm30_scp_probe')]
    paths.extend(('run/netns/pecm30-ims-private', 'run/pecm30-ims-private', 'var/lib/pecm30-ims-private-' + boot))
    paths.extend('run/pecm30-' + owner + '/' + item for owner in ('ims-notification', 'ims-control', 'apn')
                 for item in ('lease', 'lease.next'))
    require(not any(os.path.lexists(root / path) for path in paths) and not list((root / 'sys/class/net').glob('ccmni*')),
            'previous attempt, active data or maintenance owner')


def pinned(path, expected):
    for component in (path, *path.parents):
        info = component.lstat()
        require(not info.st_uid and not info.st_mode & 0o022 and not stat.S_ISLNK(info.st_mode), 'unsafe tool path')
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and digest(path) == expected, 'unexpected verifier')
    return runpy.run_path(str(path))


def published(stage, masked, root=Path('/')):
    api = pinned(stage / 'pecm30-ims-park-isolated.py', INSTALLER)
    original, reference = api['archived'](stage)
    tools = api['FILES']
    require(tools.EARLY_DELTA == DELTA and api['NOTES'] == NOTES, 'wrong installer revision')
    files = tools.RsraFiles(stage / 'delta-v1', masked, refuse_transaction, root=root, early=True)
    files.verify_tree()
    require(files.manifest['source'] == original and files.manifest['source_boot'] == api['SOURCE_BOOT'] and
            files.manifest['kernel'] == RELEASE, 'incorrect source')
    require(not any(os.path.lexists(path) for path in (*files.alternates, files.state / 'receipt')) and
            tools.FILES.capture(files.head, False)['mode'] == 0o600 and tools.BUILD.read(files.head) == files.receipt,
            'unpublished or different installation')
    plan = tools.BUILD.read_json(tools.BUILD.read(files.state / 'plan.json'))
    require(plan['boot'] == masked and plan['delta'] == DELTA and set(plan['seeds']) == set(files.order) and
            set(plan['before']) == set(files.records), 'wrong exchange plan')
    expected = plan['before'].copy()
    for key, target in files.targets.items():
        backup = tools.FILES.capture(files.state / key, False)
        require(expected[target] == backup and backup['sha256'] == files.manifest['files']['rollback/' + key] and
                plan['seeds'][key]['sha256'] == files.manifest['files']['candidate/' + key], 'different exchange pair')
        expected[target] = plan['seeds'][key]
    require(files.inventory() == expected, 'installation changed since isolated exchange')
    return api, reference, files.manifest


def refuse_transaction():
    raise ValueError('normal boot cannot authorize a file transaction')


def startup(boot, devices, read):
    base = Path('/var/lib/pecm30-radio-startup/runs', boot)
    kernel = json.loads(read(base / 'kernel.json'))
    radio = kernel['kernel']
    registered = json.loads(read(base / 'registered.json'))
    require(all(row['boot_id'] == boot and row['data_enabled'] is False for row in (kernel, radio, registered)) and
            kernel['state'] == 'kernel-and-native-module-ready-not-registered' and radio['serial'] == SERIAL and
            radio['state'] == 'HS2-and-AT-verified-not-registered' and radio['boot_service_requested'] is True and
            registered['state'] == 'automatic-boot-registered-no-data' and registered['bearers'] == [] and
            registered['md_exceptions'] == 0, 'incomplete radio startup')
    saved = radio['original_nv_readonly']
    require(set(saved) == set(devices), 'missing original NV proof')
    for name, device in devices.items():
        observed = saved[name]
        number = device['rdev']
        require(observed['major_minor'] == f'{os.major(number)}:{os.minor(number)}' and
                observed['size'] == device['size'] and observed['block_readonly'] is True, 'different boot NV device')


def mdota():
    verifier = pinned(MDOTA, MDOTA_SHA)
    assets = verifier['assets']()
    verifier['verify_files'](assets)
    target = verifier['TARGET']
    mounts = json.loads(command('findmnt', '-J', '-M', str(target), '-o', 'TARGET,OPTIONS'))['filesystems']
    require(len(mounts) == 1 and mounts[0]['target'] == str(target) and
            {'ro', 'nodev', 'nosuid', 'noexec'} <= set(mounts[0]['options'].split(',')) and
            {entry.name for entry in target.iterdir()} == set(assets) and
            all((target / name).samefile(verifier['TREE'] / name) for name in assets), 'wrong MDOTA view')


def providers(root=Path('/')):
    result = {}
    for name, expected in BUILDS.items():
        base = root / 'sys/module' / name
        require(stat.S_ISDIR(base.lstat().st_mode) and (base / 'initstate').read_text().strip() == 'live' and
                digest(base / 'notes/.note.gnu.build-id') == expected, 'unexpected provider: ' + name)
        result[name] = base.stat().st_ino
    require((root / 'sys/module/pecm30_md_resource_owner/parameters/generation').read_text().strip() == '1',
            'not the first MD generation')
    loader = root / 'sys/module/pecm30_md_loader/parameters'
    health = dict(resource_generation='1', md_exceptions='0', md_src_error='0', svc_irq_fault='0', svc_pm_fault='0',
                  at_tty_tx_fault='0', fs_write_inplace='0', ccism_hs2_seen='Y', svc_irq_active='Y', speech_port='N',
                  ims_stop_enabled='Y', ims_stop_stage='0', ims_stop_error='0', rpc_lhif_requests='0')
    for key, value in health.items():
        require((loader / key).read_text().strip() == value, 'loader not ready: ' + key)
    return result


def process(name):
    fields = dict(row.split('=', 1) for row in command('systemctl', 'show', name, '-p', 'MainPID', '-p', 'NRestarts',
                  '-p', 'ActiveState').splitlines())
    pid = int(fields['MainPID'])
    require(pid > 1 and fields['ActiveState'] == 'active' and fields['NRestarts'] == '0', 'unexpected service state')
    current = Path('/proc', str(pid))
    status = dict(row.split(':', 1) for row in (current / 'status').read_text().splitlines())
    require(status['NoNewPrivs'].strip() == '1' and all(int(status[key], 16) == 0x201000 for key in
            ('CapEff', 'CapBnd', 'CapPrm')) and (current / 'ns/net').samefile('/proc/1/ns/net'), 'service boundary')
    fields = (current / 'stat').read_text().rpartition(')')[2].split()
    require(fields[0] not in ('Z', 'X') and int(fields[19]) > 0, 'inactive process')
    return pid, int(fields[19])


def ereg(boot, modules, manager, root=Path('/')):
    directory = root / 'run/pecm30-ereg'
    pid, start = manager
    binding = f"{boot}:{SERIAL}:{modules['pecm30_md_resource_owner']}:{modules['pecm30_md_loader']}:1"
    require({entry.name for entry in directory.iterdir()} == {'lease', 'lock'}, 'changing EREG lease')
    for path in (directory, directory / 'lock', directory / 'lease'):
        info = path.lstat()
        require(not info.st_uid and (info.st_mode == stat.S_IFDIR | 0o700 if path == directory else
                info.st_mode == stat.S_IFREG | 0o600 and info.st_nlink == 1), 'unsafe EREG owner')
    require((directory / 'lease').read_bytes() == f'PECM30-EREG1\n{binding}\n{pid}\n{start}\n0\n5\n'.encode(),
            'stale EREG lease')
    for descriptor in (root / 'proc' / str(pid) / 'fd').iterdir():
        try:
            if descriptor.samefile(directory / 'lock'):
                return
        except FileNotFoundError:
            continue
    raise ValueError('missing EREG lock descriptor')


def owner(service):
    def lookup(method, name):
        result = json.loads(command(*BUS, 'call', 'org.freedesktop.DBus', '/org/freedesktop/DBus',
                                    'org.freedesktop.DBus', method, 's', name))
        return result['data'][0]
    unique = lookup('GetNameOwner', service)
    require(re.fullmatch(r':\d+\.\d+', unique), 'invalid unique owner')
    return unique, lookup('GetConnectionUnixProcessID', unique)


def network():
    nm = owner('org.freedesktop.NetworkManager')
    rows = command('nmcli', '-t', '-f', 'TYPE,AUTOCONNECT', 'connection', 'show').splitlines()
    require(not any(row.startswith(('gsm:', 'cdma:')) and row not in ('gsm:no', 'cdma:no') for row in rows),
            'mobile autoconnect')
    routes = [route for family in ('-4', '-6') for route in json.loads(command('ip', '-j', family, 'route', 'show', 'default'))]
    require(routes and all(route.get('dev') == 'wlan0' for route in routes), 'unexpected default route')
    return nm


def passive(status):
    def field(record, key, kind):
        entry = record[key]
        require(entry['type'] == kind, 'wrong IMS type: ' + key)
        return entry['data']

    groups = {
        None: ('registered', 'shutdown-requested', 'voice-available', 'sms-available', 'prerequisites-pending'),
        'configuration-control': ('durable-intent', 'command-pending', 'private-interface-pending',
                                  'private-interface-rejected', 'private-network-detached', 'private-rsra-accepted',
                                  'private-eif-accepted', 'private-global-confirmed', 'private-prefix-waiting',
                                  'configuration-accepted', 'registration-recheck-scheduled'),
        'apn-preparation': ('pending', 'faulted', 'durable-intent', 'lock-uncertain'),
        'speech-audio': ('attempted', 'backend-attached'),
        'transport-observation': ('pending', 'known'),
        'configuration-observation': ('attempted', 'pending'),
        'provisioning': ('attempted', 'pending', 'command-pending'),
        'sms-policy': ('attempted', 'pending', 'command-pending'),
    }
    for group, keys in groups.items():
        record = status if group is None else field(status, group, 'a{sv}')
        for key in keys:
            require(field(record, key, 'b') is False, 'not passive: ' + key)
    control = field(status, 'configuration-control', 'a{sv}')
    require(field(control, 'mode', 's') == 'passive' and field(status, 'sms-submit-quiet', 'b') is True and
            field(field(status, 'apn-preparation', 'a{sv}'), 'prepared-mask', 'u') == 0, 'busy modem')
    for key in ('requested-services', 'active-services', 'private-interface-confirmed', 'private-interface-generation',
                'registration-rechecks', 'private-interface-mtu'):
        require(field(control, key, 'u') == 0, 'old session: ' + key)
    return field(status, 'api-generation', 't'), field(status, 'generation', 't'), field(control, 'generation', 't')


def observe(unique):
    def prop(suffix, key):
        return json.loads(command(*BUS, 'get-property', unique, MODEM, MANAGER + '.Modem' + suffix, key))['data']
    require(prop('', 'Bearers') == [] and prop('.Voice', 'Calls') == [], 'user activity')
    require(prop('.Modem3gpp', 'RegistrationState') == 1, 'not home registered')
    rat = prop('', 'AccessTechnologies')
    require(rat in (16384, 32768, 49152), 'no LTE or NR access')
    response = json.loads(command(*BUS, 'call', unique, MODEM, MANAGER + '.Modem.Pecm30.Ims', 'GetStatus'))
    return rat, passive(response['data'][0])


def snapshot(boot, masked, helper, plugin):
    identity(boot, masked)
    modules = providers()
    manager, mux = process('ModemManager'), process('pecm30-gsm-mux')
    helper['check_manager'](*manager, plugin)
    helper['driver_absent']()
    helper['nv_read_only']()
    ereg(boot, modules, manager)
    unique, pid = owner(MANAGER)
    require(manager[0] == pid, 'wrong MM bus owner')
    nm = network()
    rat, generations = observe(unique)
    require(owner(MANAGER) == (unique, pid) and owner('org.freedesktop.NetworkManager') == nm, 'changed bus owner')
    return modules, manager, mux, unique, nm, rat, generations


def check(boot, masked):
    require(sys.flags.isolated and sys.dont_write_bytecode and not os.geteuid() and
            os.environ.get('PATH') == '/usr/bin:/usr/sbin' and os.environ.get('LC_ALL') == 'C' and
            not set(os.environ).difference(('PATH', 'LC_ALL')), 'use isolated root and empty environment')
    identity(boot, masked)
    api, reference, manifest = published(STAGE, masked)
    require(boot != manifest['source_boot'], 'reused predecessor boot')
    isolated = STAGE / 'delta-v1/isolated'
    helper = pinned(isolated / 'pecm30-ims-private.py', manifest['files']['isolated/pecm30-ims-private.py'])
    plugin = manifest['files']['candidate/plugin']
    require(helper['MODULE_SHA'] == manifest['files']['isolated/pecm30-dpmaif.ko'] and
            helper['NOTES']['pecm30_md_loader'] == BUILDS['pecm30_md_loader'], 'wrong provider pairing')
    before = snapshot(boot, masked, helper, plugin)
    nv = api['MAINT'].NvPolicy(reference)
    startup(boot, nv.baseline, api['FILES'].BUILD.read)
    mdota()
    nv.check()
    require(snapshot(boot, masked, helper, plugin) == before, 'owner or access changed during verification')
    return dict(delta=DELTA, state='passive-before-transport-inspection', access=before[5],
                original_nv_verified=len(nv.baseline), ims_registered=False, registration_attempted=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--boot', required=True)
    parser.add_argument('--installed-from', required=True)
    args = parser.parse_args()
    print(json.dumps(check(args.boot, args.installed_from), sort_keys=True))
