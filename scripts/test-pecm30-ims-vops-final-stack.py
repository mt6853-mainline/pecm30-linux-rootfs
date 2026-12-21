#!/usr/bin/env python3
"""Replay a stale first recheck using the actual ARM64 plugin and a guest without network devices."""

import os
from pathlib import Path
import runpy
import subprocess
import sys


HERE = Path(__file__).resolve()
ROOT = HERE.parents[1]
BUILD = runpy.run_path(str(HERE.with_name('build-pecm30-ims-vops-final.py')))
checked, once, require = (BUILD[key] for key in ('checked', 'once', 'require'))
STAGE = BUILD['WORK'] / 'stage-v1'
PLUGIN = 'eb7d19d5da591ead7588ce87fd95e3a3845aa8639d2f294b98fac0600e12f4b9'


def guest(work):
    require(work.parent == BUILD['BASE']['WORK'] and work.name.startswith('replay.'), 'unexpected guest')
    tests = HERE.parent / 'tests'
    init = checked(tests / 'pecm30-ims-stack-init', 'ddae4d2894497c87addb3a41fb346f36476c45c51e725cb6746a7e7280ad0990').decode()
    init = once(init, '9bc93bb4d1b1e152d05e9c9a12b1d640d89440f13ee3123182895a58d73f81b2', PLUGIN)
    virtual = checked(tests / 'pecm30-ims-stack-virtual.py', '22efa1c829b200fc6e39ccd955a6eabb78bd0a5053c1b6f45ca80c356efa681d').decode()
    virtual = once(virtual, '            if readback:\n                original_slot',
                   '            if readback and not settle:\n                original_slot')
    virtual = once(virtual, "len(queries)==2 and '/64' in line", "len(queries)==1 and '/64' in line")
    virtual = once(virtual, 'assert confirmed>=55', 'assert 0<confirmed<11')
    start = virtual.index('                            registered=confirmed is not None')
    end = virtual.index("                        response=f'+CIREG:", start)
    virtual = virtual[:start] + '''                            registered=len(queries)>1
                            if len(queries)==2:
                                assert confirmed is not None and 11<queries[1]<25
                                signal_support(False,2)
                                signal_support(True,3)
                                print('final-probe: VoPS restored before first recheck reply',flush=True)
                            if len(queries)==3:
                                assert queries[1]<queries[2]<queries[1]+8
                                print('final-probe: queried after recovery',queries,flush=True)
''' + virtual[end:]
    admission = checked(tests / 'pecm30-ims-admission-guest.py', '4568c0a132d93750d63556d86617bbc186fe52b4255e7b90cc58ed091eff4ec5').decode()
    start = admission.index('def follow_registration():')
    end = admission.index('assert result == dict(profile=profile,')
    admission = admission[:start] + '''result = start_fixture()
observed = bus.call('GetStatus')
control = observed['configuration-control']['data']
assert control['registration-rechecks']['data'] == 2 and control['active-services']['data'] == 5
assert observed['vops-indication-revision']['data'] == 3 and observed['vops-supported']['data']
print('final-probe: fresh services at revision 3', flush=True)
''' + admission[end:]
    runner = checked(tests / 'pecm30-ims-stack-runner', '2ad32627aad1a151c020c7bcea5d3d82c4c737ea27736cbc331b698900abef20').decode()
    runner = once(runner, 'readback: late prefix without URC verified', 'final-probe: recheck budget verified')
    delta = STAGE / 'delta-v1'
    checked(delta / 'candidate/plugin', PLUGIN)
    targets = {'/run/admission.py': STAGE / 'pecm30-ims-admission.py', '/run/check.py': STAGE / 'pecm30-ims-speech-check.py',
               '/run/candidate/plugin': delta / 'candidate/plugin', '/run/settle': delta / 'delta.json'}
    targets.update({'/run/scripts/' + path.name: path for path in (delta / 'isolated').glob('*.py')})
    for name, content in (('/init', init), ('/run/runner', runner), ('/run/virtual.py', virtual), ('/run/verify-admission.py', admission)):
        path = work / ('final-' + Path(name).name)
        with path.open('x') as stream:
            stream.write(content)
        targets[name] = path
    for line in sys.stdin:
        fields = line.split()
        if fields and fields[0] == 'file' and fields[1] in targets:
            fields[2] = str(targets.pop(fields[1]))
            line = ' '.join(fields) + '\n'
        sys.stdout.write(line)
    require(not targets, 'incomplete guest')


def main():
    os.umask(0o077)
    if len(sys.argv) == 2:
        guest(Path(sys.argv[1]).resolve(strict=True))
        return
    subprocess.run([sys.executable, '-IB', HERE.with_name('build-pecm30-ims-vops-final.py'), '--verify-only'], check=True)
    runner = HERE.with_name('test-pecm30-ims-stack.sh')
    script = checked(runner, '6512861e38bade16d7593f8a9849cb3efde1ab98f573744a70c082e3a36874f2').decode()
    script = once(script, ' >"$work/files.list"', f' | python3 -IB scripts/{HERE.name} "$work" >"$work/files.list"')
    script = once(script, 'readback: late prefix without URC verified', 'final-probe: recheck budget verified')
    script = once(script, 'readback: final query after ipadd', 'final-probe: queried after recovery')
    start = script.index("                grep -q 'readback: settled after prefix'")
    end = script.index('            fi', start)
    script = script[:start] + '''                grep -q 'final-probe: fresh services at revision 3' "$log"
                grep -q 'final-probe: VoPS restored before first recheck reply' "$log"
''' + script[end:]
    raise SystemExit(subprocess.run(['bash', '-c', script, runner, '--settle'], cwd=ROOT, timeout=280).returncode)


if __name__ == '__main__':
    main()
