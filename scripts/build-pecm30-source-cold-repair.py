#!/usr/bin/env python3
"""Seal a distinct first-generation handoff and host watcher after the actual shell-argument repair."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
BOOT = '98ca5fc6-a2ef-49a0-aa3f-12762c77bfba'
OLD = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
FIXED_HASH = 'eb7d42e129f3c1e1af2e2a2528f3f06bfc0cf01fd3074f11a38680d378705dd8'
TOOLS = '/var/lib/pecm30-source-coldboot-20261210/tools-v2'


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError('reviewed failed-prefix handoff specialization changed')
    return source.replace(before, after)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(destination=None):
    destination = destination or ROOT / 'out/pecm30-source-coldboot-20261210/tools-v2'
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination.mkdir(mode=0o700)
    context = ROOT / 'scripts/pecm30-source-cold-prefix.py'
    shutil.copyfile(context, destination / context.name)
    original_contract = ROOT / 'out/pecm30-managed-source-generation5-v1-20261210/pecm30-managed-source-once.py'
    if digest(original_contract) != '4653e22c3508e808fcd9f860de82a106363b34f7669b246706a9c634a489facd':
        raise ValueError('frozen release contract changed')
    contract = replace_once(original_contract.read_text(), 'INITIAL_GENERATION = 4\n', 'INITIAL_GENERATION = 1\n')
    contract_path = destination / 'release-contract.py'
    contract_path.write_text(contract)
    source = (ROOT / 'scripts/pecm30-source-cold-handoff.py').read_text()
    source = replace_once(source, "BOOT_ID = '" + OLD + "'\n", "BOOT_ID = '" + BOOT + "'\n")
    source = replace_once(source, '/var/lib/pecm30-source-coldboot-20261210/tools-v1', TOOLS)
    source = replace_once(source, "MANIFEST_HASH = '72a421f7e1cea6399385330cbad1a598b5793a2a4d46f69fe299e740ff492331'",
                          "MANIFEST_HASH = '" + FIXED_HASH + "'")
    source = replace_once(source, '/var/lib/pecm30-source-startup-20261210/staging-v3/pecm30-source-startup-transaction.py',
                          TOOLS + '/pecm30-source-cold-prefix.py')
    source = replace_once(source, "TRANSACTION_HASH = 'a151249a128e2c955c7240419dd66551cc86b68a0461ad650839cff8ed047117'",
                          "TRANSACTION_HASH = '" + digest(context) + "'")
    source = replace_once(source, '/var/lib/pecm30-creg-state-20261210/managed-source-generation5-v1/pecm30-managed-source-once.py',
                          TOOLS + '/release-contract.py')
    source = replace_once(source, "CONTRACT_HASH = '4653e22c3508e808fcd9f860de82a106363b34f7669b246706a9c634a489facd'",
                          "CONTRACT_HASH = '" + digest(contract_path) + "'")
    source = replace_once(source, 'if contract.INITIAL_GENERATION != 4:', 'if contract.INITIAL_GENERATION != 1:')
    source = replace_once(source, "self.read('/sys/power/suspend_stats/success') != '22'", "self.read('/sys/power/suspend_stats/success') != '0'")
    start, end = source.index('        def stop_control('), source.index('\n    device = Device()')
    source = source[:start] + ("        def records(self):\n"
        "            return {str(path): transaction.digest(path) for path in (RADIO / 'runs' / BOOT_ID / 'kernel.json',\n"
        "                RADIO / 'runs' / BOOT_ID / 'registered.json', RADIO / 'assets/runs' / BOOT_ID / 'brom.json') if path.exists()}\n\n"
        "        def stop_control(self, phase):\n"
        "            if Path('/run/pecm30-ereg/lease').exists() or self.exists(Path('/sys/module/n_gsm')):\n"
        "                raise ValueError('the rejected prefix acquired an unexpected native owner')\n"
        "            self.quiescent()\n") + source[end:]
    source = source.replace("!= '5'", "!= '1'")
    source = replace_once(source, "before['native']['PM']['svc_pm_attempts'] != '1'", "before['native']['PM']['svc_pm_attempts'] != '0'")
    source = replace_once(source, "before['native']['stats']['success'] != '22'", "before['native']['stats']['success'] != '0'")
    source = replace_once(source, "{'pecm30-source-cold-handoff.py', 'pecm30-scp-stop.ko'}",
                          "{'pecm30-source-cold-handoff.py', 'pecm30-scp-stop.ko', 'pecm30-source-cold-prefix.py', 'release-contract.py'}")
    source = replace_once(source, "if Path('/run/systemd/system/ModemManager.service').exists():",
                          "if not Path('/run/systemd/system/ModemManager.service').is_symlink():")
    source = replace_once(source, "    if device.command(['mmcli', '-m', '0', '--voice-list-calls']) != 'No calls were found':\n"
                          "        raise ValueError('active call owner exists')\n", '')
    source = source.replace('generation5', 'generation1')
    source = source.replace('generation1/PM5', 'generation1/PM0')
    (destination / 'pecm30-source-cold-handoff.py').write_text(source)
    shutil.copyfile(ROOT / 'out/pecm30-md-recovery-20261210/module/pecm30-scp-stop.ko', destination / 'pecm30-scp-stop.ko')
    pins = {path.name: digest(path) for path in destination.iterdir()}
    (destination / 'pins.json').write_text(json.dumps(pins, indent=2, sort_keys=True) + '\n')
    for path in destination.iterdir():
        path.chmod(0o600)
    host = (ROOT / 'scripts/pecm30-source-coldboot-host.py').read_text()
    host = replace_once(host, 'ROOT = Path(__file__).resolve().parents[1]', 'ROOT = Path(' + repr(str(ROOT)) + ')')
    host = host.replace(OLD, BOOT).replace('tools-v1', 'tools-v2').replace('source-coldboot-host-v1', 'source-coldboot-host-v2')
    host = host.replace('pecm30-source-cold-handoff-v1-5521', 'pecm30-source-cold-handoff-v2-98ca')
    host = host.replace('72a421f7e1cea6399385330cbad1a598b5793a2a4d46f69fe299e740ff492331', FIXED_HASH)
    (destination.parent / 'host-v2.py').write_text(host)
    compile(source, 'generation1-handoff', 'exec')
    compile(contract, 'generation1-release-contract', 'exec')
    compile(host, 'generation1-host', 'exec')
    print(json.dumps(pins, indent=2, sort_keys=True))
    return destination


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    build(parser.parse_args().output)
