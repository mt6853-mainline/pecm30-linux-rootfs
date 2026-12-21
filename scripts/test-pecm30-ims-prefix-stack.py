#!/usr/bin/env python3
"""Advance an isolated NR prefix between the real plugin's Start reply and the helper inspection."""

import os
from pathlib import Path
import runpy
import subprocess
import sys


HERE = Path(__file__).resolve()
BUILD = runpy.run_path(str(HERE.with_name('build-pecm30-ims-prefix-sync.py')))
WORK, checked, once, require = (BUILD[key] for key in ('WORK', 'checked', 'once', 'require'))
ROOT = HERE.parents[1]


def replace_section(text, opening, closing, replacement):
    start = text.index(opening)
    end = text.index(closing, start)
    return text[:start] + replacement + text[end:]


def guest_list(work, baseline):
    require(work.parent == ROOT / 'out/pecm30-ims-settle-20261214' and work.name.startswith('replay.'), 'wrong guest')
    parent = BUILD['PARENT'] if baseline else BUILD
    peer = parent['WORK'] / parent['DIRECTORY']
    virtual = checked(ROOT / 'scripts/tests/pecm30-ims-stack-virtual.py',
                      '22efa1c829b200fc6e39ccd955a6eabb78bd0a5053c1b6f45ca80c356efa681d').decode()
    virtual = once(virtual, 'if elapsed<55:', "if not Path('/run/start-replied').is_file():")
    virtual = once(virtual, 'assert confirmed>=55', 'assert confirmed>queries[1]')
    virtual = replace_section(virtual, '                            assert len(queries)<=3', '                        response=f\'+CIREG:',
                              '''                            assert len(queries)<=2 and reporting==2 and name=='gsmtty5' and confirmed is None
                            registered=len(queries)==2
                            if registered:
                                print('prefix-sync: registered before ipadd',flush=True)
''')
    guest = checked(ROOT / 'scripts/tests/pecm30-ims-admission-guest.py',
                    '4568c0a132d93750d63556d86617bbc186fe52b4255e7b90cc58ed091eff4ec5').decode()
    guest = once(guest, "        rows = client['events'](Path('/run/fixture-events.jsonl'))", '''        if not active[2]:
            assert active == (100, 1, False)
            Path('/run/start-replied').touch(exist_ok=False)
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                current = bus.call('GetStatus', deadline=deadline)
                assert current['registered']['data']
                control = current['configuration-control']['data']
                if control['private-global-confirmed']['data'] and not control['command-pending']['data']:
                    print('prefix-sync: completed ipadd after Start snapshot', flush=True)
                    break
                time.sleep(0.1)
            else:
                raise AssertionError('missing prefix after early registration')
        rows = client['events'](Path('/run/fixture-events.jsonl'))''')
    guest = replace_section(guest, 'def follow_registration():', 'assert result == dict(profile=profile,', 'result = start_fixture()\n')
    guest = once(guest, 'len(receipts) == 2 and receipts[0] == receipts[1]',
                 'len(receipts) == 3 and receipts[0] == receipts[1] == receipts[2]')
    runner = checked(ROOT / 'scripts/tests/pecm30-ims-stack-runner',
                     '2ad32627aad1a151c020c7bcea5d3d82c4c737ea27736cbc331b698900abef20').decode()
    runner = once(runner, "control['registration-rechecks']['data']==2", "control['registration-rechecks']['data']==1")
    runner = once(runner, 'readback: late prefix without URC verified', 'prefix-sync: early registration and later prefix verified')
    targets = {'/run/admission.py': peer / parent['ENTRY'], '/run/timeline.py': parent['WORK'] / 'timeline.py'}
    targets.update({'/run/scripts/' + path.name: path for path in peer.glob('*.py') if path.name != parent['ENTRY']})
    for name, text in (('verify-admission.py', guest), ('runner', runner), ('virtual.py', virtual)):
        target = work / ('sync-' + name)
        with target.open('x') as output:
            output.write(text)
        targets['/run/' + name] = target
    for line in sys.stdin:
        fields = line.split()
        if fields and fields[0] == 'file' and fields[1] in targets:
            fields[2] = str(targets.pop(fields[1]))
            line = ' '.join(fields) + '\n'
        sys.stdout.write(line)
    require(not targets, 'missing guest files')


def main():
    os.umask(0o077)
    baseline = '--baseline' in sys.argv
    if sys.argv[1:2] == ['--guest']:
        guest_list(Path(sys.argv[2]).resolve(strict=True), baseline)
        return
    subprocess.run([sys.executable, '-IB', HERE.with_name('build-pecm30-ims-prefix-sync.py'), '--verify-only'], check=True)
    runner = HERE.with_name('test-pecm30-ims-stack.sh')
    script = checked(runner, '6512861e38bade16d7593f8a9849cb3efde1ab98f573744a70c082e3a36874f2').decode()
    args = ' --baseline' if baseline else ''
    script = once(script, ' >"$work/files.list"', f' | python3 -IB scripts/{HERE.name} --guest "$work"{args} >"$work/files.list"')
    script = once(script, 'readback: late prefix without URC verified', 'prefix-sync: early registration and later prefix verified')
    script = once(script, 'readback: final query after ipadd', 'prefix-sync: registered before ipadd')
    script = replace_section(script, "                grep -q 'readback: settled after prefix'", '            fi',
                             '''                grep -q 'prefix-sync: completed ipadd after Start snapshot' "$log"
''')
    raise SystemExit(subprocess.run(['bash', '-c', script, runner, '--settle'], cwd=ROOT, timeout=280).returncode)


if __name__ == '__main__':
    main()
