#!/usr/bin/env python3
"""Pair the frozen cold admission client with the isolated RA driver. Never install or run it."""

import argparse
import json
import os
from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'out/pecm30-ims-ra-client-20261214'
FRESH = runpy.run_path(str(ROOT / 'scripts/build-pecm30-ims-freshra.py'))
checked, require, sha, once = (FRESH[key] for key in ('checked', 'require', 'sha', 'once'))
ENTRY = 'pecm30-ims-admission.py'
DIRECTORY = 'pecm30-ims-ra-a7585fc8-a04797e3'
CLIENT = 'c98daa0037979ac4a25a3c7a032a2fd1ae5423a4b788fdd0b090ecb5a20ef7cf'
PLUGIN = '9bc93bb4d1b1e152d05e9c9a12b1d640d89440f13ee3123182895a58d73f81b2'
TIMELINE = '76a956a677897a8d7960512bc4e2bffd10313e208d7265277c685458ec8d24b0'


def inputs():
    stage = FRESH['BASE']['WORK'] / 'stage-v1'
    source = checked(stage / ENTRY, CLIENT).decode()
    checked(stage / 'delta-v1/candidate/plugin', PLUGIN)
    checked(stage / 'delta-v1/delta.json', FRESH['PARENT'])
    files = FRESH['pair']()
    payload = {name: sha(content) for name, content in sorted(files.items())}
    for name, digest in payload.items():
        checked(FRESH['WORK'] / 'isolated' / name, digest)
    bindings = f"PEER = Path('/var/lib/{DIRECTORY}')\nHELPER = PEER / 'pecm30-ims-private.py'\n"
    bindings += f"PLUGIN = {PLUGIN!r}\nLOADER = {FRESH['LOADER']!r}\nDRIVER_NOTE = {FRESH['NOTE']!r}\n"
    bindings += 'PAYLOAD = ' + json.dumps(payload, indent=4, sort_keys=True)
    source = once(source, "HELPER = STAGE / 'delta-v1/isolated/pecm30-ims-private.py'", bindings)
    extension = (ROOT / 'scripts/pecm30-ims-ra-peer.inc').read_text()
    source = once(source, 'class ColdSession:', extension + '\n\nclass ColdSession:')
    source = once(source, "self.helper = reader['pinned'](HELPER, self.files['isolated/pecm30-ims-private.py'])",
                  'self.helper, self.peer = load_peer(reader, self.files)')
    for anchor in ('    def guard(self, listener, active=False):', "        self.reader['published'](STAGE, self.masked)"):
        source = once(source, anchor, anchor + "\n        require(peer_identity() == self.peer, 'peer replaced')")
    source = once(source, 'masked=self.masked, delta=DELTA,',
                  'masked=self.masked, delta=DELTA,\n                         peer=PAYLOAD, client=self.peer[1][1],')
    compile(source, ENTRY, 'exec')
    files[ENTRY] = source.encode()
    timeline = checked(ROOT / 'scripts/pecm30-ims-timeline.py', TIMELINE).decode()
    timeline = once(timeline, 'CLIENTS = {', f"CLIENTS = {{\n    'freshra': ({DIRECTORY!r}, {sha(files[ENTRY])!r}),")
    timeline = once(timeline, '        check_owner(window)\n        status =',
                    "        if hasattr(window, 'peer'):\n            require(client['peer_identity']() == window.peer)\n"
                    '        check_owner(window)\n        status =')
    compile(timeline, 'timeline.py', 'exec')
    return {**{DIRECTORY + '/' + name: data for name, data in files.items()}, 'timeline.py': timeline.encode()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-only', action='store_true')
    options = parser.parse_args()
    os.umask(0o077)
    files = inputs()
    if not options.verify_only:
        (WORK / DIRECTORY).mkdir(mode=0o700, parents=True)
        for name, content in files.items():
            with (WORK / name).open('xb') as output:
                output.write(content)
    require(not (WORK / DIRECTORY).is_symlink() and {path.name for path in (WORK / DIRECTORY).iterdir()} ==
            {Path(name).name for name in files if '/' in name}, 'unexpected peer package')
    for name, content in sorted(files.items()):
        checked(WORK / name, sha(content))
        print(sha(content), name, sep='  ')


if __name__ == '__main__':
    main()
