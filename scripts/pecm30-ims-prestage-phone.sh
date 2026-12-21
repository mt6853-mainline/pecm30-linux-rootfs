#!/usr/bin/env bash
set -euo pipefail
source out/pecm30-ims-lhif-live-20261213/session.sh
normal=$(cat "$logs/normal-id.txt")
receiver=scripts/pecm30-ims-prestage.py
test "$(sha256sum "$receiver" | cut -d' ' -f1)" = 1adbcc0f10136e84875f623f6397db23a4d8107bae1f953ef639317d2b1448f4
test "$(sha256sum out/pecm30-ims-park-20261213/read-only.inc | cut -d' ' -f1)" = 09662d4174653144e7dace1c4774b713be39717e156ee5b0024a02f886e69c60
test -s artifacts/pecm30-ims-park-20261213/source-private.json
python3 -IB scripts/build-pecm30-ims-smsqueue.py --verify-only
usb
bash out/pecm30-ims-park-20261213/capture.sh
program=$(base64 -w0 "$receiver")
run="ulimit -c 0; sudo -n env -i PATH=/usr/bin:/usr/sbin LC_ALL=C /usr/bin/python3 -IB -c \"\$(printf %s '$program' | base64 -d)\""
if [[ $# == 1 && $1 == --prestage ]]; then
    usb
    python3 -IB "$receiver" --pack | device "$normal" "$run --receive"
else
    test $# == 0
fi
usb
device "$normal" "$run --verify" </dev/null
device "$normal" 'ulimit -c 0; sudo -n env -i PATH=/usr/bin:/usr/sbin LC_ALL=C /usr/bin/python3 -IB -' <<'READER'
import hashlib
import os
from pathlib import Path
import runpy
import subprocess
import sys

entry = Path('/var/lib/pecm30-ims-client-b2a3438e7fa3/pecm30-ims-admission.py')
if hashlib.sha256(entry.read_bytes()).hexdigest() != 'b2a3438e7fa367ea07e4804966f54b6c8de00c6e4e27c86a5034c4356de51b30':
    raise ValueError('wrong client')
client = runpy.run_path(str(entry))
require = client['require']
reader = client['load_reader']()
stage = reader['STAGE']
installer = reader['pinned'](stage / 'pecm30-ims-park-isolated.py', reader['INSTALLER'])
original, reference = installer['archived'](stage)
boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
require(boot == installer['SOURCE_BOOT'] and len(reference['nv_original']) == 5, 'not the previous boot')
fixture = '11111111-2222-4333-8444-555555555555'
files = installer['FILES'].RsraFiles(stage / 'delta-v1', fixture, reader['refuse_transaction'], early=True)
files.verify_tree()
files.service_inputs()
before = files.inventory()
require(len(before) == 74 and files.manifest['source'] == original and all(
        before[name]['sha256'] == files.manifest['files']['rollback/' + key] for key, name in files.targets.items()),
        'wrong predecessor or rollback content')
require(not any(os.path.lexists(path) for path in (files.head, files.state, *files.alternates)), 'existing exchange')
result = subprocess.run([sys.executable, '-IB', entry, '--boot', boot, '--installed-from', fixture],
                        capture_output=True, timeout=8)
require(result.returncode == 1 and result.stderr.rstrip().endswith(b'ValueError: expected NV-protected #305'),
        'expected kernel refusal not observed')
reader['network']()
print('verified 74 source files, 7 rollback pairs and MM inputs; #304 refused; normal data autoconnect off')
READER
bash out/pecm30-ims-park-20261213/capture.sh
