#!/usr/bin/env python3
"""Compile the handset's vendor-default Gen95 XML into bounded USIP parameter blobs; never accesses hardware."""

import argparse
from dataclasses import dataclass
import hashlib
import itertools
import json
import os
from pathlib import Path
import struct
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_XML = ROOT / 'artifacts/pecm30-ims-speech-params-20261211/vendor-audio'
BLOB_SIZE = 49152
BANDS = ('NB', 'WB', 'SWB')
FIELDS = ('speech_mode_para', 'sph_in_fir', 'sph_out_fir', 'sph_in_iir_mic1_dsp',
          'sph_in_iir_mic2_dsp', 'sph_in_iir_enh_dsp', 'sph_out_iir_enh_dsp', 'speech_mode_para_ext')
FIELD_LENGTHS = (64, 90, 90, 20, 20, 42, 42, 162)
PROFILES = {'Normal': (0x80000004, 1, 0), 'Handsfree': (0x80000004, 2, 0),
            '4_pole_Headset': (0x80000010, 4, 0),
            '3_pole_Headset': (0x80000004, 8, 0)}


def xml_document(path):
    contents = path.read_bytes()
    if len(contents) > 16 * 1024 * 1024 or b'<!DOCTYPE' in contents or b'<!ENTITY' in contents:
        raise ValueError('unsupported XML declarations or size: ' + str(path))
    return ET.fromstring(contents), hashlib.sha256(contents).hexdigest()


class XmlFamily:
    def __init__(self, directory, name):
        self.name = name
        self.hashes = {}
        document, digest = xml_document(directory / (name + '_AudioParam.xml'))
        descriptor, descriptor_digest = xml_document(directory / (name + '_ParamUnitDesc.xml'))
        self.hashes[name + '_AudioParam.xml'] = digest
        self.hashes[name + '_ParamUnitDesc.xml'] = descriptor_digest
        self.categories = {}
        for category in descriptor.findall('./CategoryTypeList/CategoryType'):
            self.categories[category.attrib['name']] = tuple(item.attrib['name'] for item in category.iter('Category'))
        self.types = {item.attrib['name']: item.attrib['type'] for item in descriptor.findall('./ParamUnit/Param')}
        self.paths = {}
        for entry in document.findall('./ParamTree/Param'):
            key, identifier = entry.attrib['path'], int(entry.attrib['param_id'])
            if key in self.paths and self.paths[key] != identifier:
                raise ValueError('ambiguous XML path: ' + name + '/' + key)
            self.paths[key] = identifier
        self.units = {}
        for entry in document.findall('./ParamUnitPool/ParamUnit'):
            identifier = int(entry.attrib['param_id'])
            if identifier in self.units:
                raise ValueError('duplicate parameter unit: ' + name)
            values = {}
            for item in entry.findall('Param'):
                key = item.attrib['name']
                if key in values:
                    raise ValueError('duplicate parameter field: ' + name + '/' + key)
                values[key] = item.attrib['value']
            self.units[identifier] = values
        if any(identifier not in self.units for identifier in self.paths.values()):
            raise ValueError('dangling parameter unit: ' + name)

    def select(self, selection):
        if set(selection) - self.categories.keys():
            raise ValueError('unknown category type for ' + self.name)
        for name, value in selection.items():
            if value not in self.categories[name]:
                raise ValueError('unknown category value: ' + self.name + '/' + name + '/' + value)
        ordered = tuple(selection[name] for name in self.categories if name in selection)
        for size in range(len(ordered), -1, -1):
            for candidate in itertools.combinations(ordered, size):
                path = ','.join(candidate)
                if path in self.paths:
                    identifier = self.paths[path]
                    return self.units[identifier], {'family': self.name, 'path': path, 'param_id': identifier}
        raise ValueError('no vendor parameter match: ' + self.name + '/' + ','.join(ordered))

    def words(self, unit, name, expected):
        if self.types.get(name) != 'ushort_array' or name not in unit:
            raise ValueError('missing ushort parameter: ' + self.name + '/' + name)
        values = tuple(int(item.strip(), 0) for item in unit[name].split(','))
        if len(values) != expected or any(value < 0 or value > 0xffff for value in values):
            raise ValueError('unsupported parameter extent/value: ' + self.name + '/' + name)
        return values


