import json
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import time


assert __debug__ and os.geteuid() == 0 and os.environ['DBUS_SYSTEM_BUS_ADDRESS'] == 'unix:path=/run/isolated'
assert Path('/real/firmware/devicetree/base/compatible').read_bytes() == b'oppo,pecm30\0linux,dummy-virt\0'
assert Path('/run/readback').is_file() and not Path('/run/dbus').exists() and not Path('/dev/mem').exists()
assert os.stat('/proc/self/ns/net').st_ino != os.stat('/proc/1/ns/net').st_ino
assert all(name in ('lo', 'ccmni0') for _, name in socket.if_nameindex())
reader = runpy.run_path('/run/check.py')
client = runpy.run_path('/run/admission.py')
owner = reader['owner'](client['MANAGER'])
assert owner[1] == int(sys.argv[1])
bus = client['Bus'](owner[0])
status = bus.call('GetStatus')
epochs = reader['passive'](status)
events = []
receipts = []
recheck = Path('/run/recheck').exists()
observations = []


class ObservedBus(client['Bus']):
    def call(self, name, *args, **kwargs):
        reply = super().call(name, *args, **kwargs)
        if name == 'Start' or observations:
            assert name == ('GetStatus' if observations else 'Start')
            observations.append((reply['vops-supported']['data'], reply['configuration-control']['data']['active-services']['data']))
        return reply


def property_value(key):
    return json.loads(subprocess.check_output([*reader['BUS'], 'get-property', owner[0], client['MODEM'],
                                               client['MANAGER'] + '.Modem', key], timeout=10))['data']


access = property_value('AccessTechnologies')
assert access == (16384 if sys.argv[2] == 'volte-sms' else 32768)


def guard(listener, active=False):
    assert reader['owner'](client['MANAGER']) == owner and property_value('AccessTechnologies') == access
    if listener is not None:
        assert listener == Path('/run/pecm30-ims-private/manager').stat().st_ino
    if active:
        assert not Path('/run/released').exists()
        rows = client['events'](Path('/run/fixture-events.jsonl'))
        namespace = os.stat('/proc/self/ns/net').st_ino
        index = client['confirmed_mapping'](rows, active, namespace)
        assert index == socket.if_nametoindex('ccmni0')
        receipts.append((rows[1]['transaction'], namespace, index, active))
        if recheck:
            assert receipts[-1] == receipts[0] and active == (100, 1, True)
            if sys.argv[2] == 'vops-recovered':
                if observations[-1] == (False, 4):
                    Path('vops-recheck-support').touch()
                if observations[-1] == (True, 4):
                    Path('vops-recheck-capabilities').touch()


preview = None
if Path('/run/nr-ready').is_file():
    preview = client['Admission'](bus, access, epochs, reader['check_idle_audio'], guard, events.append).refresh_only()
    assert not events and not preview['registration_attempted'] and not preview['registered']
    assert preview['vops-supported'] and reader['passive'](bus.call('GetStatus')) == epochs
admission = client['Admission'](ObservedBus(owner[0]) if recheck else bus, access, epochs, reader['check_idle_audio'], guard, events.append)
profile = admission.inspect()
if preview:
    assert bus.call('GetStatus')['revision']['data'] == preview['revision'] + 2
    print('fresh radio query confirmed after preview', flush=True)
assert profile == client['PROFILES'][access]
print('all four passive inspections passed', flush=True)
if Path('/run/vops-order').is_file() and access == 32768:
    observed = bus.call('GetStatus')
    assert observed['vops-supported']['data'] and not observed['vops-last-indication']['data']
    assert observed['vops-query-indication-revision']['data'] == observed['vops-indication-revision']['data'] == 1
    print('VoPS query superseded earlier withdrawal', flush=True)
if sys.argv[2] == 'vops-lost':
    assert profile == 'volte-vonr-sms'
    try:
        admission.register(lambda: Path('/run/pecm30-ims-private/manager').stat().st_ino)
    except ValueError as error:
        reason = 'voice-available' if Path('/run/vops-gate').exists() else 'vops-supported'
        if recheck:
            assert str(error) in ('voice recovery sample limit reached', 'voice recovery timed out'), str(error)
            assert 2 <= len(receipts) <= client['MAX_SAMPLES'] and observations == [(False, 4)] * len(receipts)
            print('voice recovery refused after', len(receipts), 'SMS-only samples', flush=True)
        else:
            assert str(error) == 'unexpected IMS flag: ' + reason, str(error)
            assert not receipts
    else:
        raise AssertionError('contradictory voice support was accepted')
    assert events == [*client['METHODS'], 'ready', 'helper', 'start']
    assert admission.state == 'attempted'
    print('admission refused: voice support withdrawn before registration', flush=True)
    sys.exit(0)
