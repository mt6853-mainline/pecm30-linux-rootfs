#!/usr/bin/env python3
"""Check the cold client's listener evidence across a private network namespace switch."""

import hashlib
import json
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch


BOOT = '17431ea3-2212-49f6-9fd7-d46eedcbdef1'
TRANSACTION = '68ae6d92-3f95-4b8a-88e2-8dc24bc1cc22'
SPEECH = ('fixture',)


def isolated():
    if not (sys.flags.isolated and sys.dont_write_bytecode and not sys.flags.optimize and
            os.geteuid() == 0 and Path.cwd() == Path('/run') and socket.if_nameindex() == [(1, 'lo')] and
            os.environ.get('PECM30_MOCK') == 'listener-only' and
            not any(Path(name).exists() for name in ('/sys', '/run/dbus', '/dev/net/tun', '/dev/gsmtty1', '/dev/mem'))):
        raise RuntimeError('must run in a new hardware-free namespace')
    os.umask(0o077)


def simulate(helper):
    identity = Mock()
    identity.read.return_value = BOOT
    identity.parameter.return_value = '0'

    def serve(peer, dma):
        dma.journal('creating')
        os.unshare(os.CLONE_NEWNET)
        namespace = Path('/proc/self/ns/net').stat().st_ino
        handle = helper['HANDLE']
        handle.parent.mkdir()
        handle.symlink_to('/proc/' + str(os.getpid()) + '/ns/net')
        dma.journal('loading', netns=namespace)
        dma.journal('starting')
        dma.journal('running')
        receipt = SimpleNamespace(namespace=namespace, ifindex=3, generation=0, transport=0)
        dma.journal('ready', receipt)
        receipt.generation, receipt.transport = 1, 100
        for phase in ('applying', 'configured', 'sending', 'confirmed', 'prefix-absent'):
            dma.journal(phase, receipt, True)
        helper['reply'](peer, 'READY-FIXTURE')
        assert helper['receive'](peer) == 'END-FIXTURE'

    with patch.object(helper['NET'], 'SessionIdentity', identity), patch.dict(helper['main'].__globals__,
            check_manager=Mock(), provider=Mock(), nv_read_only=Mock(), digest=Mock(return_value=helper['MODULE_SHA']),
            serve=serve):
        helper['main']()


def inspect(helper):
    client = runpy.run_path('pecm30-ims-admission.py')
    manifest = json.loads(Path('delta.json').read_bytes())
    assert hashlib.sha256(Path('delta.json').read_bytes()).hexdigest() == client['DELTA']
    assert not list(Path('/var/lib').iterdir()) and os.getpid() > 1
    manager = os.getpid(), int(Path('/proc/self/stat').read_text().rpartition(')')[2].split()[19])
    reader = dict(STAGE=client['STAGE'], DELTA=client['DELTA'], published=Mock(return_value=(None, None, manifest)),
                  pinned=Mock(return_value=helper), check=Mock(return_value=dict(original_nv_verified=5,
                  registration_attempted=False, ims_registered=False, access=32768)),
                  snapshot=Mock(return_value=({}, manager, (85, 213), ':1.43', None, 32768, (), SPEECH)))
    window = client['ColdSession'](reader, BOOT, 'fixture-masked')
    window.argv[2] = str(Path(__file__).absolute())
    with subprocess.Popen(window.argv) as child:
        try:
            deadline = time.monotonic() + 5
            while not window.events.exists() or not window.events.read_bytes().endswith(b'\n'):
                assert child.poll() is None and time.monotonic() < deadline
                time.sleep(0.02)
            reader['command'] = Mock(return_value=f'MainPID={child.pid}\nNRestarts=0\nActiveState=active\nRestart=no')
            proof = window.listener(False)
            print('listening: process, listener inode, event writer and target agree', flush=True)
            with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
                peer.settimeout(5)
                peer.connect(str(helper['SOCKET']))
                helper['reply'](peer, f'BEGIN-PREFIX-V1 {BOOT}:fixture {TRANSACTION}')
                assert helper['receive'](peer) == 'READY-FIXTURE'
                namespace = helper['HANDLE'].stat().st_ino
                values = dict(rpc_lhif_requests='1', rpc_lhif_netif='0', rpc_lhif_queue='3', rpc_lhif_result='0',
                              ims_stop_stage='0', ims_stop_error='0', ims_only='Y', ims_slaac='Y', run='Y', faulted='N',
                              netif='0', tx_bytes='0', tx_packets='0', probe='N', ims_hold='0', last_error='0',
                              ims_binding=f'netns={namespace} ifindex=3 run=1 ready=1 txq=3 generation=1')
                session = Mock(speech_identity=SPEECH, binding=BOOT + ':fixture', transaction=TRANSACTION)
                session.parameter.side_effect = lambda module, key: values[key]
                active = (100, 1, False)
                with patch.object(helper['NET'], 'SessionIdentity', return_value=session), \
                        patch.dict(helper, provider=Mock(return_value=1000)):
                    assert window.listener(active) == proof
                    print('active: peer and original socket still match after unshare', flush=True)
                    for bad, reason in ((False, 'already used'), ((900, 1, False), 'interface differ'),
                                        ((100, 1, True), 'interface differ')):
                        try:
                            window.listener(bad)
                        except ValueError as error:
                            assert reason in str(error)
                        else:
                            raise AssertionError('invalid listener evidence accepted')
                helper['reply'](peer, 'END-FIXTURE')
            assert child.wait(timeout=4) == 0
            reader['command'].return_value = 'MainPID=0\nNRestarts=0\nActiveState=inactive\nRestart=no'
            try:
                window.listener(active)
            except ValueError as error:
                assert 'inactive' in str(error)
            else:
                raise AssertionError('dead helper accepted')
            print('rejected reuse, transport mismatch, missing prefix and exited server')
        finally:
            if child.poll() is None:
                child.terminate()


if __name__ == '__main__':
    isolated()
    source = Path('isolated/pecm30-ims-private.py')
    assert hashlib.sha256(source.read_bytes()).hexdigest() == json.loads(Path('delta.json').read_bytes())['files'][str(source)]
    package = runpy.run_path(str(source))
    if len(sys.argv) == 1:
        inspect(package)
    else:
        simulate(package)
