#!/usr/bin/env python3
"""Validate ReserveDevice1 on a private Unix bus, without contacting the handset or opening ALSA hardware."""

import ast
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as XML


ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('speech_reservation_builder', ROOT / 'scripts/build-pecm30-speech-reservation.py')
BUILDER = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(BUILDER)


class SpeechReservationTests(unittest.TestCase):
    def test_protocol_signature_matches_official_wireplumber(self):
        source = (ROOT / 'scripts/pecm30-speech-reservation.c').read_text()
        start = source.index('reservation_interface = g_dbus_node_info_new_for_xml (')
        declaration = source[start:source.index(', NULL);', start)]
        actual = XML.fromstring(''.join(ast.literal_eval(literal) for literal in re.findall(r'"(?:[^"\\]|\\.)*"', declaration)))
        official = XML.fromstring((ROOT / 'reference/wireplumber-reserve-0.5.19/org.freedesktop.ReserveDevice1.xml').read_text())

        def signature(node):
            interface = node.find('interface')
            return (interface.attrib, [(item.tag, item.attrib, [argument.attrib for argument in item]) for item in interface])

        self.assertEqual(signature(actual), signature(official))
        self.assertNotIn('G_BUS_NAME_OWNER_FLAGS_REPLACE', source)
        self.assertNotIn('g_bus_get', source)

    def test_candidate_does_not_claim_complete_media_exclusion_or_enable_itself(self):
        with tempfile.TemporaryDirectory(prefix='speech-reserve-build-', dir=ROOT / 'out') as temporary:
            output = Path(temporary) / 'candidate'
            manifest = BUILDER.build(output)
            for field in ('standard_reservedevice_coordination_implemented', 'read_only_identity_probe_implemented',
                          'dedicated_unix_bus_connection', 'no_forced_name_replacement',
                          'peer_acceptance_is_not_ownership', 'ownership_verified_with_bus_daemon',
                          'trusted_session_reservation_adapter_implemented', 'worker_does_not_construct_gdbus_connection',
                          'session_fault_retains_delivered_reservation'):
                self.assertTrue(manifest[field], field)
            for field in ('alsa_ucm_route_backend_implemented', 'media_ownership_barrier_implemented',
                          'native_mm_backend_registered', 'normal_modem_channel_release_supported',
                          'session_bus_resolver_implemented', 'jack_helper_cooperation_implemented', 'raw_alsa_clients_excluded',
                          'automatic_reservation_acquisition', 'automatic_pcm_open', 'automatic_pcm_start',
                          'modem_acceptance_proven', 'hardware_access_during_build', 'hardware_validated', 'deployed'):
                self.assertFalse(manifest[field], field)
            self.assertEqual(manifest, json.loads((output / 'reservation-manifest.json').read_text()))
            with self.assertRaises(FileExistsError):
                BUILDER.build(output)

    def test_real_dbus_ownership_handoff_cancellation_and_loss_under_sanitizers(self):
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'gio-2.0'], text=True))
        with tempfile.TemporaryDirectory(prefix='speech-reserve-', dir=ROOT / 'out') as temporary:
            directory = Path(temporary)
            binary = directory / 'reservation-runtime'
            subprocess.run([
                'cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-pie', '-no-pie',
                '-I', str(ROOT / 'scripts'), str(ROOT / 'scripts/tests/pecm30-speech-reservation-runtime.c'),
                str(ROOT / 'scripts/pecm30-speech-session.c'), str(ROOT / 'scripts/pecm30-speech-bus.c'),
                '-o', str(binary), *flags,
            ], check=True)
            subprocess.run([str(binary)], check=True, timeout=30, env=dict(os.environ, TMPDIR=str(directory)))


if __name__ == '__main__':
    unittest.main()
