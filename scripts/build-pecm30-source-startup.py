#!/usr/bin/env python3
"""Build an explicit managed-source boot delta over the actual V12 software, without changing binaries."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'out/pecm30-modemmanager-ereg-lease-20261210/staging-v12b'
BASELINE_HASH = '6dc1edc866cba54a77421b3f54617b6264018d573f5df61f6c4970795fd56f97'
ADDED = {'assets/pecm30-source-policy.py'}
CHANGED = {'assets/pecm30-md-runtime-test', 'assets/pecm30-md-stage-start.py', 'assets/pins.json', 'pecm30-radio-boot.py'}
PROFILE = {'md_source_clock_policy': 'ccif-publication-managed-v1'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError('reviewed managed startup delta changed')
    return source.replace(before, after)


def runtime_source(original):
    source = replace_once(original, 'at_tx_trace=0 at_rx_dump=0 fs_hdr_trace=1\n',
                          'at_tx_trace=0 at_rx_dump=0 fs_hdr_trace=1 md_src_lock_en=1\n')
    return replace_once(source, 'test -r "$parameters/ccism_scp_supported"\n',
                        'python3 "$scp_assets/pecm30-source-policy.py" --startup-health --expect-boot-id '
                        '"$(cat /proc/sys/kernel/random/boot_id)" > "$evidence_dir/source-startup.json"\n'
                        'test -r "$parameters/ccism_scp_supported"\n')


def stage_source(original):
    source = replace_once(original, 'BROM = load_tool("brom_evidence", "pecm30-modem-brom-probe.py")\n',
                          'BROM = load_tool("brom_evidence", "pecm30-modem-brom-probe.py")\n'
                          'SOURCE_POLICY = load_tool("managed_source_policy", "pecm30-source-policy.py")\n')
    source = replace_once(source, '         "pecm30-scp-wait.py",\n',
                          '         "pecm30-scp-wait.py", "pecm30-source-policy.py",\n')
    start, end = source.index('def resource_owner_status():\n'), source.index('def no_existing_owner():\n')
    return source[:start] + ("def resource_owner_status(phase='startup-health'):\n"
                             "    return SOURCE_POLICY.observe(phase)['owner']\n\n\n") + source[end:]


def radio_source(original):
    source = replace_once(original, "    'pecm30-md-runtime-test', 'pecm30-scp-wait.py', 'pecm30-md-stage-start.py',\n",
                          "    'pecm30-md-runtime-test', 'pecm30-scp-wait.py', 'pecm30-md-stage-start.py', 'pecm30-source-policy.py',\n")
    source = replace_once(source, "            manifest.get('scp_mapping_cleanup') != 'idempotent-mapping-unwind-v1' or\n",
                          "            manifest.get('scp_mapping_cleanup') != 'idempotent-mapping-unwind-v1' or\n"
                          "            manifest.get('md_source_clock_policy') != 'ccif-publication-managed-v1' or\n")
    source = replace_once(source, "        routes = json.loads(command(['ip', '-j', 'route', 'show', 'default']))\n",
                          "        source_owner = load_startup(base).resource_owner_status('online-idle')\n"
                          "        routes = json.loads(command(['ip', '-j', 'route', 'show', 'default']))\n")
    return replace_once(source, "                      bearers=generic['bearers'], md_exceptions=0, routes=routes)\n",
                        "                      bearers=generic['bearers'], md_exceptions=0, routes=routes,\n"
                        "                      managed_source_owner=source_owner, md_source_clock_policy='ccif-publication-managed-v1')\n")


def validate_delta(current, candidate):
    expected = json.loads(json.dumps(current))
    expected.update(PROFILE)
    if set(candidate['files']) != set(current['files']) | ADDED:
        raise ValueError('managed startup asset inventory changed unexpectedly')
    changed = {name for name in current['files'] if candidate['files'][name] != current['files'][name]}
    if changed != CHANGED:
        raise ValueError('managed startup must change only the reviewed Python/shell gates')
    expected['files'] = candidate['files']
    if expected != candidate:
        raise ValueError('managed startup cannot change binaries, installed software or unrelated policy')


def build(output):
    output = output.resolve()
    output.relative_to(ROOT / 'out')
    if output.exists():
        raise FileExistsError('managed startup output must be new')
    if digest(BASELINE / 'bundle/bundle.json') != BASELINE_HASH:
        raise ValueError('actual V12 startup predecessor changed')
    current = json.loads((BASELINE / 'bundle/bundle.json').read_text())
    for names, parent in ((current['files'], BASELINE / 'bundle'), (current['installed_files'], BASELINE / 'install')):
        for name, expected in names.items():
            if digest(parent / name.lstrip('/')) != expected:
                raise ValueError('actual V12 package asset changed: ' + name)
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    output.mkdir(mode=0o700)
    for tree in ('bundle', 'install'):
        shutil.copytree(BASELINE / tree, output / tree)
    bundle = output / 'bundle'
    transforms = {'assets/pecm30-md-runtime-test': runtime_source, 'assets/pecm30-md-stage-start.py': stage_source,
                  'pecm30-radio-boot.py': radio_source}
    for name, transform in transforms.items():
        (bundle / name).write_text(transform((BASELINE / 'bundle' / name).read_text()))
    shutil.copyfile(ROOT / 'scripts/pecm30-source-policy.py', bundle / 'assets/pecm30-source-policy.py')
    pins = json.loads((bundle / 'assets/pins.json').read_text())
    for name in (*CHANGED, *ADDED):
        if name.startswith('assets/') and name != 'assets/pins.json':
            pins[Path(name).name] = digest(bundle / name)
    (bundle / 'assets/pins.json').write_text(json.dumps(pins, indent=2, sort_keys=True) + '\n')
    candidate = json.loads(json.dumps(current))
    candidate.update(PROFILE)
    candidate['files'] = {**current['files'], **{name: digest(bundle / name) for name in CHANGED | ADDED}}
    validate_delta(current, candidate)
    (bundle / 'bundle.json').write_text(json.dumps(candidate, indent=2, sort_keys=True) + '\n')
    subprocess.run(['sh', '-n', str(bundle / 'assets/pecm30-md-runtime-test')], check=True)
    for name in ('pecm30-radio-boot.py', 'assets/pecm30-md-stage-start.py', 'assets/pecm30-source-policy.py'):
        compile((bundle / name).read_text(), name, 'exec')
    shutil.copyfile(BASELINE / 'bundle/pecm30-radio-boot.py', output / 'accepted-radio-boot.py')
    for name in ('pecm30-source-startup-transaction.py', 'upgrade-pecm30-radio-boundaries.py'):
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    (output / 'SHA256SUMS').write_text(''.join(f'{digest(path)}  {path.relative_to(output)}\n'
                                             for path in sorted(output.rglob('*')) if path.is_file()))
    for path in output.rglob('*'):
        path.chmod(0o700 if path.is_dir() else 0o600)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    arguments = parser.parse_args()
    print(build(arguments.output))
