#!/usr/bin/env python3
"""One boot-bound IMS maintenance handoff using the reviewed physical shutdown path."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import uuid


BASE = Path('/var/lib/pecm30-ims-maintenance-20261211')
RADIO = Path('/var/lib/pecm30-radio-startup')
REFERENCE = Path('/var/lib/pecm30-ims-cold-package-20261211/staging-v2/handoff.json')
REFERENCE_HASH = '0f7c1c96eee9f28598b055c9e493f074bd3d9383b39360cf3a473aad13a1ff19'
DEPENDENCIES = {
    'core': ('/var/lib/pecm30-creg-state-20261210/package-v1/pecm30-md-recovery-once.py',
             'dd4583acbee3d1a3082a399e5885a1d5cb59ead93facc9e44cc2dae1d42ab029'),
    'source': ('/var/lib/pecm30-creg-state-20261210/source-request-v1/pecm30-source-clock-once.py',
               '970dffa5e7c5eeecab123d95bf2a7a88e2f537c921067f6a4ef1157234a2d38e'),
    'contract': ('/var/lib/pecm30-recovery-budget-20261210/cold-tools-v1/release-contract.py',
                 'c3f251c2d43bac1c9f3102e7fc2211aa6579e85819f78b5edb54ac72abc3f822'),
    'commit': ('/var/lib/pecm30-md-async-tx-20261210/controlled-handoff-stock-once.py',
               'd92910c875a042ef027574f81be9b52834b72ba81684ff009ebc309865a430ab'),
}
HANDOFF = Path('/var/lib/pecm30-lte-reference-20261209/pecm30-fastboot-handoff-primary-ack.ko')
HANDOFF_HASH = '419ad3f6095bc317962c300fdb1990edab2909e7de810bab9f4969475a8d37cf'
STOP = Path('/var/lib/pecm30-recovery-budget-20261210/cold-tools-v1/pecm30-scp-stop.ko')
STOP_HASH = '5ee959d3c2198c20892f0c88e3e2d8b9336c25841c03dfb5615c6a8db4a236b2'


def protected(path):
    for component in (path, *path.parents):
        metadata = component.lstat()
        if metadata.st_uid or metadata.st_mode & 0o022 or component.is_symlink():
            raise ValueError('unprotected maintenance input: ' + str(component))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name, path, expected):
    protected(path)
    if digest(path) != expected:
        raise ValueError('reviewed maintenance dependency changed: ' + str(path))
    specification = importlib.util.spec_from_file_location('ims_maintenance_' + name, path)
    module = importlib.util.module_from_spec(specification)
    exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
    return module


def identity(expected):
    serials = [item.split('=', 1)[1] for item in Path('/proc/cmdline').read_text().split()
               if item.startswith(('androidboot.serialno=', 'oplusboot.serialno='))]
    if os.geteuid() or serials != ['PECM30TEST000001'] or str(uuid.UUID(expected)) != expected or \
            Path('/proc/sys/kernel/random/boot_id').read_text().strip() != expected:
        raise ValueError('fixed target, root and explicit current boot required')


def save(path, value):
    with path.open('x') as output:
        json.dump(value, output, indent=2, sort_keys=True)
        output.write('\n')
        output.flush()
        os.fsync(output.fileno())


def prepare_normal_stop(device, previous):
    mask = Path('/run/systemd/system/ModemManager.service')
    dropin = Path('/run/systemd/system/ModemManager.service.d/98-ims-maintenance-no-kill.conf')
    configuration = '[Service]\nSendSIGKILL=no\nTimeoutStopSec=35s\n'
    if mask.is_symlink():
        failure = json.loads((previous / 'failure.json').read_text())
        if str(mask.readlink()) != '/dev/null' or failure != {
                'completed': ['maintenance-mask-MM'], 'reset_retried': False,
                'error': 'automatic SIGKILL must be disabled before the normal stop'} or \
                (previous / 'normal-MM-stop.json').exists() or dropin.read_text() != configuration:
            raise ValueError('runtime mask is not the witnessed pre-stop failure; no automatic takeover')
        mask.unlink()
    elif mask.exists():
        raise ValueError('another runtime MM override exists')
    dropin.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    if dropin.exists():
        if dropin.read_text() != configuration:
            raise ValueError('another stop policy exists')
    else:
        with dropin.open('x') as output:
            output.write(configuration)
    device.command(['systemctl', 'daemon-reload'])
    if device.command(['systemctl', 'show', 'ModemManager', '-p', 'LoadState', '--value']) != 'loaded' or \
            device.command(['systemctl', 'show', 'ModemManager', '-p', 'SendSIGKILL', '--value']) != 'no':
        raise ValueError('automatic SIGKILL must be disabled before the normal stop')


def graceful_stop(device, reference, evidence):
    pid = str(reference['MM']['pid'])
    cursor = json.loads(device.command(['journalctl', '-b', '_PID=' + pid, '-n', '1', '-o', 'json']))['__CURSOR']
    if device.command(['systemctl', 'show', 'ModemManager', '-p', 'SendSIGKILL', '--value']) != 'no':
        raise ValueError('normal stop lost its no-SIGKILL policy')
    stopped = subprocess.run(['systemctl', 'stop', 'ModemManager'], capture_output=True, text=True, timeout=45)
    journal = device.command(['journalctl', '-b', '_PID=' + pid, '--after-cursor=' + cursor, '--no-pager', '-o', 'cat'])
    save(evidence / 'normal-MM-stop.json', {'returncode': stopped.returncode, 'stdout': stopped.stdout,
                                           'stderr': stopped.stderr, 'journal': journal, 'IMS_quiet_proven': False})
    if device.command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value']) != '0' or \
            Path('/proc', pid).exists():
        raise ValueError('normal MM stop did not exit; no forced kill or hardware teardown')
    if 'native EREG original mode 0 restored on network DLCI3' not in journal or Path('/run/pecm30-ereg/lease').exists():
        raise ValueError('fresh EREG restoration not witnessed; no hardware teardown')
    device.command(['systemctl', 'daemon-reload'])
    if device.command(['systemctl', 'show', 'ModemManager', '-p', 'LoadState', '--value']) != 'masked' or \
            device.command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value']) != '0':
        raise ValueError('MM became active again or its runtime mask is ineffective')
    for name, directory in (('configuration', 'pecm30-ims-control'), ('notification', 'pecm30-ims-notification')):
        if Path('/run', directory, 'lease').read_text() != reference['intents'][name]:
            raise ValueError('faulted IMS lease changed; no implicit quiet/recovery acceptance')
    device.command(['systemctl', 'stop', 'pecm30-gsm-mux'])
    device.quiescent()


def stopped_faulted_control(device, reference, evidence, previous):
    failure = json.loads((previous / 'failure.json').read_text())
    stopped = json.loads((previous / 'normal-MM-stop.json').read_text())
    if failure != {'completed': ['prepare-normal-stop-policy', 'maintenance-mask-MM'],
                   'error': 'fresh EREG restoration not witnessed; no hardware teardown', 'reset_retried': False} or \
            stopped['returncode'] != 0 or stopped['IMS_quiet_proven'] is not False or \
            'shutdown complete' not in stopped['journal'] or 'durable intent retained' not in stopped['journal']:
        raise ValueError('this is not the witnessed graceful exit with retained faulted ownership')
    pid = str(reference['MM']['pid'])
    if device.command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value']) != '0' or Path('/proc', pid).exists():
        raise ValueError('a live MM owner remains')
    binding = reference['intents']['configuration'].splitlines()[1]
    expected_ereg = 'PECM30-EREG1\n' + binding + '\n' + pid + '\n' + str(reference['MM']['starttime']) + '\n0\n5\n'
    if Path('/run/pecm30-ereg/lease').read_text() != expected_ereg:
        raise ValueError('unknown EREG ownership differs from the archived old transaction')
    for name, directory in (('configuration', 'pecm30-ims-control'), ('notification', 'pecm30-ims-notification')):
        if Path('/run', directory, 'lease').read_text() != reference['intents'][name]:
            raise ValueError('faulted IMS ownership changed')
    save(evidence / 'retained-unknown-control.json', {'normal_exit': stopped, 'EREG': expected_ereg,
                                                    'IMS_quiet_proven': False, 'requires_physical_MD_off': True})
    device.command(['systemctl', 'daemon-reload'])
    if device.command(['systemctl', 'show', 'ModemManager', '-p', 'LoadState', '--value']) != 'masked' or \
            device.command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value']) != '0':
        raise ValueError('the stopped MM cannot be held masked')
    device.command(['systemctl', 'stop', 'pecm30-gsm-mux'])
    device.quiescent()


def isolate_lk_modem(device, source, step, evidence):
    expected = {'available': 'Y', 'generation': '0', 'released_generation': '0', 'stage': '0',
                'clock_enables': '0', 'rail_enables': '0', 'pinned': 'N', 'client_ready': 'N',
                'source_requests_on': '0', 'source_requests_off': '0', 'source_users': '0',
                'source_pending': 'N', 'source_awake': 'N', 'fault_events': '0', 'last_error': '0',
                'release_attempted': 'N', 'refcnt': '0'}

    def verify_unused_owner():
        observed = device.owner()
        if any(observed[name] != value for name, value in expected.items()):
            raise ValueError('isolated helper unexpectedly acquired a resource generation')

    step('acquire-unused-owner-providers', lambda: device.command(
        ['insmod', str(RADIO / 'assets/pecm30-md-resource-owner.ko'), 'inspect=1']))
    verify_unused_owner()
    step('power-off-LK-released-MD', lambda: device.command(
        ['insmod', str(RADIO / 'assets/pecm30-md-loader.ko'), 'inspect=1', 'power_off_only=1']))
    source.verify_MD_off(device.registers())
    step('drop-isolated-power-off-client', lambda: device.command(['rmmod', 'pecm30_md_loader']))
    verify_unused_owner()
    source.verify_MD_off(device.registers())
    source.verify_source_idle(device.registers())
    save(evidence / 'unused-owner-after-off.json', device.owner())
    step('drop-unused-owner-providers', lambda: device.command(['rmmod', 'pecm30_md_resource_owner']))
    device.absent('pecm30_md_resource_owner', 'pecm30_md_loader')


def run(expected, bundle_hash, execute=False, isolated=False, resume_after_normal_stop=False):
    identity(expected)
    protected(REFERENCE)
    if digest(REFERENCE) != REFERENCE_HASH:
        raise ValueError('archived source IMS ownership changed')
    reference = json.loads(REFERENCE.read_text())
    if os.uname().release != reference['kernel'] or (expected == reference['boot']) == isolated:
        raise ValueError('unexpected maintenance phase or kernel')
    if isolated and resume_after_normal_stop:
        raise ValueError('isolated boot cannot resume an old userspace stop')
    protected(RADIO / 'bundle.json')
    if digest(RADIO / 'bundle.json') != bundle_hash:
        raise ValueError('explicit current bundle mismatch')
    inventory = json.loads((RADIO / 'bundle.json').read_text())
    radio = load('radio', RADIO / 'pecm30-radio-boot.py', inventory['files']['pecm30-radio-boot.py'])
    modules = {name: load(name, Path(path), expected_hash) for name, (path, expected_hash) in DEPENDENCIES.items()}
    core, source, contract, commit = (modules[name] for name in ('core', 'source', 'contract', 'commit'))
    core.BOOT_ID = expected
    previous = BASE / ('handoff-' + expected)
    evidence = BASE / ('handoff-' + expected + '-v3')

    class Device(core.Hardware):
        def __init__(self):
            self.radio = radio

        def policy(self):
            identity(expected)
            radio.verify_bundle()
            radio.data_guard()
            if digest(RADIO / 'bundle.json') != bundle_hash or self.read('/sys/devices/system/cpu/online') != '0-7' or \
                    '[none]' not in self.read('/sys/power/pm_test') or self.read('/sys/class/rtc/rtc0/wakealarm') not in ('', '0'):
                raise ValueError('another software, CPU, sleep or RTC owner exists')

        def stop_control(self, phase):
            if resume_after_normal_stop:
                stopped_faulted_control(self, reference, evidence, Path(str(previous) + '-v2'))
            else:
                graceful_stop(self, reference, evidence)

        def command(self, arguments, timeout=30):
            if arguments == ['systemctl', 'mask', '--runtime', 'ModemManager']:
                arguments = [*arguments, '--no-reload']
            return super().command(arguments, timeout)

    device = Device()
    device.policy()
    if evidence.exists():
        raise FileExistsError('this boot already attempted maintenance; never replay')
    for path, expected_hash in ((HANDOFF, HANDOFF_HASH), (STOP, STOP_HASH)):
        protected(path)
        if digest(path) != expected_hash or device.command(['modinfo', '-F', 'vermagic', str(path)]).split()[0] != os.uname().release:
            raise ValueError('reviewed hardware handoff helper changed')
    device.absent('pecm30_fastboot_handoff', 'pecm30_scp_stop', 'pecm30_dpmaif', 'pecm30_scp_probe')
    if isolated:
        tokens = Path('/proc/cmdline').read_text().split()
        for unit in ('ModemManager', 'pecm30-gsm-mux', 'pecm30-radio-start', 'pecm30-radio-ready'):
            if tokens.count('systemd.mask=' + unit + '.service') != 1 or \
                    device.command(['systemctl', 'show', unit, '-p', 'MainPID', '--value']) != '0':
                raise ValueError('isolated startup mask/owner mismatch')
        device.absent(*core.MODULES)
        source.verify_source_idle(device.registers())
    else:
        if bundle_hash != reference['bundle']:
            raise ValueError('running source bundle differs from the archived handoff')
        for name, recorded in reference['module_inodes'].items():
            if Path('/sys/module', name).stat().st_ino != recorded:
                raise ValueError('source physical provider changed')
        for unit, key in (('ModemManager', 'MM'), ('pecm30-gsm-mux', 'MUX')):
            pid = str(reference[key]['pid'])
            if key == 'MM' and resume_after_normal_stop:
                if device.command(['systemctl', 'show', unit, '-p', 'MainPID', '--value']) != '0' or Path('/proc', pid).exists():
                    raise ValueError('normal MM exit is no longer current')
                continue
            if device.command(['systemctl', 'show', unit, '-p', 'MainPID', '--value']) != pid or \
                    int(Path('/proc', pid, 'stat').read_text().rpartition(')')[2].split()[19]) != int(reference[key]['starttime']):
                raise ValueError('source userspace owner changed')
        if not resume_after_normal_stop and device.command(['mmcli', '-m', '0', '--voice-list-calls']) != 'No calls were found':
            raise ValueError('active call exists')
        for name, directory in (('configuration', 'pecm30-ims-control'), ('notification', 'pecm30-ims-notification')):
            if Path('/run', directory, 'lease').read_text() != reference['intents'][name]:
                raise ValueError('source faulted IMS transaction changed')
        contract.source_balance(device.owner(), device.registers())
    marker = commit.mmap.mmap
    with open('/dev/mem', 'rb', buffering=0) as descriptor:
        with marker(descriptor.fileno(), 4096, access=commit.mmap.ACCESS_READ, offset=0x10007000) as region:
            nonrst = commit.struct.unpack_from('<I', region, 0x24)[0]
    if nonrst & 0xe:
        raise ValueError('conflicting watchdog request exists')
    if not execute:
        return {'preflight': 'passed', 'isolated': isolated, 'reset_sent': False}
    BASE.mkdir(mode=0o700, exist_ok=True)
    evidence.mkdir(mode=0o700)
    save(evidence / 'source-ownership.json', reference)
    result = {'boot_id': expected, 'completed': [], 'IMS_quiet_proven': False,
              'ordinary_data': False, 'isolated': isolated, 'state': 'attempted-once-no-retry'}

    def step(name, action):
        device.policy()
        save(evidence / (name + '-attempt.json'), {'action': name, 'retry': False})
        action()
        save(evidence / (name + '-done.json'), {'action': name})
        result['completed'].append(name)

    try:
        if not isolated:
            if not resume_after_normal_stop:
                step('prepare-normal-stop-policy', lambda: prepare_normal_stop(device, previous))
            contract.BASE, contract.EVIDENCE = STOP.parent, evidence
            contract.stop_release(source, device, step, 'maintenance')
            contract.verify_idle(device.owner(), source, device.registers())
            save(evidence / 'physical-released.json', device.snapshot())
        else:
            save(evidence / 'LK-before-off.json', device.registers())
            isolate_lk_modem(device, source, step, evidence)
        step('prepare-RTC-fastboot-marker', lambda: device.command(['insmod', str(HANDOFF), 'prepare=1']))
        parameters = Path('/sys/module/pecm30_fastboot_handoff/parameters')
        status = {name: (parameters / name).read_text().strip() for name in ('scp_stopped', 'marked', 'pdn1_before', 'pdn1_after')}
        if status['scp_stopped'] != 'Y' or status['marked'] != 'Y' or int(status['pdn1_after']) != int(status['pdn1_before']) | 0x2000:
            raise ValueError('SCP reset or RTC marker readback failed')
        source.verify_MD_off(device.registers())
        source.verify_SCP_reset(device.registers())
        source.verify_source_idle(device.registers())
        result['handoff'] = status
        commit.BOOT_ID, commit.EVIDENCE = expected, evidence
        observer = type('PhysicalOffObserver', (), {'snapshot': staticmethod(device.registers),
                                                   'verify_off': staticmethod(source.verify_MD_off)})()
        commit.commit_reset(radio, observer, nonrst, result)
        return result
    except BaseException as error:
        save(evidence / 'failure.json', {'error': str(error), 'reset_retried': False, 'completed': result['completed']})
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    parser.add_argument('--isolated', action='store_true')
    parser.add_argument('--resume-after-normal-stop', action='store_true')
    parser.add_argument('--expect-boot-id')
    parser.add_argument('--expect-bundle-sha256')
    arguments = parser.parse_args()
    if not (arguments.execute or arguments.preflight_only):
        print(json.dumps({'reset_sent': False, 'hardware_access': False}))
        return
    if not arguments.expect_boot_id or not arguments.expect_bundle_sha256:
        parser.error('explicit current boot and bundle SHA256 required')
    print(json.dumps(run(arguments.expect_boot_id, arguments.expect_bundle_sha256, arguments.execute,
                         arguments.isolated, arguments.resume_after_normal_stop)))


if __name__ == '__main__':
    os.umask(0o077)
    main()