def start_fixture():
    return admission.register(lambda: Path('/run/pecm30-ims-private/manager').stat().st_ino)


def follow_registration():
    snapshot = runpy.run_path('/run/timeline.py')['snapshot']
    deadline = time.monotonic() + 88
    checkpoints = iter(('waiting-prefix', 'prefix-confirmed-no-registration', 'registration-reported'))
    target = next(checkpoints)
    while time.monotonic() < deadline:
        current = snapshot(client, bus.call('GetStatus', deadline=deadline), epochs)
        assert not current['failure'] and not current['detached'] and not current['interface_rejected']
        if current['phase'] == target:
            print('timeline:', target, current['rechecks'], flush=True)
            if target == 'prefix-confirmed-no-registration':
                assert current['scheduled'] and current['rechecks'] == 1
            if target == 'registration-reported':
                assert current['prefix'] and current['rechecks'] == 2
                return
            target = next(checkpoints)
        time.sleep(1)
    raise AssertionError('incomplete IMS timeline: ' + target)


if Path('/run/settle').is_file():
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=1) as pool:
        progress = pool.submit(follow_registration)
        result = start_fixture()
        progress.result()
else:
    result = start_fixture()
assert result == dict(profile=profile, registered=True, prefix_confirmed=True, business_verified=False)
assert events == [*client['METHODS'], 'ready', 'helper', 'start', 'registered']
if sys.argv[2] == 'vops-recovered':
    assert len(receipts) == len(observations) and observations[0] == (False, 4) and (True, 4) in observations
    assert observations[-2:] == [(True, 5)] * 2 and all(active == 4 for supported, active in observations[:-2])
    print('voice recovery: same bearer, two complete samples', observations, flush=True)
else:
    assert len(receipts) == 2 and receipts[0] == receipts[1] and receipts[0][-1] == (100, 1, True)
print('MM and NetAgent: journal confirms same transport, generation, interface and global prefix twice', flush=True)
print('admission: same owner, four inspections, single Start and readback', profile, flush=True)
if sys.argv[2] == 'vops-probe':
    observed = bus.call('GetStatus')
    control = observed['configuration-control']['data']
    assert observed['vops-indication-revision']['data'] == 3 and observed['vops-supported']['data']
    assert control['registration-rechecks']['data'] == 1 and control['active-services']['data'] == 5
    assert not control['registration-recheck-scheduled']['data'] and not control['command-pending']['data']
    print('readback: stale query replaced after VoPS recovery', flush=True)

if Path('/run/regrant').is_file():
    retained = 1 if access == 32768 else 0
    Path('request-regrant').touch(exist_ok=False)
    for count, phase in enumerate(('pdn', 'pcscf', 'complete')):
        deadline = time.monotonic() + 4
        while True:
            assert time.monotonic() < deadline, phase
            if count < 2 and not Path(phase + '-pending').exists():
                time.sleep(0.01)
                continue
            current = bus.call('GetStatus')
            bearer = current['bearer-control']['data']
            if bearer['acknowledged']['data'] == count and current['capabilities']['data'] == 5:
                break
            time.sleep(0.01)
        assert bearer['write-pending']['data'] == (count < 2)
        assert bearer['queued']['data'] == int(count == 0)
        assert current['registered']['data']
        active = current['configuration-control']['data']['active-services']['data']
        assert active == (retained if count < 2 else 5), (phase, active)
        assert current['voice-available']['data'] == bool(active & 1)
        assert current['sms-available']['data'] == bool(active & 4)
        print('regrant:', phase, 'active', active, flush=True)
        if count < 2:
            Path(phase + '-release').touch(exist_ok=False)
    print('regrant: both replies required and service restoration verified', flush=True)

if Path('/run/vops-gate').is_file():
    for event, supported, active in [('loss', False, 4), ('return', True, 4), ('fresh', True, 5)]:
        Path('vops-' + event).touch(exist_ok=False)
        deadline = time.monotonic() + 4
        while True:
            assert time.monotonic() < deadline, event
            current = bus.call('GetStatus')
            assert current['registered']['data'] and current['sms-available']['data']
            assert current['capabilities']['data'] == 5
            if current['vops-supported']['data'] == supported and (event != 'fresh' or current['voice-available']['data']):
                break
            time.sleep(0.01)
        assert current['configuration-control']['data']['active-services']['data'] == active
        assert current['voice-available']['data'] == bool(active & 1)
        print('VoPS:', event, 'active', active, flush=True)
    print('VoPS: voice restored only after fresh capabilities', flush=True)
