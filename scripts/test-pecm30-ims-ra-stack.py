#!/usr/bin/env python3
"""Use the new client and peer in the NIC-less ARM64 readback test, without touching old releases."""

import os
from pathlib import Path
import runpy
import subprocess
import sys


HERE = Path(__file__).resolve()
BUILD = runpy.run_path(str(HERE.with_name('build-pecm30-ims-ra-client.py')))
ROOT, WORK, checked, once, require = (BUILD[key] for key in ('ROOT', 'WORK', 'checked', 'once', 'require'))
PEER = WORK / BUILD['DIRECTORY']


def guest_list(work):
    require(work.parent == BUILD['FRESH']['BASE']['WORK'] and work.name.startswith('replay.'), 'unexpected guest')
    fixture = checked(ROOT / 'scripts/tests/pecm30-ims-stack-virtual.py',
                      '22efa1c829b200fc6e39ccd955a6eabb78bd0a5053c1b6f45ca80c356efa681d').decode()
    fixture = once(fixture, 'dma.link.received=dma.link.clock()', '''now=dma.link.clock()
                        first=now-3800000000
                        dma.link.received=first+2400000000
                        assert helper.MODULE_SHA=="a04797e346d40a383aa2866bb66a7313fbdca865915f4f7e3987b54109cfe093"
                        print('freshra: read latest age',now-dma.link.received,flush=True)''')
    with (work / 'virtual-ra.py').open('x') as output:
        output.write(fixture)
    replacements = {'/run/virtual.py': work / 'virtual-ra.py', '/run/timeline.py': WORK / 'timeline.py',
                    '/run/admission.py': PEER / BUILD['ENTRY']}
    replacements.update({'/run/scripts/' + path.name: path for path in PEER.glob('*.py') if path.name != BUILD['ENTRY']})
    for line in sys.stdin:
        parts = line.split()
        if parts and parts[0] == 'file' and parts[1] in replacements:
            parts[2] = str(replacements.pop(parts[1]))
            line = ' '.join(parts) + '\n'
        sys.stdout.write(line)
    require(not replacements, 'missing guest components')


def main():
    os.umask(0o077)
    if len(sys.argv) == 2:
        guest_list(Path(sys.argv[1]).resolve(strict=True))
        return
    subprocess.run([sys.executable, '-IB', HERE.with_name('build-pecm30-ims-ra-client.py'), '--verify-only'], check=True)
    runner = HERE.with_name('test-pecm30-ims-stack.sh')
    script = checked(runner, '6512861e38bade16d7593f8a9849cb3efde1ab98f573744a70c082e3a36874f2').decode()
    script = once(script, ' >"$work/files.list"', ' | python3 -IB scripts/test-pecm30-ims-ra-stack.py "$work" >"$work/files.list"')
    script = once(script, '    sha256sum --quiet -c disk.sha256',
                  '    sha256sum --quiet -c disk.sha256\n    grep -q "freshra: read latest age 1400000000" "$log"')
    subprocess.run(['bash', '-c', script, runner, '--settle'], cwd=ROOT, check=True, timeout=280)


if __name__ == '__main__':
    main()
