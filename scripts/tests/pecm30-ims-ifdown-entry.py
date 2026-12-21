#!/usr/bin/env python3
"""Check actual admission argv against the packaged helper, in a hardware-free namespace."""

import hashlib
import json
import os
from pathlib import Path
import runpy
import socket
import sys
from unittest.mock import Mock, patch


class ManagerBoundary(Exception):
    pass


def main():
    assert sys.flags.isolated and sys.dont_write_bytecode and not sys.flags.optimize
    assert os.geteuid() == 0 and socket.if_nameindex() == [(1, 'lo')]
    assert Path.cwd() == Path('/run') and not Path('/var/lib').exists()
    assert not any(Path(name).exists() for name in ('/sys', '/dev/net/tun', '/run/dbus', '/dev/gsmtty1'))
    expected = sys.argv[1]
    assert expected in ('old', 'fixed')
    boot = '17431ea3-2212-49f6-9fd7-d46eedcbdef1'
    masked = 'fe685744-16fe-4469-b18a-e1403505a358'
    client = runpy.run_path('pecm30-ims-admission.py')
    manifest = json.loads(Path('delta.json').read_bytes())
    assert hashlib.sha256(Path('delta.json').read_bytes()).hexdigest() == client['DELTA']
    source = Path('isolated/pecm30-ims-private.py')
    assert hashlib.sha256(source.read_bytes()).hexdigest() == manifest['files'][str(source)]
    helper = runpy.run_path(str(source))['main']
    identity = Mock()
    identity.read.return_value = boot
    reader = dict(STAGE=client['STAGE'], DELTA=client['DELTA'],
                  check=Mock(return_value=dict(original_nv_verified=5, registration_attempted=False,
                                               ims_registered=False, access=32768)),
                  published=Mock(return_value=(None, None, manifest)), pinned=Mock(return_value={}),
                  snapshot=Mock(return_value=({}, (84, 211), (85, 213), ':1.43', None, 32768, (), None)))
    session = client['ColdSession'](reader, boot, masked)
    assert session.argv[:3] == ['/usr/bin/python3', '-IB', str(client['HELPER'])]
    assert session.argv[-1] == manifest['files']['candidate/plugin']
    def probe(arguments, matched):
        manager = Mock(side_effect=ManagerBoundary)
        with patch.object(sys, 'argv', arguments), patch.object(helper.__globals__['NET'], 'SessionIdentity', identity), \
                patch.dict(helper.__globals__, check_manager=manager):
            try:
                helper()
            except ManagerBoundary:
                assert matched
                manager.assert_called_once_with(84, 211, arguments[-1])
                return
            except helper.__globals__['NET'].InterfaceError as error:
                assert not matched and str(error) == 'wrong boot or process'
                manager.assert_not_called()
                return
            raise AssertionError('helper crossed mocked manager boundary')
    probe(session.argv[2:], expected == 'fixed')
    probe(session.argv[2:-1] + [manifest['files']['rollback/plugin']], False)
    probe(session.argv[2:-1] + ['0' * 64], False)
    print(expected, 'candidate', 'matched' if expected == 'fixed' else 'rejected', 'rollback and foreign rejected')


if __name__ == '__main__':
    main()
