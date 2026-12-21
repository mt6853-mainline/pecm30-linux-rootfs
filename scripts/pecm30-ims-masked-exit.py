#!/usr/bin/env python3
"""Exit one published #305 masked installation, never an active radio session."""

import argparse
import hashlib
import json
import mmap
import os
from pathlib import Path
import runpy
import stat
import struct
import subprocess
import sys


STAGE = Path('/var/lib/pecm30-ims-speech-1288451d')
READER = 'fcaae8c94541f02dee256379755d81cf9ed390034ebce57069d87bc3fc8f0002'
DELTA = '1288451da32575ee07ceac9b945187fe869bef168ab8a97cebbad466a37a6184'
BUNDLE = '3a6d143f6e5f49f1b25dbce52b0c333635151175d1be5a9897c14f372e36e4a3'
RADIO = '450071d9005343f9478339eafcbb2afa61891edaa2cf0bf135565da65490c6ab'
NORMAL = '12ffc76b5fc480a9c0f8e818ac4cba7e7713a5e20a2df20f413351dd1e370128'
MARKER = Path('/sys/module/pecm30_fastboot_handoff')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def tools():
    require(os.geteuid() == 0 and sys.flags.isolated and sys.dont_write_bytecode and
            os.environ.get('PATH') == '/usr/bin:/usr/sbin', 'isolated root interpreter required')
    path = STAGE / 'pecm30-ims-speech-check.py'
    for component in (path, *path.parents):
        info = component.lstat()
        require(not info.st_uid and not info.st_mode & 0o022 and not stat.S_ISLNK(info.st_mode), 'unsafe reader path')
    require(stat.S_ISREG(path.lstat().st_mode) and path.lstat().st_nlink == 1 and
            hashlib.sha256(path.read_bytes()).hexdigest() == READER, 'wrong reader')
    reader = runpy.run_path(str(path))
    api = reader['pinned'](STAGE / 'pecm30-ims-park-isolated.py', reader['INSTALLER'])
    require(reader['STAGE'] == STAGE and api['FILES'].EARLY_DELTA == reader['DELTA'] == DELTA and
            not any(key.startswith(api['MAINT'].ROUTING_PREFIXES) for key in os.environ), 'wrong scope')
    return reader, api


def dependencies(window):
    window.protected(window.HANDOFF)
    require(window.digest(window.HANDOFF) == window.HANDOFF_HASH and
            subprocess.check_output(['modinfo', '-F', 'vermagic', str(window.HANDOFF)], text=True,
                                    timeout=5).split()[0] == os.uname().release, 'wrong RTC helper')
    source, digest = window.DEPENDENCIES['commit']
    commit = window.load('commit', Path(source), digest)
    radio = window.load('radio', window.RADIO / 'pecm30-radio-boot.py', RADIO)
    return commit, radio


def watchdog():
    with open('/dev/mem', 'rb', buffering=0) as descriptor:
        with mmap.mmap(descriptor.fileno(), 4096, access=mmap.ACCESS_READ, offset=0x10007000) as page:
            value = struct.unpack_from('<I', page, 0x24)[0]
    require(not value & 0xe, 'conflicting watchdog request')
    return value


def marker_status(directory=MARKER):
    values = {key: (directory / 'parameters' / key).read_text().strip()
              for key in ('scp_stopped', 'marked', 'pdn1_before', 'pdn1_after')}
    before = int(values['pdn1_before'], 0)
    require(values['scp_stopped'] == values['marked'] == 'Y' and not before & 0x2000 and
            int(values['pdn1_after'], 0) == before | 0x2000, 'missing fresh SCP/RTC acknowledgement')
    return values


def installed(reader, boot):
    api, baseline, manifest = reader['published'](STAGE, boot)
    require(manifest['candidate'] == BUNDLE and manifest['source_boot'] != boot, 'wrong publication')
    return api, baseline


