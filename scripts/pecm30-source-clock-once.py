#!/usr/bin/env python3
"""One explicit source-clock roundtrip, with an owned-request cold recovery and no blind off/retry."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import time


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
BASE = Path('/var/lib/pecm30-creg-state-20261210/source-request-v1')
EVIDENCE = BASE / ('request-' + BOOT_ID)
RADIO = Path('/var/lib/pecm30-radio-startup')
OWNER = Path('/sys/module/pecm30_md_resource_owner')
MD = Path('/sys/module/pecm30_md_loader/parameters')
PROBE = Path('/sys/module/pecm30_md_source_probe')
RUNTIME = Path('/run/pecm30-gsm-mux')
TIMER = 'pecm30-source-clock-recovery-v1-5521'
MANIFEST_HASH = '6dc1edc866cba54a77421b3f54617b6264018d573f5df61f6c4970795fd56f97'
FACTORY = BASE.parent / 'logind-tools-v16/pecm30-logind-long-state.py'
FACTORY_HASH = '02eb43e19dc1fd0e95071cf0b3164a1ef2a227330253326d753fd5a36cb3d5a6'
ASSETS = {'pecm30-md-source-probe.ko': '9b074202dd8cf5d63895fe3a18c231383daae738e6d3a9e278efeb304e04cca3',
          'pecm30-scp-stop.ko': '5ee959d3c2198c20892f0c88e3e2d8b9336c25841c03dfb5615c6a8db4a236b2'}
SOURCE_FIELDS = ('source_status', 'source_raw_on', 'source_raw_off', 'source_raw_settle', 'source_raw_ack')
RUNTIME_HASH = '27807eee182ef03314074977854d6ee2571eff7592dc25e6a799388641d6d7c3'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name, path, expected):
    if digest(path) != expected:
        raise ValueError('frozen source-clock dependency changed: ' + str(path))
    specification = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def save(path, value):
    with path.open('x') as destination:
        destination.write(json.dumps(value, indent=2, sort_keys=True) + '\n')
        destination.flush()
        os.fsync(destination.fileno())


def verify_MD_off(registers):
    if (registers['0x1000616c'] & 1 or registers['0x10006300'] & 5 or
            registers['0x10006398'] & 3 != 3 or registers['0x10001228'] & 0x80 != 0x80 or
            registers['0x10001b90'] & 0x101004 != 0x101004):
        raise ValueError('complete MD off/protection/isolation is not established')


def verify_source_idle(registers):
    if registers['0x10006430'] & 1:
        raise ValueError('source request is still physically asserted')


def verify_SCP_reset(registers):
    if any(registers[hex(base + offset)] & 1 for base in (0x10730000, 0x10740000) for offset in (0, 4)):
        raise ValueError('both SCP cores must be held under reset')


def verify_probe(probe, owner, original):
    if (probe['execute'] != 'Y' or probe['inspected'] != 'Y' or probe['attempted'] != 'Y' or
            probe['generation'] != '2' or int(owner['source_requests_on']) != 1 or
            probe['held_get'] != '1' or int(probe['source_before']) & 1 or
            int(owner['refcnt']) != int(original['refcnt']) + 1):
        raise ValueError('this exact probe did not issue the sole owned generation-2 request')
    unchanged = ('available', 'generation', 'released_generation', 'clock_enables', 'rail_enables',
                 'source_touched', 'pinned', 'release_attempted', 'client_ready')
    if any(owner[name] != original[name] for name in unchanged):
        raise ValueError('source probe changed resource ownership or client state')
    if probe['completed'] == 'Y':
        if (probe['operation_error'] != '0' or probe['held_get'] != '1' or probe['held_final'] != '0' or
                int(probe['source_before']) & 1 or int(probe['source_held']) & 0x11 != 0x11 or
                int(probe['source_after']) & 1 or owner['source_requests_off'] != '1' or
                any(owner[name] != original[name] for name in
                    ('stage', 'last_error', 'fault_events', 'source_error', 'source_users', 'source_pending', 'source_awake'))):
            raise ValueError('successful source request/ACK/release or retained ownership is unproved')
        return 'complete'
    if (probe['completed'] != 'N' or probe['operation_error'] != '-110' or owner['last_error'] != '-110' or
            owner['source_error'] != '-110' or owner['fault_events'] != '1' or owner['stage'] != '7' or
            owner['source_pending'] != 'Y' or owner['source_awake'] != 'Y' or
            (owner['source_requests_off'], owner['source_users']) not in (('0', '0'), ('1', '1'))):
        raise ValueError('source fault differs from the explicit timeout recovery contract; retain all resources')
    return 'get-timeout' if owner['source_requests_off'] == '0' else 'put-timeout'


def verify_fault_owner(current, loaded, attached=True, probe_loaded=True):
    expected = dict(loaded)
    expected['refcnt'] = str(1 + int(attached) + int(probe_loaded))
    expected['client_ready'] = 'Y' if attached else 'N'
    if current != expected:
        raise ValueError('recorded source fault ownership changed during ordered recovery')


def verify_released(current, loaded):
    expected = {**loaded, 'released_generation': '2', 'stage': '0', 'last_error': '0',
                'clock_enables': '0', 'rail_enables': '0', 'source_touched': '0', 'pinned': 'N',
                'client_ready': 'N', 'source_awake': 'N', 'source_pending': 'N', 'source_users': '0', 'refcnt': '0'}
    expected['source_requests_off'] = current['source_requests_off']
    expected['source_error'] = current['source_error']
    if current != expected or (current['source_requests_off'], current['source_error']) not in (('1', '0'), ('0', '-110'), ('1', '-110')):
        raise ValueError('the known failed source lease was not completely and exactly released')


def verify_new_generation(current, loaded):
    expected = {**loaded, 'generation': '3', 'released_generation': '2', 'stage': '6', 'last_error': '0',
                'client_ready': 'Y', 'source_awake': 'N', 'source_pending': 'N', 'source_users': '0',
                'source_error': '0', 'source_requests_on': '0', 'source_requests_off': '0', 'refcnt': '2'}
    if current != expected:
        raise ValueError('new generation lost the preserved source-fault history or resource balance')


def hardware():
    core = load('source_clock_recovery_core', BASE.parent / 'package-v1/pecm30-md-recovery-once.py',
                'dd4583acbee3d1a3082a399e5885a1d5cb59ead93facc9e44cc2dae1d42ab029')
    radio = load('source_clock_current_radio', RADIO / 'pecm30-radio-boot.py',
                 '4a0cd9a2737c931b61bce22f361e6f79dad38f8df5c65bd989eae9d76ed3da0d')
    pm = load('source_clock_PM', Path('/var/lib/pecm30-md-voltage-sync-20261210/pm-tools-v1/pecm30-radio-pm-test.py'),
              '39790f6c6e3bfc7f124353fdd549e7644c4e454fa6fd13e0b0bcaf7100b54055')
    backend = load('source_clock_modem', BASE.parent / 'logind-tools-v16/pecm30-logind-radio-test.py',
                   'b07c1f382babc239780e975de125bf2f8ca67d3b45e10571adef02a40f7e72ab')
    pm.BOOT_ID, pm.MANIFEST_HASH, pm.RADIO_HASH = BOOT_ID, MANIFEST_HASH, digest(RADIO / 'pecm30-radio-boot.py')

    class SourceHardware(core.Hardware):
        def __init__(self):
            self.radio = radio
            if radio.identity() != BOOT_ID or digest(RADIO / 'bundle.json') != MANIFEST_HASH:
                raise ValueError('wrong source-clock target, boot or installed bundle')
            radio.verify_bundle()
            self.startup = radio.load_startup()

        def status(self):
            return {**self.owner(), **{name: self.read(OWNER / 'parameters' / name) for name in SOURCE_FIELDS}}

        def probe(self):
            if self.read(PROBE / 'initstate') != 'live':
                raise ValueError('source probe is still initializing or no longer live')
            return {path.name: self.read(path) for path in (PROBE / 'parameters').iterdir()}

        def online(self, original, loaded=None):
            reader = pm.Hardware()
            reader.guard()
            parameters = {name: self.read(MD / name) for name in original['parameters']}
            if any(parameters[name] != value for name, value in pm.EXPECTED.items()):
                raise ValueError('MD transport fault or PM transition after source operation')
            if loaded is None:
                expected = dict(original['invariants']['persistent_owner'])
                expected.pop('instance')
                expected.update(source_requests_on='1', source_requests_off='1')
                if self.owner() != expected or parameters != {**original['parameters'],
                        'at_tty_tx_sent_bytes': parameters['at_tty_tx_sent_bytes']}:
                    raise ValueError('source roundtrip altered native ownership or the PM epoch')
            else:
                verify_new_generation(self.owner(), loaded)
                if any(parameters[name] != '0' for name in pm.COUNTERS):
                    raise ValueError('new driver PM epoch is not zero')
            stats = {path.name: self.read(path) for path in Path('/sys/power/suspend_stats').iterdir()}
            if stats != original['stats'] or self.records() != original['invariants']['records']:
                raise ValueError('source operation changed actual kernel PM or original startup records')
            modem = backend.modem_snapshot(self)
            signal_value = modem['generic']['signal-quality']
            if signal_value['recent'] != 'yes' or not 0 < int(signal_value['value']) <= 100:
                raise ValueError('fresh positive native signal is not established')
            owners = {name: dict(line.split('=', 1) for line in self.command(
                ['systemctl', 'show', name, '-p', 'ActiveState', '-p', 'SubState', '-p', 'MainPID', '-p', 'NRestarts']).splitlines())
                for name in original['invariants']['owners']}
            if loaded is None:
                if owners != original['invariants']['owners'] or modem['dbus-path'] != original['modem']['dbus-path']:
                    raise ValueError('source success did not retain original native processes and modem')
            elif any(owners[name]['ActiveState'] != 'active' or owners[name]['MainPID'] == '0'
                     for name in ('ModemManager', 'pecm30-gsm-mux')):
                raise ValueError('new native processes are not active')
            return {'parameters': parameters, 'stats': stats, 'modem': modem,
                    'invariants': {'owners': owners, 'records': self.records(),
                                   'persistent_owner': {'instance': original['invariants']['persistent_owner']['instance'], **self.owner()}},
                    'source': self.status(), 'registers': self.registers()}

        def runtime(self, evidence):
            self.radio.verify_bundle()
            arguments = ['sh', str(BASE / 'pecm30-md-generation3-start'), str(RADIO / 'assets/pecm30-md-loader.ko'),
                         str(evidence / 'runtime'), '--cold-scp', str(RADIO / 'assets/pecm30-scp-probe.ko'),
                         str(RADIO / 'assets'), '--ap-owned-imu', '--scp-logger', '--scp-sensor-events']
            with (evidence / 'runtime.log').open('x') as output:
                self.startup.run_runtime(arguments, output)

        def stop_MM(self, original):
            pid = original['invariants']['owners']['ModemManager']['MainPID']
            self.command(['systemctl', 'stop', 'ModemManager'], timeout=40)
            journal = self.command(['journalctl', '-b', '_PID=' + pid, '--no-pager', '-o', 'cat'])
            (EVIDENCE / 'stopped-MM.log').write_text(journal + '\n')
            requested = journal.rfind('native EREG lease requested original mode 0 target 5')
            restored = journal.rfind('native EREG original mode 0 restored on network DLCI3')
            if requested < 0 or restored <= requested or Path('/run/pecm30-ereg/lease').exists():
                raise ValueError('native original EREG0 restoration and durable lease removal are unproved')

        def retire_marker(self):
            marker = RUNTIME / 'cold-recovery-required'
            self.radio.protected(marker)
            if digest(marker) != core.COLD_MARKER_HASH:
                raise ValueError('new generation native cold marker changed')
            retired = RUNTIME / ('retired-source-request-v1-' + BOOT_ID)
            if retired.exists():
                raise ValueError('source recovery marker retirement was already consumed')
            os.rename(marker, retired)

        def progress(self):
            return {name: int(self.read(MD / name)) for name in
                    ('at_rx_pkts', 'at_rx_bytes', 'at_tty_tx_sent_bytes', 'svc_irq_events')}

    return SourceHardware()


def validate_assets(device):
    device.radio.protected(BASE)
    pins = json.loads((BASE / 'pins.json').read_text())
    if set(pins) != {*ASSETS, 'pecm30-source-clock-once.py', 'pecm30-md-generation3-start'}:
        raise ValueError('source-clock recovery asset inventory changed')
    for name, expected in pins.items():
        device.radio.protected(BASE / name)
        if digest(BASE / name) != expected or (name in ASSETS and expected != ASSETS[name]):
            raise ValueError('reviewed source-clock recovery asset changed')
    if digest(Path(__file__).resolve()) != pins['pecm30-source-clock-once.py']:
        raise ValueError('controller is not the exact deployed source-clock candidate')
    if pins['pecm30-md-generation3-start'] != RUNTIME_HASH:
        raise ValueError('reviewed generation-3 recovery runtime changed')
    for name in ASSETS:
        if device.command(['modinfo', '-F', 'vermagic', str(BASE / name)]).split()[0] != os.uname().release:
            raise ValueError('source-clock recovery helper kernel mismatch')
    if device.command(['modinfo', '-F', 'depends', str(BASE / 'pecm30-scp-stop.ko')]):
        raise ValueError('SCP stop helper must not pin a resource client')
    if device.command(['modinfo', '-F', 'depends', str(BASE / 'pecm30-md-source-probe.ko')]) != 'pecm30-md-resource-owner':
        raise ValueError('probe must depend on the actual persistent owner')


def preflight(device):
    validate_assets(device)
    accepted = load('source_clock_before_factory', FACTORY, FACTORY_HASH)
    core, original_device, pm, reader = accepted.hardware()
    before = reader.snapshot()
    if device.owner() != original_device.owner():
        raise ValueError('independent recovery owner differs from accepted PM17 predecessor')
    device.absent('pecm30_md_source_probe', 'pecm30_scp_stop', 'pecm30_scp_probe', 'pecm30_dpmaif', 'pecm30_fastboot_handoff')
    verify_source_idle(device.registers())
    if device.read('/sys/module/n_gsm/parameters/debug') != '0' or device.read(MD / 'at_rx_dump') != '0':
        raise ValueError('another bounded trace owner exists')
    device.startup.validate_reserved_memory()
    device.startup.BROM.verify_tee()
    for partition in ('nvdata', 'protect1', 'protect2', 'nvcfg'):
        mount = Path('/mnt') / partition
        fields = device.command(['findmnt', '-n', '-o', 'SOURCE,OPTIONS', '--target', str(mount)]).split()
        if len(fields) != 2 or not Path(fields[0]).samefile(Path('/dev/disk/by-partlabel') / partition):
            raise ValueError('NV mount identity changed')
        options = set(fields[1].split(','))
        if 'ro' not in options or not options.intersection({'noload', 'norecovery'}):
            raise ValueError('NV must remain ro,noload')
    if EVIDENCE.exists() or Path('/run/systemd/system/ModemManager.service').exists():
        raise ValueError('source request was already attempted or another MM mask exists')
    before['source_transport_before'] = device.progress()
    return before


def recover(device, original, loaded, step):
    probe = device.probe()
    kind = verify_probe(probe, device.owner(), original['invariants']['persistent_owner'])
    if kind not in ('get-timeout', 'put-timeout'):
        raise ValueError('cold recovery is only for the exact owned timeout, not a successful request')
    step('mask-MM', lambda: device.command(['systemctl', 'mask', '--runtime', 'ModemManager']))
    step('stop-MM-with-native-restore', lambda: device.stop_MM(original))
    step('stop-native-mux', lambda: device.command(['systemctl', 'stop', 'pecm30-gsm-mux'], timeout=40))
    device.quiescent()
    for name in ('pecm30_scp_sensor_event', 'pecm30_scp_logger', 'n_gsm'):
        step('drain-' + name, lambda name=name: device.command(['rmmod', name]))
        device.absent(name)
    if device.read('/sys/module/pecm30_md_loader/refcnt') != '0':
        raise ValueError('MD still has external clients')
    step('detach-MD', lambda: device.command(['rmmod', 'pecm30_md_loader']))
    device.absent('pecm30_md_loader')
    verify_fault_owner(device.owner(), loaded, attached=False)
    step('power-off-MD', lambda: device.command(
        ['insmod', str(RADIO / 'assets/pecm30-md-loader.ko'), 'inspect=1', 'power_off_only=1']))
    verify_MD_off(device.registers())
    step('drop-power-off-client', lambda: device.command(['rmmod', 'pecm30_md_loader']))
    verify_fault_owner(device.owner(), loaded, attached=False)
    step('assert-dual-SCP-reset', lambda: device.command(['insmod', str(BASE / 'pecm30-scp-stop.ko'), 'prepare=1']))
    for name in ('stopped', 'cold_checked'):
        if device.read(Path('/sys/module/pecm30_scp_stop/parameters') / name) != 'Y':
            raise ValueError('SCP reset helper did not establish its cold gate')
    verify_MD_off(device.registers())
    verify_SCP_reset(device.registers())
    step('unmap-stopped-SCP', lambda: device.command(['rmmod', 'scp_pwr2']))
    step('drop-reset-helper', lambda: device.command(['rmmod', 'pecm30_scp_stop']))
    device.absent('pecm30_md_loader', 'scp_pwr2', 'pecm30_scp_stop', 'n_gsm', 'pecm30_scp_sensor_event', 'pecm30_scp_logger')
    verify_fault_owner(device.owner(), loaded, attached=False)
    verify_MD_off(device.registers())
    verify_SCP_reset(device.registers())
    save(EVIDENCE / 'cold-before-probe-detach.json', device.snapshot())
    step('drop-cold-probe-without-source-call', lambda: device.command(['rmmod', 'pecm30_md_source_probe']))
    device.absent('pecm30_md_source_probe')
    verify_fault_owner(device.owner(), loaded, attached=False, probe_loaded=False)
    if kind == 'put-timeout' and device.registers()['0x10006430'] & 1:
        raise ValueError('put was already attempted and REQ persists; retain cold resources without another off')
    step('release-generation-2-and-drain-owned-source', lambda: device.write(OWNER / 'parameters/release_generation', 2))
    verify_released(device.owner(), loaded)
    verify_MD_off(device.registers())
    verify_source_idle(device.registers())
    verify_SCP_reset(device.registers())
    save(EVIDENCE / 'released-owner.json', device.snapshot())
    step('start-generation-3-on-same-owner', lambda: device.runtime(EVIDENCE))
    verify_new_generation(device.owner(), loaded)
    if device.read(MD / 'resource_generation') != '3' or device.read(MD / 'ccism_hs2_seen') != 'Y':
        raise ValueError('generation-3 actual HS2 is unproved')
    step('retire-new-cold-marker-after-HS2', device.retire_marker)
    step('load-native-mux', lambda: device.command(['insmod', str(RADIO / 'n_gsm.ko')]))
    step('unmask-owned-MM', lambda: device.command(['systemctl', 'unmask', '--runtime', 'ModemManager']))
    step('start-native-mux', lambda: device.command(['systemctl', 'start', 'pecm30-gsm-mux'], timeout=40))
    step('start-MM', lambda: device.command(['systemctl', 'start', 'ModemManager'], timeout=40))
    deadline = time.monotonic() + 120
    while True:
        try:
            return device.online(original, loaded)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            if time.monotonic() >= deadline:
                raise TimeoutError('new generation registration not established') from error
            time.sleep(2)


def finish(device, original):
    loaded = device.owner()
    probe = device.probe()
    kind = verify_probe(probe, loaded, original['invariants']['persistent_owner'])
    save(EVIDENCE / 'probe-result.json', {'owner': loaded, 'probe': probe, 'source': device.status(), 'registers': device.registers()})
    result = {'state': 'attempted-once-no-retry', 'completed': [], 'source_outcome': kind,
              'owner_reloaded': False, 'system_rebooted': False, 'data_enabled': False,
              'SMS_sent': False, 'calls_placed': False}

    def step(name, action):
        if device.radio.identity() != BOOT_ID:
            raise ValueError('boot changed before ' + name)
        save(EVIDENCE / (name + '-attempt.json'), {'action': name, 'retry': False})
        action()
        result['completed'].append(name)

    try:
        if kind == 'complete':
            step('drop-successful-balanced-probe', lambda: device.command(['rmmod', 'pecm30_md_source_probe']))
            progress = device.progress()
            deadline = time.monotonic() + 45
            while True:
                try:
                    after = device.online(original)
                    current = device.progress()
                    if (current['at_rx_pkts'] > progress['at_rx_pkts'] and
                            current['at_tty_tx_sent_bytes'] > progress['at_tty_tx_sent_bytes']):
                        save(EVIDENCE / 'fresh-native-progress.json', {'before': progress, 'after': current,
                                                                    'commands_sent': False})
                        break
                except (OSError, ValueError, subprocess.SubprocessError):
                    if time.monotonic() >= deadline:
                        raise
                if time.monotonic() >= deadline:
                    raise TimeoutError('no new native TX/RX after the actual source-clock release')
                time.sleep(1)
            verify_source_idle(device.registers())
            result['state'] = 'real-source-REQ-ACK-release-and-original-native-owners-verified'
        else:
            after = recover(device, original, loaded, step)
            result['state'] = 'owned-source-timeout-cold-release-and-generation3-registration-verified'
        save(EVIDENCE / 'after.json', after)
        return result
    except BaseException as error:
        result.update(state='failed-no-retry-resources-retained-as-observed', error=str(error))
        raise
    finally:
        save(EVIDENCE / 'result.json', result)


def run(execute=False, recovery_only=False):
    device = hardware()
    with device.lock():
        if recovery_only:
            validate_assets(device)
            if (EVIDENCE / 'result.json').exists():
                return {'state': 'source-controller-already-terminal-no-replay'}
            device.radio.protected(EVIDENCE / 'before.json')
            if not (EVIDENCE / 'load-attempt').exists():
                return {'state': 'source-load-was-never-attempted-no-recovery-needed'}
            if (EVIDENCE / 'probe-result.json').exists():
                raise ValueError('main controller already began its terminal path; no cleanup replay')
            original = json.loads((EVIDENCE / 'before.json').read_text())
        else:
            original = preflight(device)
            if not execute:
                return {'state': 'source-request-and-ordered-recovery-preflight-passed', 'hardware_SMC_sent': False}
            EVIDENCE.mkdir(mode=0o700)
            save(EVIDENCE / 'before.json', original)
            device.command(['systemd-run', '--unit=' + TIMER, '--on-active=1260s', '--timer-property=AccuracySec=1s',
                            '/usr/bin/python', str(BASE / 'pecm30-source-clock-once.py'), '--recover-only', '--expect-boot-id', BOOT_ID])
            (EVIDENCE / 'load-attempt').touch(exist_ok=False)
            device.command(['insmod', str(BASE / 'pecm30-md-source-probe.ko'), 'execute=1', 'generation=2'])
        result = finish(device, original)
        device.command(['systemctl', 'stop', TIMER + '.timer'])
        (EVIDENCE / 'dmesg.log').write_text(device.command(['dmesg', '--color=never']) + '\n')
        return result


def verify_released_for_restart():
    device = hardware()
    validate_assets(device)
    loaded = json.loads((EVIDENCE / 'probe-result.json').read_text())['owner']
    device.radio.protected(EVIDENCE / 'released-owner.json')
    if device.owner() != json.loads((EVIDENCE / 'released-owner.json').read_text())['owner']:
        raise ValueError('sealed released-owner observation no longer matches hardware')
    verify_released(device.owner(), loaded)
    verify_MD_off(device.registers())
    verify_source_idle(device.registers())
    verify_SCP_reset(device.registers())
    device.absent('pecm30_md_loader', 'pecm30_md_source_probe', 'scp_pwr2', 'pecm30_scp_stop', 'n_gsm',
                  'pecm30_scp_probe', 'pecm30_scp_logger', 'pecm30_scp_sensor_event', 'pecm30_dpmaif')
    device.quiescent()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--execute', action='store_true')
    action.add_argument('--preflight-only', action='store_true')
    action.add_argument('--recover-only', action='store_true')
    action.add_argument('--verify-released', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not any((arguments.execute, arguments.preflight_only, arguments.recover_only, arguments.verify_released)):
        print(json.dumps({'hardware_access': False, 'hardware_SMC_sent': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the sealed PM17/generation-2 boot')
    if arguments.verify_released:
        verify_released_for_restart()
    else:
        print(json.dumps(run(arguments.execute, arguments.recover_only), indent=2, sort_keys=True))


if __name__ == '__main__':
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(InterruptedError('source controller terminated')))
    signal.signal(signal.SIGHUP, lambda *_: (_ for _ in ()).throw(InterruptedError('source controller disconnected')))
    main()
