#!/usr/bin/env python3
"""Only exercise file exchanges in a private tmpfs model with synthetic ancestor inodes."""

import os
from pathlib import Path
import runpy
import sys


def main():
    os.umask(0o077)
    root = Path('/run/model')
    stage = Path('/run/stage-v1')
    assert sys.flags.isolated and os.geteuid() == 0 and os.getcwd() == '/run'
    assert os.stat('/proc/self/ns/net').st_ino != int(sys.argv[1])
    assert not any(os.path.lexists(path) for path in ('/sys', '/var/lib', '/run/dbus', '/dev/mem', '/dev/snd', '/dev/gsmtty1'))
    assert root.stat().st_dev == stage.stat().st_dev != Path('/usr').stat().st_dev
    api = runpy.run_path(str(stage / 'pecm30-ims-park-isolated.py'))
    expected = {
        (): '5c310f3305b107e9e0972e7874b9f571784f0ed7207f9e777ce10dd7da6b76a9',
        ('--ifdown',): '4003dd56e1fb3613426a6af863bb581e3a95174c686f8472cef6eca832bb9388',
        ('--cutoff',): '98fa744a683190196139002987a74476373a1aa6e35397e06ed07e943de16d78',
        ('--interlock',): '237b03aa1235e2bf5736b6d07d944c92c054f0efce06c8c552c89802af37f259',
        ('--vops-gate',): '8d71ca2c7d82ff68e2571d53e1a1113a9455301584cab2c1bfc2d07e66ad4ec6',
        ('--vops-probe',): '077cdcd4fe5a988c1b52184119088ad8b129f3a8587eb1341072c02576f164f3',
        ('--fastcall',): 'e7855200444a06a3014143241396305e2be6ad8077b53ec58283c3306aa83c41',
        ('--settle',): 'a7585fc832ac4c8ee5a05bdcbc17466229969326599ed3ba2ad0c8a208718811',
        ('--vops-final',): '0da2a1c4e7fab8e4bd37f77ce3bb7c1700ae3937d38de1d6ad26c52985c151aa',
    }[tuple(sys.argv[2:])]
    assert api['FILES'].EARLY_DELTA == expected
    boot = 'f322113e-f999-4798-8b4a-4475dbcc041d'
    prior = {}

    class Model(api['FILES'].RsraFiles):
        def verify_parent(self):
            assert self.root == root and self.package == stage / 'delta-v1'
            if not prior:
                prior.update(self.inventory())
                assert len(prior) == 74 and all(prior[name]['sha256'] == record['sha256'] for name, record in self.records.items())
            self.source_inventory = prior.copy()

    def operation(checkpoint=None):
        proof = dict(boot=boot, serial=api['INACTIVE'].SERIAL, original_nv_readonly=True, media_quiescent=True,
                     user_managers_masked=True, previous_loader_absent=True, old_leases_preserved=True,
                     rsra_delta=api['FILES'].EARLY_DELTA, verified_source_boot=api['SOURCE_BOOT'], isolated_install=True,
                     nv_hashes_checked=True, previous_dma_absent=True, physical_off_verified=True)
        return Model(stage / 'delta-v1', boot, lambda: proof, root=root, checkpoint=checkpoint, early=True)

    files = operation()
    files.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    files.parent.chmod(0o700)
    for name, attributes in files.manifest['runtime_directories'].items():
        directory = files.target(name)
        directory.mkdir(parents=True, exist_ok=True)
        if attributes['group'] == 'audio':
            lock = directory / ('route.lock' if name.startswith('/run/') else 'owner.lock')
            lock.touch()
            os.chown(directory, 0, 995)
            os.chown(lock, 0, 995)
            lock.chmod(0o640)
        directory.chmod(int(attributes['mode'], 8))
    files.verify_tree()
    files.speech_quiet()
    assert files.order == ('plugin', 'service', 'bundle')
    for index, item in enumerate(files.order, 1):
        child = os.fork()
        if not child:
            operation(lambda key: os._exit(42) if key == item else None).run()
            os._exit(1)
        assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 42
        assert operation().position() == (index, False)
        print('interrupted after', item, 'verified position', index, flush=True)
    assert operation().run() == files.manifest['candidate'] and operation().position() == (3, True)
    assert operation().run(rollback=True) == files.manifest['source']
    assert operation().inventory() == prior and operation().position() == (0, False) and not files.head.exists()
    print('tmpfs: published 3/3 then restored 74/74 original model inodes')


if __name__ == '__main__':
    main()