class MaskedExit:
    def __init__(self, reader, api, boot, guard, files):
        self.reader, self.api, self.boot = reader, api, boot
        self.guard, self.files = guard, files
        self.window = api['WINDOW']
        self.commit, self.radio = dependencies(self.window)
        self.evidence = files.parent / ('masked-exit-' + boot)
        self.network = reader['network']()
        self.snapshot = api['registers']

    def check(self, marked):
        self.window.identity(self.boot)
        if not marked:
            self.api['identity'](self.boot)
        require(self.radio.identity() == self.boot and self.reader['network']() == self.network and
                self.window.digest(self.window.RADIO / 'bundle.json') == BUNDLE, 'boot or owner changed')
        self.radio.verify_bundle()
        self.radio.data_guard()
        require(Path('/sys/devices/system/cpu/online').read_text().strip() == '0-7' and
                '[none]' in Path('/sys/power/pm_test').read_text() and
                Path('/sys/class/rtc/rtc0/wakealarm').read_text().strip() in ('', '0'), 'power test in progress')
        require(os.path.lexists(MARKER) == marked and not MARKER.is_symlink(), 'unexpected RTC helper')
        if marked:
            require(marker_status() == self.marker, 'RTC acknowledgement changed')
        require(not any(os.path.lexists(path) for path in ('/run/netns/pecm30-ims-private', '/run/pecm30-ims-private',
                    '/sys/module/pecm30_scp_stop', '/sys/module/pecm30_md_source_probe')) and
                not list(Path('/sys/class/net').glob('ccmni*')) and not list(Path('/dev').glob('ttyCCCI*')) and
                not list(Path('/dev').glob('gsmtty*')), 'unexpected maintenance or radio owner')
        self.guard()
        self.files.speech_quiet()
        _, baseline = installed(self.reader, self.boot)
        require(self.api['MAINT'].readonly_nv(baseline['nv_original'], hashes=True) == self.files.guard.nv.baseline,
                'NV changed')
        self.api['verify_power'](self.snapshot())

    def verify_off(self, values):
        self.api['verify_power'](values)
        self.check(True)

    def run(self, execute):
        require(not os.path.lexists(self.evidence), 'attempt already consumed')
        require(self.files.position() == (7, True), 'seven published exchanges required')
        self.check(False)
        nonrst = watchdog()
        result = dict(boot_id=self.boot, delta=DELTA, bundle=BUNDLE, normal=NORMAL, isolated=True,
                      state='preflight-passed-no-reset', ordinary_data=False)
        if not execute:
            return result
        self.evidence.mkdir(mode=0o700)
        self.api['FILES'].FILES.sync_directory(self.evidence.parent)
        result['state'] = 'attempted-once-no-retry'
        self.api['MAINT'].durable(self.evidence / 'attempt.json', result)
        self.check(False)
        require(watchdog() == nonrst and self.window.digest(self.window.HANDOFF) == self.window.HANDOFF_HASH,
                'reset prerequisites changed')
        self.api['execute'](['insmod', str(self.window.HANDOFF), 'prepare=1'])
        self.marker = marker_status()
        result['handoff'] = self.marker
        self.check(True)
        self.commit.BOOT_ID, self.commit.EVIDENCE = self.boot, self.evidence
        self.commit.commit_reset(self.radio, self, nonrst, result)
        raise RuntimeError('reset returned; never retry')


def operate(boot, normal=None):
    require(normal is None or normal == NORMAL, 'unexpected normal boot image')
    reader, api = tools()
    api['identity'](boot)
    proof = api['operate']('check', boot)
    require(proof['position'] == (7, True) and proof['delta'] == DELTA, 'unpublished installation')
    with api['INACTIVE'].InactiveSpeechGuard(boot) as guard:
        boundary = api['Boundary'](boot, guard)
        files = api['FILES'].RsraFiles(STAGE / 'delta-v1', boot, boundary, early=True)
        with api['MAINT'].window_lock(files.parent / 'park-lk-v1'), files.locked():
            return MaskedExit(reader, api, boot, guard, files).run(normal is not None)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--boot', required=True)
    parser.add_argument('--execute-for-image')
    options = parser.parse_args()
    print(json.dumps(operate(options.boot, options.execute_for_image), sort_keys=True))
