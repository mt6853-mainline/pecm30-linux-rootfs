#!/usr/bin/env python3
"""Build the prefix synchronization variant of the verified, independent RA client."""

import argparse
import os
from pathlib import Path
import runpy


HERE = Path(__file__).resolve()
PARENT = runpy.run_path(str(HERE.with_name('build-pecm30-ims-ra-client.py')))
checked, sha, once, require = (PARENT[key] for key in ('checked', 'sha', 'once', 'require'))
WORK = PARENT['WORK'].with_name('pecm30-ims-prefix-sync-20261214')
DIRECTORY = PARENT['DIRECTORY'] + '-sync'
ENTRY = PARENT['ENTRY']
BASE = '4186e50997eb8a97cc2a9169cea5b39642459c7d83ab77b240e67f1162858903'
TIMELINE = '8c816819a0a37b79d250d8897d341b3cfe9cf5a7730e0e0a4689dbf727c1a468'


def inputs():
    files = {}
    for name, data in PARENT['inputs']().items():
        files[name.replace(PARENT['DIRECTORY'], DIRECTORY)] = checked(PARENT['WORK'] / name, sha(data))
    entry = DIRECTORY + '/' + ENTRY
    require(sha(files[entry]) == BASE and sha(files['timeline.py']) == TIMELINE, 'wrong RA client')
    source = once(files[entry].decode(), PARENT['DIRECTORY'], DIRECTORY)
    extension = HERE.with_name('pecm30-ims-prefix-sync.inc').read_text()
    source = once(source, 'class Admission:', extension + '\n\nclass Admission:')
    anchor = "    require((owner, current, prefix) == (transport, generation, global_confirmed), 'MM and helper interface differ')"
    source = once(source, anchor, '''    if ((owner, current) == (transport, generation) and prefix and not global_confirmed and
            phases[-3:] == ['prefix-derived', 'sending', 'confirmed']):
        raise PrefixAdvanced('complete prefix after MM snapshot')
''' + anchor)
    source = once(source, '            self.guard(listener, active=sample.mapping)', '''            try:
                self.guard(listener, active=sample.mapping)
            except PrefixAdvanced:
                require(number + 2 < MAX_SAMPLES and (previous is None or
                        (previous.voice and previous.revision == sample.revision)), 'no stable prefix observation window')
                return synchronized_prefix(self, listener, status, sample, deadline)''')
    compile(source, ENTRY, 'exec')
    files[entry] = source.encode()
    timeline = once(files['timeline.py'].decode(), 'CLIENTS = {',
                    f"CLIENTS = {{\n    'sync': ({DIRECTORY!r}, {sha(files[entry])!r}),")
    compile(timeline, 'timeline.py', 'exec')
    files['timeline.py'] = timeline.encode()
    return files


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-only', action='store_true')
    options = parser.parse_args()
    files = inputs()
    if not options.verify_only:
        (WORK / DIRECTORY).mkdir(mode=0o700, parents=True)
        for name, data in files.items():
            with (WORK / name).open('xb') as output:
                output.write(data)
    require(not (WORK / DIRECTORY).is_symlink() and {path.name for path in (WORK / DIRECTORY).iterdir()} ==
            {Path(name).name for name in files if '/' in name}, 'unexpected peer files')
    for name, data in sorted(files.items()):
        checked(WORK / name, sha(data))
        print(sha(data), name, sep='  ')


if __name__ == '__main__':
    main()
