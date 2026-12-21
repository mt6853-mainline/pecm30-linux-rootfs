#!/usr/bin/env python3
"""Read the sealed post-logind PM11 state and discover the native modem object instead of assuming ID zero."""

import argparse
import json
from pathlib import Path
import importlib.util
import hashlib


BOOT_ID = '5521dcea-a22d-451d-85cf-b0f0ea8f848a'
SOURCE = Path('/var/lib/pecm30-creg-state-20261210/logind-tools-v13')
OBSERVER_HASH = '4ffb1b7e735e00cea5b425e5d9d37f092083078e98c391a03ec387dc08c5164d'


def hardware():
    path = SOURCE / 'pecm30-logind-radio-observe-once.py'
    if hashlib.sha256(path.read_bytes()).hexdigest() != OBSERVER_HASH:
        raise ValueError('post-logind observer dependency changed')
    specification = importlib.util.spec_from_file_location('post_logind_observer', path)
    observer = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(observer)
    proof = json.loads((observer.EVIDENCE / 'result.json').read_text())
    if (proof['state'] != 'one-logind-devices-full-MM-recreate-and-actual-resume-EREG5-independently-verified' or
            proof['real_sleep'] is not False or proof['new_sleep_requested'] is not False or
            proof['native_EREG_post_resume_readback'] != 5):
        raise ValueError('recorded logind devices predecessor is absent')
    controller = observer.load('post_logind_original', SOURCE / 'pecm30-logind-radio-test.py', observer.CONTROLLER_HASH)
    factory = controller.load('post_logind_factory', controller.FACTORY, controller.FACTORY_HASH)
    core, device, pm, reader = factory.hardware()
    accepted = json.loads((observer.EVIDENCE / 'after.json').read_text())

    def modem():
        device.radio.data_guard()
        value = controller.modem_snapshot(device)
        routes = json.loads(device.command(['ip', '-j', 'route', 'show', 'default']))
        if not routes or any(route.get('dev') != 'wlan0' for route in routes):
            raise ValueError('WLAN must remain the only default route')
        return value

    device.modem = modem

    class PostLogindHardware(type(reader)):
        def snapshot(self):
            result = controller.capture(core, device, pm, self, accepted)
            if (result['invariants'] != accepted['invariants'] or result['modem']['dbus-path'] != accepted['modem']['dbus-path'] or
                    any(result['parameters'][name] != accepted['parameters'][name] for name in pm.COUNTERS) or
                    result['stats']['success'] != '11' or result['stats']['fail'] != '0'):
                raise ValueError('sealed post-logind PM11/native-owner baseline changed')
            return result

    return core, device, pm, PostLogindHardware()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--expect-boot-id')
    arguments = parser.parse_args()
    if not arguments.execute:
        print(json.dumps({'hardware_access': False, 'writes': False}))
        return
    if arguments.expect_boot_id != BOOT_ID:
        parser.error('--expect-boot-id must name the accepted post-logind boot')
    core, device, pm, reader = hardware()
    print(json.dumps(reader.snapshot(), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
