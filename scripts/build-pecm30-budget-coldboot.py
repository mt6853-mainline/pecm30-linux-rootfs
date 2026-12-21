#!/usr/bin/env python3
"""Specialize the verified ordered cold release and exact-serial host watcher for the live PM8 plugin."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
BOOT_ID = '86fddef6-2174-497c-8e7f-bdc8b8f74797'
MANIFEST_HASH = '33c8a4cde642c5844d4f397070a9d3eea02d591128f49a8fc0eed124b43537d5'
PLUGIN_HASH = '8a28a6d9256195bb39d42a38bbf6babdae7bfe7ac18f446b861db93373488100'
TOOLS = '/var/lib/pecm30-recovery-budget-20261210/cold-tools-v1'
INPUTS = {'scripts/pecm30-source-cold-handoff.py': 'bdf81b749a0a35937ab1087697283dc4c5e60e36f5ff856459214ad2af29315e',
          'scripts/pecm30-source-coldboot-host.py': 'a4ea090737ffdfe13ca671862e6bd02b9a7d054821684a2c9471845f2a757d0c',
          'out/pecm30-managed-source-generation5-v1-20261210/pecm30-managed-source-once.py': '4653e22c3508e808fcd9f860de82a106363b34f7669b246706a9c634a489facd',
          'out/pecm30-md-recovery-20261210/module/pecm30-scp-stop.ko': '5ee959d3c2198c20892f0c88e3e2d8b9336c25841c03dfb5615c6a8db4a236b2'}
STOP = '''        def records(self):
            return {str(path): transaction.digest(path) for path in (RADIO / 'runs' / BOOT_ID / 'kernel.json',
                RADIO / 'runs' / BOOT_ID / 'registered.json', RADIO / 'assets/runs' / BOOT_ID / 'brom.json')}

        def stop_control(self, phase):
            pid = self.command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value'])
            if pid != '30291' or self.command(['systemctl', 'show', 'ModemManager', '-p', 'LoadState', '--value']) != 'masked':
                raise ValueError('original PM8 MM process or effective runtime mask changed')
            if not Path('/run/pecm30-ereg/lease').is_file():
                raise ValueError('the previously witnessed native EREG lease is absent')
            cursor = json.loads(self.command(['journalctl', '-b', '_PID=' + pid, '-n', '1', '-o', 'json']))['__CURSOR']
            save(EVIDENCE / 'MM-native-stop-cursor.json', {'pid': pid, 'cursor': cursor})
            self.command(['systemctl', 'stop', 'ModemManager'], timeout=40)
            journal = self.command(['journalctl', '-b', '_PID=' + pid, '--after-cursor=' + cursor, '--no-pager', '-o', 'cat'])
            (EVIDENCE / 'MM-native-stop.log').write_text(journal + '\\n')
            if ('native EREG original mode 0 restored on network DLCI3' not in journal or
                    Path('/run/pecm30-ereg/lease').exists() or
                    self.command(['systemctl', 'show', 'ModemManager', '-p', 'MainPID', '--value']) != '0'):
                raise ValueError('fresh native EREG0 restoration is unproved; no hardware teardown')
            self.command(['systemctl', 'stop', 'pecm30-gsm-mux'], timeout=40)
            self.quiescent()
'''
PROBE_EXTRA = '''
plugin=Path('/usr/lib/ModemManager/libmm-plugin-pecm30.so')
pid=result['services']['ModemManager']['MainPID']
result['budget_plugin']={'sha256':hashlib.sha256(plugin.read_bytes()).hexdigest(),'inode':plugin.stat().st_ino,
                        'MM_PID':pid,'mapped':False,'native_EREG5':False,'lease':None}
if pid!='0':
    mappings=Path('/proc',pid,'maps').read_text().splitlines()
    result['budget_plugin']['mapped']=any(line.split()[-1]==str(plugin) and int(line.split()[4])==plugin.stat().st_ino for line in mappings)
    result['budget_plugin']['MM_starttime']=Path('/proc',pid,'stat').read_text().rpartition(')')[2].split()[19]
    journal=radio.command(['journalctl','-b','_PID='+pid,'--no-pager','-o','cat'])
    result['budget_plugin']['native_EREG5']='native EREG policy readback mode 5 on network DLCI3' in journal
    helper=Path('/var/lib/pecm30-recovery-budget-20261210/deploy-v1/upgrade-pecm30-ereg-lease.py')
    radio.protected(helper)
    if hashlib.sha256(helper.read_bytes()).hexdigest()!='747f1d0dd6641fb49be72726aec7465ccac49dd2c798a93f144de203519c3fd6':
        raise ValueError('actual native lease observer changed')
    specification=importlib.util.spec_from_file_location('budget_cold_native_lease',helper)
    lease=importlib.util.module_from_spec(specification)
    specification.loader.exec_module(lease)
    lease.BOOT_ID=boot
    try:
        from types import SimpleNamespace
        result['budget_plugin']['lease']=lease.require_durable_lease(SimpleNamespace(owner=lambda:result['source']['owner']),pid)
    except (OSError,ValueError,KeyError) as error:
        result['budget_plugin']['lease_error']=str(error)
'''
VERIFY_EXTRA = '''
verify_original_ready = verify_ready


def verify_ready(record):
    verify_original_ready(record)
    plugin = record['budget_plugin']
    if (plugin['sha256'] != 'PLUGIN_HASH_VALUE' or plugin['mapped'] is not True or plugin['native_EREG5'] is not True or
            plugin['MM_PID'] != record['services']['ModemManager']['MainPID'] or not plugin['MM_starttime'] or
            plugin['lease']['MM_PID'] != plugin['MM_PID'] or plugin['lease']['original'] != 0 or
            plugin['lease']['target'] != 5 or plugin['lease']['exclusive_lock_held'] is not True):
        raise ValueError('new cold boot does not prove the actual budget plugin and native EREG lease')


'''


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace(source, before, after):
    if source.count(before) != 1:
        raise ValueError('reviewed budget cold specialization changed: ' + before[:100])
    return source.replace(before, after)


def build(destination):
    for name, expected in INPUTS.items():
        if digest(ROOT / name) != expected:
            raise ValueError('frozen actual cold-boot input changed: ' + name)
    destination.resolve().relative_to(ROOT / 'out')
    destination.mkdir(mode=0o700)
    context = ROOT / 'scripts/pecm30-budget-cold-context.py'
    shutil.copyfile(context, destination / context.name)
    contract = replace((ROOT / 'out/pecm30-managed-source-generation5-v1-20261210/pecm30-managed-source-once.py').read_text(),
                       'INITIAL_GENERATION = 4\n', 'INITIAL_GENERATION = 1\n')
    (destination / 'release-contract.py').write_text(contract)
    source = (ROOT / 'scripts/pecm30-source-cold-handoff.py').read_text()
    source = replace(source, "BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'", "BOOT_ID = '" + BOOT_ID + "'")
    source = replace(source, '/var/lib/pecm30-source-coldboot-20261210/tools-v1', TOOLS)
    source = replace(source, "EVIDENCE = TOOLS.parent / ('handoff-' + BOOT_ID)", "EVIDENCE = TOOLS.parent / ('budget-cold-handoff-v1-' + BOOT_ID)")
    source = replace(source, '72a421f7e1cea6399385330cbad1a598b5793a2a4d46f69fe299e740ff492331', MANIFEST_HASH)
    source = replace(source, '/var/lib/pecm30-source-startup-20261210/staging-v3/pecm30-source-startup-transaction.py', TOOLS + '/' + context.name)
    source = replace(source, 'a151249a128e2c955c7240419dd66551cc86b68a0461ad650839cff8ed047117', digest(context))
    source = replace(source, '/var/lib/pecm30-creg-state-20261210/managed-source-generation5-v1/pecm30-managed-source-once.py', TOOLS + '/release-contract.py')
    source = replace(source, '4653e22c3508e808fcd9f860de82a106363b34f7669b246706a9c634a489facd', digest(destination / 'release-contract.py'))
    source = replace(source, 'if contract.INITIAL_GENERATION != 4:', 'if contract.INITIAL_GENERATION != 1:')
    source = replace(source, "self.read('/sys/power/suspend_stats/success') != '22'", "self.read('/sys/power/suspend_stats/success') != '8'")
    start, end = source.index('        def stop_control('), source.index('\n    device = Device()')
    source = source[:start] + STOP + source[end:]
    start = source.index("    radio.protected(transaction.EVIDENCE / 'accepted')")
    end = source.index("    if (before['native']['owner']['generation']", start)
    source = source[:start] + ('    before = transaction.native_state(old, radio, policy)\n'
                              '    transaction.require_checkpoint(before)\n') + source[end:]
    source = source.replace("!= '5'", "!= '1'")
    source = replace(source, "before['native']['PM']['svc_pm_attempts'] != '1'", "before['native']['PM']['svc_pm_attempts'] != '8'")
    source = replace(source, "before['native']['stats']['success'] != '22'", "before['native']['stats']['success'] != '8'")
    source = replace(source, "{'pecm30-source-cold-handoff.py', 'pecm30-scp-stop.ko'}",
                     "{'pecm30-source-cold-handoff.py', 'pecm30-scp-stop.ko', 'pecm30-budget-cold-context.py', 'release-contract.py'}")
    source = replace(source, "['mmcli', '-m', '0', '--voice-list-calls']", "['mmcli', '-m', '1', '--voice-list-calls']")
    source = source.replace('generation5', 'generation1').replace('generation1/PM5', 'generation1/PM8')
    (destination / 'pecm30-source-cold-handoff.py').write_text(source)
    shutil.copyfile(ROOT / 'out/pecm30-md-recovery-20261210/module/pecm30-scp-stop.ko', destination / 'pecm30-scp-stop.ko')
    pins = {path.name: digest(path) for path in destination.iterdir()}
    (destination / 'pins.json').write_text(json.dumps(pins, indent=2, sort_keys=True) + '\n')
    host = (ROOT / 'scripts/pecm30-source-coldboot-host.py').read_text()
    host = replace(host, 'ROOT = Path(__file__).resolve().parents[1]', 'ROOT = Path(' + repr(str(ROOT)) + ')')
    host = host.replace('5521dcea-a22d-451d-85cf-b0f0ea8f848a', BOOT_ID)
    host = host.replace('72a421f7e1cea6399385330cbad1a598b5793a2a4d46f69fe299e740ff492331', MANIFEST_HASH)
    host = replace(host, '/var/lib/pecm30-source-coldboot-20261210/tools-v1', TOOLS)
    host = replace(host, 'pecm30-source-cold-handoff-v1-5521', 'pecm30-budget-cold-handoff-v1-86fd')
    host = replace(host, 'source-coldboot-host-v1', 'budget-coldboot-host-v1')
    host = replace(host, 'print(json.dumps(result,sort_keys=True))', PROBE_EXTRA + '\nprint(json.dumps(result,sort_keys=True))')
    host = replace(host, '\ndef run():\n', '\n' + VERIFY_EXTRA.replace('PLUGIN_HASH_VALUE', PLUGIN_HASH) + 'def run():\n')
    host_path = destination / 'budget-coldboot-host.py'
    host_path.write_text(host)
    for path in destination.iterdir():
        if path.suffix == '.py':
            compile(path.read_text(), str(path), 'exec')
        path.chmod(0o600)
    return {'device_pins': pins, 'host_sha256': digest(host_path)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.output), indent=2, sort_keys=True))
