#!/usr/bin/env python3
"""PECM30 #305 masked-boot exchange. Explicit LK-only power-off, never a reset."""

import argparse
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


BASE = Path(__file__).absolute().parent
KERNEL = '7.3.0-00055-g3eb8974ab7f6-dirty'
VERSION = '#305 SMP PREEMPT Sun Dec 13 03:22:00 CST 2026'
NOTES = '7134d375f8ce44cde63b064f67830ee65f1635c8208f9da7d189186916efc33c'
SOURCE_BOOT = '65074539-a982-47d8-8dd3-911ba68700f0'
SOURCE = '68190aa15c18fca7a394e2a37423b459b5da9b7dd68e2cc211394ad0bc8df5d5'
BACKUP = 'b8b17ec9a0c0e2638ceca77706e15e71a12ef446cd787dda589184f9db63a8cb'
DEPS = {
    'pecm30-ims-rsra-files.py': '95851ea01223b6ecd3bb00c7c7f9547488964ce0cd8fe47bdd53c0da8a1389dd',
    'pecm30-ims-apn-maintenance.py': '2a078faeb4bf187d1a7ab4acc8068a2cc47a93e2ad1db5b6af5974400967c941',
    'pecm30-speech-cold-guard.py': 'c0dcf1a2903925e2d853397746bff6f2ed85fa1ac03cc5f5cc99430e16bd6d99',
    'pecm30-source-clock-once.py': '970dffa5e7c5eeecab123d95bf2a7a88e2f537c921067f6a4ef1157234a2d38e',
    'pecm30-ims-maintenance-reboot.py': 'c22f250bbc6ef47784b581b40baccadd6a22eff91ed4e703ee7ce44905febb80',
    'pecm30-md-recovery-once.py': 'dd4583acbee3d1a3082a399e5885a1d5cb59ead93facc9e44cc2dae1d42ab029',
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def load(name):
    path = BASE / name
    for component in (path, *path.parents):
        info = component.lstat()
        require(info.st_uid in (0, os.geteuid()) and not info.st_mode & 0o022 and not stat.S_ISLNK(info.st_mode),
                'unsafe dependency path')
    content = path.read_bytes()
    require(path.lstat().st_nlink == 1 and hashlib.sha256(content).hexdigest() == DEPS[name], 'dependency changed')
    spec = importlib.util.spec_from_file_location('park_' + path.stem, path)
    module = importlib.util.module_from_spec(spec)
    exec(compile(content, str(path), 'exec'), module.__dict__)
    return module


FILES = load('pecm30-ims-rsra-files.py')
MAINT = load('pecm30-ims-apn-maintenance.py')
INACTIVE = load('pecm30-speech-cold-guard.py')
PHYSICAL = load('pecm30-source-clock-once.py')
WINDOW = load('pecm30-ims-maintenance-reboot.py')
CORE = load('pecm30-md-recovery-once.py')
INACTIVE.VERSION = VERSION
INACTIVE.SOURCE_BOOT = SOURCE_BOOT
OWNER = 'pecm30_md_resource_owner'
LOADER = 'pecm30_md_loader'
MODULES = ((), (OWNER,), (OWNER, LOADER), (OWNER,), ())
BUILDS = {OWNER: '4c7e71299eae8072bd0328a1996377db338e0711cd0daf259658aac3fd7df8a7',
          LOADER: 'edc7240f8ddf2b4e6593a32b83b8631b9fb8ec5067b5a005a5b4873a49f8fda4'}
ASSETS = WINDOW.RADIO / 'assets'
STEPS = (
    ('acquire-unused-owner-providers', ['insmod', str(ASSETS / 'pecm30-md-resource-owner.ko'), 'inspect=1']),
    ('power-off-LK-released-MD', ['insmod', str(ASSETS / 'pecm30-md-loader.ko'), 'inspect=1', 'power_off_only=1']),
    ('drop-isolated-power-off-client', ['rmmod', LOADER]),
    ('drop-unused-owner-providers', ['rmmod', OWNER]),
)


def identity(boot, root=Path('/'), uname=os.uname, *, phase=0):
    require(str(uuid.UUID(boot)) == boot and boot != SOURCE_BOOT, 'need a distinct masked boot')
    kernel = uname()
    require(kernel.release == KERNEL and kernel.version == VERSION, 'not the NV-protected kernel')
    require(hashlib.sha256((root / 'sys/kernel/notes').read_bytes()).hexdigest() == NOTES, 'wrong kernel build')
    require((root / 'proc/device-tree/compatible').read_bytes() == b'oppo,pecm30\0mediatek,mt6853\0', 'wrong board')
    require((root / 'proc/sys/kernel/random/boot_id').read_text().strip() == boot, 'boot changed')
    tokens = (root / 'proc/cmdline').read_text().split()
    for prefix, expected in [('root=', 'PARTLABEL=linux'), ('init=', '/sbin/init'), ('pecm30.radio=', '1'),
                             ('systemd.unit=', 'graphical.target')]:
        require([token for token in tokens if token.startswith(prefix)] == [prefix + expected], 'boot policy mismatch')
    require([token.partition('=')[2] for token in tokens if token.startswith(('androidboot.serialno=', 'oplusboot.serialno='))]
            == [INACTIVE.SERIAL], 'wrong or ambiguous device')
    require(all(tokens.count('systemd.mask=' + name) == 1 for name in (*INACTIVE.UNITS, 'user@.service')) and
            not any(token.startswith(('systemd.unmask=', 'rdinit=')) for token in tokens), 'not a masked window')
    for path in ('run/netns/pecm30-ims-private', 'run/pecm30-ims-private', 'sys/module/pecm30_dpmaif',
                 'sys/module/pecm30_md_source_probe', 'sys/module/pecm30_scp_stop',
                 'sys/module/pecm30_fastboot_handoff'):
        require(not os.path.lexists(root / path), 'prior owner or maintenance helper still present')
    for name in (OWNER, LOADER):
        path = root / 'sys/module' / name
        require(os.path.lexists(path) == (name in MODULES[phase]) and not path.is_symlink(), 'unexpected isolation helper')
    require(not list((root / 'sys/class/net').glob('ccmni*')), 'cellular interface still present')
    require(not any(list((root / 'dev').glob(pattern)) for pattern in ('ttyCCCI*', 'gsmtty*')), 'radio tty present')


def registers():
    return CORE.Hardware.registers(None)


def verify_power(values):
    PHYSICAL.verify_MD_off(values)
    PHYSICAL.verify_source_idle(values)
    PHYSICAL.verify_SCP_reset(values)


def verify_lk_on(values):
    PHYSICAL.verify_source_idle(values)
    PHYSICAL.verify_SCP_reset(values)
    require(values['0x1000616c'] & 1 and values['0x10006300'] & 5 == 5 and not values['0x10006398'] & 3 and
            not values['0x10001228'] & 0x80 and not values['0x10001b90'] & 0x101004, 'not the LK-on power state')


def archived(base):
    for name in ('source-private.json', 'nv-manifest.json'):
        require(stat.S_IMODE((base / name).lstat().st_mode) == 0o600, 'private records required')
    record = FILES.BUILD.read_json(FILES.BUILD.read(base / 'source-private.json', SOURCE))
    backup = FILES.BUILD.read_json(FILES.BUILD.read(base / 'nv-manifest.json', BACKUP))
    require(record['serial'] == backup['serial'] == INACTIVE.SERIAL and record['boot'] == SOURCE_BOOT and
            record['handoff_allowed'] is False and set(record['intents']) == {'configuration', 'notification', 'EREG'} and
            record['anchors'] == 74 and record['mapping_generation'] == 2, 'missing old transaction evidence')
    partitions = backup['partitions']
    require(set(partitions) == set(INACTIVE.NV) and all(partitions[name]['bytes'] == size and
            partitions[name]['block_ro'] == 1 for name, size in INACTIVE.NV.items()), 'incomplete NV baseline')
    return record['bundle'], {'nv_original': {name: dict(size=entry['bytes'], sha256=entry['sha256'])
                                             for name, entry in partitions.items()}}


class Boundary:
    def __init__(self, boot, guard):
        self.boot = boot
        self.guard = guard
        self.failed = False
        self.nv = None

    def inspect(self, phase, scope, verify):
        require(not self.failed, 'isolation previously lost')
        self.failed = True
        identity(self.boot, phase=phase)
        proof = scope()
        require(proof['boot'] == self.boot and proof['serial'] == INACTIVE.SERIAL and
                proof['original_nv_readonly'] is True and proof['user_managers_masked'] is True and
                proof['media_quiescent'] is True, 'cold scope not proven')
        _, baseline = archived(BASE)
        if self.nv is None:
            self.nv = MAINT.NvPolicy(baseline)
        self.nv.check()
        require(set(self.nv.baseline) == set(proof['original_nv']) == set(INACTIVE.NV) and
                all(proof['original_nv'][name]['rdev'] == item['rdev'] and
                    proof['original_nv'][name]['size'] == item['size'] and
                    proof['original_nv'][name]['block_readonly'] is True for name, item in self.nv.baseline.items()),
                'different devices in NV proofs')
        verify(registers())
        identity(self.boot, phase=phase)
        verify(registers())
        self.failed = False
        return proof

    def __call__(self):
        proof = self.inspect(0, self.guard, verify_power)
        return dict(proof, rsra_delta=FILES.EARLY_DELTA, verified_source_boot=SOURCE_BOOT, nv_hashes_checked=True,
                    isolated_install=True, previous_dma_absent=True, previous_loader_absent=True,
                    old_leases_preserved=True, physical_off_verified=True)


def original_only(files):
    require(not any(os.path.lexists(path) for path in (files.state, files.head, *files.alternates)),
            'pre-existing transaction during LK isolation')
    current = files.inventory()
    require(len(current) == 74 and all(current[name]['sha256'] == record['sha256']
            for name, record in files.records.items()), 'not the intact LHIF v1 installation')


def stage_tools(files):
    original_only(files)
    assets = files.target(str(ASSETS))
    path = assets / 'pecm30-md-stage-start.py'
    unused = files.package / 'no-cache'
    require(sys.dont_write_bytecode and sys.pycache_prefix is None and not os.path.lexists(unused), 'unsafe cache policy')
    sys.pycache_prefix = str(unused)
    try:
        return WINDOW.load('masked_stage', path, files.records[str(ASSETS / path.name)]['sha256'])
    finally:
        sys.pycache_prefix = None


def stage_release(files):
    stage = stage_tools(files)
    raw, _ = stage.preflight(files.boot, files.target(str(ASSETS)))
    return hashlib.sha256(raw).hexdigest()


def execute(arguments):
    subprocess.run(['/usr/bin/' + arguments[0], *arguments[1:]], check=True, stdin=subprocess.DEVNULL,
                   env={'PATH': '/usr/bin:/usr/sbin', 'LC_ALL': 'C'}, timeout=30)


class LkOnly:
    owner = CORE.Hardware.owner

    def registers(self):
        return registers()

    def __init__(self, files, boundary, evidence):
        self.files, self.boundary, self.evidence = files, boundary, evidence
        self.phase = 0
        self.allowed = None

    def read(self, path):
        return self.files.target(str(path)).read_text().strip()

    def absent(self, *names):
        require(all(not os.path.lexists(self.files.target('/sys/module/' + name)) for name in names),
                'isolation helper did not exit')

    def helpers(self):
        for name in MODULES[self.phase]:
            path = self.files.target('/sys/module/' + name)
            require((path / 'initstate').read_text().strip() == 'live' and
                    hashlib.sha256((path / 'notes/.note.gnu.build-id').read_bytes()).hexdigest() == BUILDS[name],
                    'unexpected isolation module build')
            expected = {LOADER} if name == OWNER and self.phase == 2 else set()
            require({entry.name for entry in (path / 'holders').iterdir()} == expected and
                    (path / 'refcnt').read_text().strip() == str(len(expected)), 'unexpected isolation client')
            if name == OWNER:
                owner = self.owner()
                require(all(value == {'available': 'Y', 'refcnt': str(len(expected))}.get(field,
                            'N' if field in ('source_awake', 'source_pending', 'client_ready', 'pinned', 'release_attempted') else '0')
                            for field, value in owner.items()), 'isolation owner not idle')
            else:
                params = dict(inspect='Y', power_off_only='Y', flight_ret='0', resource_generation='0', load_done='N',
                              release='N', service='N', service_irq='N', at_tty_active='N')
                require(all((path / 'parameters' / key).read_text().strip() == value for key, value in params.items()),
                        'not an idle power-off-only loader')

    def check(self):
        original_only(self.files)
        if not MODULES[self.phase]:
            self.boundary.inspect(self.phase, self.boundary.guard, verify_lk_on if not self.phase else verify_power)
            return
        self.helpers()
        scoped = load('pecm30-speech-cold-guard.py')
        scoped.VERSION, scoped.SOURCE_BOOT = VERSION, SOURCE_BOOT
        scoped.PROVIDERS = tuple(name for name in INACTIVE.PROVIDERS if name not in MODULES[self.phase])
        with scoped.InactiveSpeechGuard(self.files.boot) as guard:
            self.boundary.inspect(self.phase, guard, verify_lk_on if self.phase == 1 else verify_power)
        self.helpers()

    def command(self, arguments):
        require(self.allowed is not None and arguments == self.allowed, 'not the authorized LK step')
        self.allowed = None
        self.check()
        execute(arguments)
        self.phase += 1
        self.check()

    def step(self, name, action):
        require(self.phase < len(STEPS) and STEPS[self.phase][0] == name and self.allowed is None, 'wrong LK step')
        number = self.phase
        MAINT.durable(self.evidence / (name + '-attempt.json'), dict(boot=self.files.boot, step=number))
        self.allowed = STEPS[number][1]
        action()
        require(self.allowed is None and self.phase == number + 1, 'incomplete LK step')
        MAINT.durable(self.evidence / (name + '-done.json'), dict(boot=self.files.boot, step=number))

    def run(self):
        require(not os.path.lexists(self.evidence), 'LK isolation already attempted; never retry')
        self.check()
        stage = stage_release(self.files)
        self.check()
        self.evidence.mkdir(mode=0o700)
        FILES.FILES.sync_directory(self.evidence.parent)
        MAINT.durable(self.evidence / 'start.json', dict(boot=self.files.boot, stage=stage, delta=FILES.EARLY_DELTA))
        WINDOW.isolate_lk_modem(self, PHYSICAL, self.step, self.evidence)
        require(self.phase == 4, 'LK isolation incomplete')
        self.check()


def exchange(files, action, boundary, baseline):
    state = files.parent / 'park-lk-v1'
    evidence = state / files.boot
    receipt = dict(boot=files.boot, delta=FILES.EARLY_DELTA, lk_off=True)
    with MAINT.window_lock(state):
        if action == 'prepare-lk':
            lock = files.parent / 'deployment.lock'
            flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
            with os.fdopen(os.open(lock, flags, 0o600), 'r+b') as stream:
                MAINT.protected(lock, private=True)
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                named = lock.lstat()
                require(os.path.samestat(named, os.fstat(stream.fileno())) and named.st_size == 0,
                        'invalid deployment lock')
                LkOnly(files, boundary, evidence).run()
            result = dict(action=action, lk_off=True, installed=False)
        else:
            if os.path.lexists(evidence):
                require(FILES.BUILD.read_json(FILES.BUILD.read(evidence / 'complete.json')) == receipt,
                        'unresolved LK isolation attempt')
            boundary()
            if action == 'check':
                if os.path.lexists(files.state):
                    position = files.position()
                else:
                    original_only(files)
                    position = (0, False)
                result = dict(position=position, changed=False)
            else:
                result = dict(bundle=files.run(rollback=action == 'rollback'), action=action)
        boundary()
        require(MAINT.readonly_nv(baseline['nv_original'], hashes=True) == boundary.nv.baseline, 'postcheck drift')
        boundary()
        if action == 'prepare-lk':
            MAINT.durable(evidence / 'complete.json', receipt)
        return dict(result, delta=FILES.EARLY_DELTA, reset_sent=False, radio_started=False)


def operate(action, boot, requested=None):
    require(sys.flags.isolated and sys.dont_write_bytecode and os.geteuid() == 0 and
            os.environ.get('PATH') in ('/usr/bin', '/usr/bin:/usr/sbin') and
            not any(name.startswith(MAINT.ROUTING_PREFIXES) for name in os.environ), 'private root process required')
    require(action in ('check', 'prepare-lk', 'install', 'rollback') and
            (requested is None if action == 'check' else requested == FILES.EARLY_DELTA), 'explicit matching delta required')
    identity(boot)
    original, baseline = archived(BASE)
    with INACTIVE.InactiveSpeechGuard(boot) as guard:
        boundary = Boundary(boot, guard)
        files = FILES.RsraFiles(BASE / 'delta-v1', boot, boundary, early=True)
        require(files.manifest['source'] == original and files.manifest['source_boot'] == SOURCE_BOOT and
                files.manifest['kernel'] == KERNEL, 'wrong predecessor')
        files.verify_tree()
        return exchange(files, action, boundary, baseline)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('check', 'prepare-lk', 'install', 'rollback'))
    parser.add_argument('--boot', required=True)
    parser.add_argument('--delta')
    options = parser.parse_args()
    print(json.dumps(operate(options.action, options.boot, options.delta), sort_keys=True))
