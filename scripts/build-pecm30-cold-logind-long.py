#!/usr/bin/env python3
"""Derive one new PM6-bound long RTC campaign from the frozen, actually tested logind controller."""

import argparse
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCE_HASH = 'c91a3d11390922cf34bcd0f5aa9310b5645c56eb2fd01025348b87e7dca97b96'
PM6_HASH = '86ba2e59b0d88b9f19e759daaf77577d8060c9028733f238effa1c879ae13aca'
PM6_RESULT_HASH = '96dfaf433fd071edacf8e92e59b6d5f479d1e4b3b09680f14392b3808b6899c9'
TRACE = '''TRACE_PARAMETER = Path('/sys/module/n_gsm/parameters/debug')


def trace_lease():
    return {'boot_id': BOOT_ID, 'parameter': str(TRACE_PARAMETER), 'original': '0', 'temporary': '4',
            'controller_sha256': digest(Path(__file__).resolve())}


def trace_sample(pm, reader):
    return {'clock': clocks(), 'physical': {name: int(reader.read(pm.PARAMETERS / name)) for name in
            ('at_rx_pkts', 'at_rx_bytes', 'at_tty_tx_sent_bytes', 'svc_irq_events', 'md_exceptions')}}


def start_trace(factory, device, pm, reader, current):
    if reader.read(TRACE_PARAMETER) != '0' or reader.read(pm.PARAMETERS / 'at_rx_dump') != '0':
        raise ValueError('another full-MUX or physical trace owner exists')
    factory.save(current['directory'] / 'trace-ownership.json', trace_lease())
    factory.save(current['directory'] / 'trace-start.json', trace_sample(pm, reader))
    reader.write(TRACE_PARAMETER, '4')
    if reader.read(TRACE_PARAMETER) != '4':
        raise ValueError('full native MUX trace did not read back')


def restore_trace(factory, device, pm, reader, current):
    ownership = current['directory'] / 'trace-ownership.json'
    if not ownership.is_file():
        return
    device.radio.protected(ownership)
    if json.loads(ownership.read_text()) != trace_lease():
        raise ValueError('full-MUX trace ownership changed')
    selected = reader.read(TRACE_PARAMETER)
    if selected not in ('0', '4'):
        raise ValueError('full-MUX debug belongs to another owner; not changed')
    if selected == '4':
        reader.write(TRACE_PARAMETER, '0')
    if reader.read(TRACE_PARAMETER) != '0':
        raise ValueError('full-MUX debug did not restore')
    marker = current['directory'] / 'trace-end.json'
    if not marker.exists():
        factory.save(marker, {**trace_sample(pm, reader), 'debug': '0'})


'''


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace(source, before, after):
    if source.count(before) != 1:
        raise ValueError('frozen long-RTC specialization site changed')
    return source.replace(before, after)


def build(destination):
    source_path = ROOT / 'scripts/pecm30-cold-logind-pm.py'
    if digest(source_path) != SOURCE_HASH or digest(ROOT / 'scripts/pecm30-cold-logind-state.py') != PM6_HASH:
        raise ValueError('actual accepted cold PM controller or PM6 reader changed')
    source = source_path.read_text()
    source = replace(source, 'Run one standard logind PM chain on the actual source-managed cold boot, without data or resets.',
                     'One PM6-bound standard logind RTC+300 window with full native MUX evidence; no data or reset.')
    source = replace(source, "EVIDENCE = BASE / ('logind-pm-v1-' + BOOT_ID)",
                     "EVIDENCE = BASE / ('logind-long-v1-' + BOOT_ID)")
    source = replace(source, "PLAN = ('devices', 'platform', 'processors', 'core', 'rtc-30s', 'rtc-120s')",
                     "PLAN = ('rtc-300s',)")
    source = replace(source, "{'rtc-30s': 30, 'rtc-120s': 120}.get(stage, 90)", "{'rtc-300s': 300}[stage]")
    source = replace(source, "'/run/pecm30-cold-logind-v1-'", "'/run/pecm30-cold-logind-long-v1-'")
    source = replace(source, "'pecm30-cold-logind-cleanup-v1-'", "'pecm30-cold-logind-long-cleanup-v1-'")
    source = replace(source, '    return factory, core, device, pm, initial_reader, Reader(), backend, journal, deep',
                     "    accepted = load('cold_long_actual_PM6', BASE / 'logind-observe-v1/pecm30-cold-logind-state.py',\n"
                     "                    '" + PM6_HASH + "')\n"
                     '    initial_reader = accepted.hardware()[3]\n'
                     '    return factory, core, device, pm, initial_reader, Reader(), backend, journal, deep')
    source = replace(source, '        initial_reader.snapshot()\n        previous = reader.snapshot()',
                     '        accepted = initial_reader.snapshot()\n        previous = reader.snapshot()\n'
                     '        continuous(pm, json.loads(json.dumps(accepted)), json.loads(json.dumps(previous)))')
    source = replace(source, "            predecessor = digest(FACTORY.parent / 'new-boot-accepted.json')",
                     "            predecessor = digest(BASE / ('logind-pm-v1-' + BOOT_ID) / 'result.json')\n"
                     "            if predecessor != '" + PM6_RESULT_HASH + "':\n"
                     "                raise ValueError('actual accepted PM6 campaign result changed')")
    source = replace(source, 'def cycle(factory, core, device, pm, reader, backend, journal_helper, deep, previous, stage, predecessor):',
                     TRACE + 'def cycle(factory, core, device, pm, reader, backend, journal_helper, deep, previous, stage, predecessor):')
    source = replace(source, "        core.save(current['directory'] / 'PM-ownership.json', {'original': 'none', 'stage': current['debug']})",
                     "        start_trace(factory, device, pm, reader, current)\n"
                     "        core.save(current['directory'] / 'PM-ownership.json', {'original': 'none', 'stage': current['debug']})")
    source = replace(source, "    quiescent(pm, reader, backend)\n    (current['directory'] / 'cleanup-verified').touch(exist_ok=True)",
                     "    restore_trace(factory, device, pm, reader, current)\n"
                     "    quiescent(pm, reader, backend)\n    (current['directory'] / 'cleanup-verified').touch(exist_ok=True)")
    source = replace(source, 'actual-cold-managed-source-logind-debug-and-two-RTC-windows-verified',
                     'actual-cold-managed-source-standard-logind-one-long-RTC-window-verified')
    compile(source, 'pecm30-cold-logind-long.py', 'exec')
    destination.mkdir(mode=0o700)
    path = destination / 'pecm30-cold-logind-long.py'
    path.write_text(source)
    path.chmod(0o600)
    pins = {path.name: digest(path), 'accepted_PM6_reader': PM6_HASH, 'frozen_original_controller': SOURCE_HASH,
            'actual_PM6_result': PM6_RESULT_HASH}
    (destination / 'pins.json').write_text(json.dumps(pins, indent=2, sort_keys=True) + '\n')
    (destination / 'pins.json').chmod(0o600)
    return pins


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.output), indent=2, sort_keys=True))