@dataclass(frozen=True)
class Request:
    profile: str
    volume: int
    scene: str = 'Default'
    modem_version: int = 0x3000
    parser_counter: int = 0
    nb_quality: bool = False


class ParameterCompiler:
    def __init__(self, directory=DEFAULT_XML):
        self.directory = Path(directory)
        document, digest = xml_document(self.directory / 'AudioParamOptions.xml')
        self.options = {item.attrib['name']: item.attrib['value'] for item in document.findall('Param')}
        if self.options.get('SPH_PARAM_VERSION') != '3.0':
            raise ValueError('unsupported vendor speech parameter version')
        self.families = {name: XmlFamily(self.directory, name) for name in
                         ('Speech', 'SpeechDMNR', 'SpeechGeneral', 'SpeechMagiClarity', 'SpeechNetwork')}
        self.hashes = {'AudioParamOptions.xml': digest}
        for family in self.families.values():
            self.hashes.update(family.hashes)
        if self.families['Speech'].categories.get('Band') != BANDS:
            raise ValueError('unsupported speech band inventory')

    def compile(self, request):
        if request.profile not in PROFILES or type(request.volume) is not int or not 0 <= request.volume < 7:
            raise ValueError('unsupported profile or volume')
        if request.modem_version != 0x3000 or type(request.parser_counter) is not int or not 0 <= request.parser_counter <= 255:
            raise ValueError('unsupported MD version or parser counter')
        if type(request.nb_quality) is not bool:
            raise ValueError('nb_quality must be explicit boolean')
        if request.scene not in self.families['Speech'].categories['Scene']:
            raise ValueError('unsupported speech scene')
        if self.options.get('VIR_SCENE_CUSTOMIZATION_SUPPORT') != 'yes' and request.scene != 'Default':
            raise ValueError('custom scene disabled by vendor')
        blob = bytearray(BLOB_SIZE)
        selected = []

        def put(offset, data):
            if offset < 0 or offset + len(data) > BLOB_SIZE:
                raise ValueError('parameter blob extent overflow')
            blob[offset:offset + len(data)] = data

        def record(family_name, selection, fields, lengths, *, duplicate_space=False):
            family = self.families[family_name]
            unit, origin = family.select(selection)
            selected.append(origin)
            result = bytearray()
            for name, length in zip(fields, lengths, strict=True):
                values = list(family.words(unit, name, length))
                if family_name == 'Speech' and name == 'speech_mode_para' and request.nb_quality:
                    values[5] |= 0x8000
                result += struct.pack('<H', len(values)) + struct.pack('<' + 'H' * len(values), *values)
                if duplicate_space:
                    result += bytes(2 * len(values))
            return result

        def header(offset, identifier):
            put(offset, struct.pack('<8H', 1, identifier, 0x1010, 0, 0, 0, 0, 0))

        output = PROFILES[request.profile][1]
        header(3072, 11)
        put(3082, struct.pack('<3H', request.parser_counter, output, request.volume))
        common = record('SpeechGeneral', {'CategoryLayer': 'Common'}, ('speech_common_para', 'debug_info'), (12, 16))
        put(3088, common)
        position = 3088 + len(common) + 60
        put(position, struct.pack('<H', 0x0b0b))
        header(position + 8, 12)
        position += 24
        for band_index, band in enumerate(BANDS):
            for profile_index, profile in enumerate(('Handset', 'MagiConference')):
                data = record('SpeechDMNR', {'Band': band, 'Profile': profile}, ('dmnr_para',),
                              ((44, 76, 120)[band_index],), duplicate_space=True)
                put(position, struct.pack('<H', (4096 << band_index) | (1 + profile_index)))
                put(position + 2, data)
                position += len(data) + 2
        position += 968
        put(position, struct.pack('<H', 0x0c0c))
        header(position + 8, 13)
        position += 24
        magic = record('SpeechMagiClarity', {'CategoryLayer': 'Common'}, ('shape_rx_fir_para',), (32,))
        put(position, magic)
        position += len(magic) + 60
        put(position, struct.pack('<H', 0x0d0d))
        header(position + 8, 10)
        position += 24
        network_family = self.families['SpeechNetwork']
        network_names = network_family.categories['Network']
        networks = []
        for network_index in range(8):
            alias = network_names[0]
            for name in network_names:
                unit, origin = network_family.select({'Network': name})
                support = network_family.words(unit, 'speech_network_support', 1)[0]
                if support & (1 << network_index):
                    alias = name
                    break
            if alias != 'GSM':
                raise ValueError('network header mapping not yet supported: ' + alias)
            networks.append(alias)
            if network_index == 2:
                position = 19456
            elif network_index == 5:
                position = 35840
            for band_index, band in enumerate(BANDS):
                data = record('Speech', {'Scene': request.scene, 'Band': band, 'Profile': request.profile,
                              'VolIndex': str(request.volume), 'Network': alias}, FIELDS, FIELD_LENGTHS)
                put(position, struct.pack('<H', (0x1000 * (band_index + 1)) | 1))
                put(position + 2, data)
                position += len(data) + 4
            position += 1080
        put(position, struct.pack('<H', 0x0a0a))
        if position != 48800 or blob[:3072] != bytes(3072):
            raise ValueError('unsupported Gen95 section layout')
        result = bytes(blob)
        identity = {'profile': request.profile, 'volume': request.volume, 'scene': request.scene,
                    'modem_version': request.modem_version, 'parser_counter': request.parser_counter,
                    'nb_quality': request.nb_quality, 'input_device': PROFILES[request.profile][0],
                    'output_device': output, 'feature_mask': PROFILES[request.profile][2],
                    'network_aliases': networks, 'selections': selected, 'size': len(result),
                    'sha256': hashlib.sha256(result).hexdigest(), 'source': self.hashes,
                    'scope': 'vendor-default-xml-only', 'runtime_overrides_collected': False,
                    'modem_acceptance_proven': False, 'deployed': False, 'hardware_access': False}
        return result, identity


def output_directory(path):
    output = path.resolve()
    output.relative_to(ROOT / 'out')
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    output.mkdir(mode=0o700)
    return output


def build_pool(output, directory=DEFAULT_XML, scene='Default', nb_quality=False):
    compiler = ParameterCompiler(directory)
    profiles = []
    for profile in PROFILES:
        for volume in range(7):
            blob, identity = compiler.compile(Request(profile, volume, scene, nb_quality=nb_quality))
            profiles.append((profile.lower() + '-volume' + str(volume), blob, identity))
    target = output_directory(Path(output))
    files = {}
    inventory = []
    for name, blob, identity in profiles:
        metadata = (json.dumps(identity, indent=2, sort_keys=True) + '\n').encode()
        for filename, data in ((name + '.bin', blob), (name + '.json', metadata)):
            path = target / filename
            path.write_bytes(data)
            path.chmod(0o600)
            files[filename] = hashlib.sha256(data).hexdigest()
        inventory.append({'profile': identity['profile'], 'volume': identity['volume'], 'file': name + '.bin'})
    manifest = {'version': 1, 'modem_version': 0x3000, 'transport': 'usip', 'blob_bytes': BLOB_SIZE,
                'profiles': inventory, 'files': files, 'source': compiler.hashes,
                'scope': 'vendor-default-xml-only', 'runtime_overrides_collected': False,
                'modem_acceptance_proven': False, 'business_validated': False,
                'deployed': False, 'hardware_access': False}
    package = target / 'package.json'
    package.write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    package.chmod(0o600)
    return {'profiles': len(inventory), 'package_sha256': hashlib.sha256(package.read_bytes()).hexdigest(),
            'hardware_access': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--xml-directory', type=Path, default=DEFAULT_XML)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument('--profile', choices=tuple(PROFILES))
    selection.add_argument('--all-profiles', action='store_true')
    parser.add_argument('--volume', type=int)
    parser.add_argument('--scene', default='Default')
    parser.add_argument('--nb-quality', action='store_true')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.all_profiles:
        if args.volume is not None:
            parser.error('--all-profiles does not accept --volume')
        print(json.dumps(build_pool(args.output, args.xml_directory, args.scene, args.nb_quality)))
        return
    if args.volume is None:
        parser.error('--profile requires --volume')
    blob, identity = ParameterCompiler(args.xml_directory).compile(Request(args.profile, args.volume, args.scene,
                                                                        nb_quality=args.nb_quality))
    output = output_directory(args.output)
    (output / 'speech-params.bin').write_bytes(blob)
    (output / 'speech-params.json').write_text(json.dumps(identity, indent=2, sort_keys=True) + '\n')
    print(json.dumps({'sha256': identity['sha256'], 'size': identity['size'], 'hardware_access': False}))


if __name__ == '__main__':
    os.umask(0o077)
    main()
