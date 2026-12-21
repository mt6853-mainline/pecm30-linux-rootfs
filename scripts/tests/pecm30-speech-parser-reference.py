"""Execute the handset's actual Gen95 packer and category subset search against typed vendor XML fixtures."""

import hashlib
from pathlib import Path
import re
import struct
import xml.etree.ElementTree as ET

from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm64_const import UC_ARM64_REG_X0, UC_ARM64_REG_PC, UC_ARM64_REG_LR, UC_ARM64_REG_SP, UC_ARM64_REG_TPIDR_EL0


ROOT = Path(__file__).resolve().parents[2]
VENDOR = ROOT / 'artifacts/pecm30-ims-speech-params-20261211'
APP_BASE = 0x100000
HEAP = 0x2000000
STUBS = 0x4000000
STACK = 0x5000000
SCRATCH = 0x5100000
RETURN = 0x5200000
TLS = 0x5300000


class ParserReference:
    def __init__(self, directory=None):
        self.xml_directory = Path(directory) if directory else VENDOR / 'vendor-audio'
        self.uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        for address, size in ((HEAP, 0x1000000), (STUBS, 0x10000), (STACK, 0x20000),
                              (SCRATCH, 0x40000), (RETURN, 0x1000), (TLS, 0x1000)):
            self.uc.mem_map(address, size)
        self.uc.reg_write(UC_ARM64_REG_TPIDR_EL0, TLS)
        self.heap_cursor = HEAP
        self.callbacks = {}
        self.allocations = {}
        self.import_names = {}
        self.continuations = []
        self.lookup_trace = []
        self.logs = []
        self.symbols = {}
        self.load(VENDOR / 'vendor-lib/libspeechparser_vendor.so', 0,
                  '6484e99e3c68e4b7f65273b50b767a9537760ce4c5c246118c260c2ff08660c6')
        self.load(VENDOR / 'vendor-lib/libaudio_param_parser-vnd.so', APP_BASE,
                  '3f2888e22d1418db6fe32c6ba6cfc9eed5065464bb22aa0f5d476e522313f634')
        self.uc.hook_add(UC_HOOK_CODE, self.dispatch, begin=STUBS, end=STUBS + 0xffff)
        self.ops = self.allocate(800)
        self.audio_types = {}
        self.categories = {}
        self.units = {}
        self.fields = {}
        self.documents = {}
        self.type_names = {}
        self.initialize_fixtures()
        operations = {16: lambda: 1, 96: self.get_audio_type, 104: self.get_option,
                      232: self.count_types, 240: self.type_at, 248: self.type_by_name,
                      280: self.resolve_unit, 320: lambda: 0, 336: lambda: 0,
                      384: lambda: self.argument(0), 400: self.category_count,
                      408: self.category_at, 424: self.category_by_name, 432: self.category_count,
                      528: self.get_field}
        for offset, callback in operations.items():
            self.put64(self.ops + offset, self.stub(callback))
        self.install(0x64c0, lambda: self.ops)
        self.install(APP_BASE + 0x1fccc, self.find_subset)
        self.install(APP_BASE + 0x304f0, self.strtok)
        self.call(0x5154, [])

    def argument(self, index):
        return self.uc.reg_read(UC_ARM64_REG_X0 + index)

    def put64(self, address, value):
        self.uc.mem_write(address, struct.pack('<Q', value))

    def get64(self, address):
        return struct.unpack('<Q', bytes(self.uc.mem_read(address, 8)))[0]

    def cstring(self, address):
        output = bytearray()
        for offset in range(16384):
            value = self.uc.mem_read(address + offset, 1)[0]
            if not value:
                return output.decode('utf-8')
            output.append(value)
        raise AssertionError('unterminated native string')

    def allocate(self, size):
        if size < 0 or size > 0x100000:
            raise AssertionError('invalid native allocation')
        address = self.heap_cursor
        self.heap_cursor += (max(size, 1) + 15) & ~15
        if self.heap_cursor > HEAP + 0x1000000:
            raise AssertionError('native heap budget exhausted')
        self.uc.mem_write(address, bytes(max(size, 1)))
        self.allocations[address] = size
        return address

    def string(self, value):
        data = value.encode('utf-8') + b'\0'
        address = self.allocate(len(data))
        self.uc.mem_write(address, data)
        return address

    def stub(self, callback):
        address = STUBS + len(self.callbacks) * 4
        self.callbacks[address] = callback
        return address

    def install(self, address, callback):
        self.callbacks[address] = callback
        self.uc.hook_add(UC_HOOK_CODE, self.dispatch, begin=address, end=address)

    def dispatch(self, emulator, address, size, context):
        result = self.callbacks[address]()
        if result is not None:
            emulator.reg_write(UC_ARM64_REG_X0, result & 0xffffffffffffffff)
            emulator.reg_write(UC_ARM64_REG_PC, emulator.reg_read(UC_ARM64_REG_LR))

    def load(self, path, base, expected):
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise AssertionError('native reference binary identity changed')
        with path.open('rb') as stream:
            executable = ELFFile(stream)
            segments = [segment for segment in executable.iter_segments() if segment['p_type'] == 'PT_LOAD']
            limit = max(segment['p_vaddr'] + segment['p_memsz'] for segment in segments)
            self.uc.mem_map(base, (limit + 4095) & ~4095)
            for segment in segments:
                self.uc.mem_write(base + segment['p_vaddr'], segment.data())
            symbols = executable.get_section_by_name('.dynsym')
            for symbol in symbols.iter_symbols():
                if symbol.name and symbol['st_shndx'] != 'SHN_UNDEF':
                    self.symbols[(base, symbol.name)] = base + symbol['st_value']
            for section in executable.iter_sections():
                if section['sh_type'] not in ('SHT_RELA', 0x60000002):
                    continue
                table = executable.get_section(section['sh_link'])
                relocations = section.iter_relocations() if section['sh_type'] == 'SHT_RELA' else self.packed_relocations(section.data())
                for relocation in relocations:
                    kind, addend = relocation['r_info_type'], relocation['r_addend']
                    if kind == 1027:
                        value = base + addend
                    elif kind in (257, 1025, 1026):
                        symbol = table.get_symbol(relocation['r_info_sym'])
                        if symbol['st_shndx'] != 'SHN_UNDEF':
                            value = base + symbol['st_value'] + addend
                        else:
                            value = self.import_stub(symbol.name)
                    else:
                        raise AssertionError('unsupported native relocation ' + str(kind))
                    self.put64(base + relocation['r_offset'], value)

    @staticmethod
    def packed_relocations(data):
        if data[:4] != b'APS2':
            raise AssertionError('unsupported Android packed relocation format')
        position = 4

        def signed_value():
            nonlocal position
            value = shift = 0
            while True:
                if position >= len(data) or shift >= 70:
                    raise AssertionError('bad packed relocation integer')
                byte = data[position]
                position += 1
                value |= (byte & 127) << shift
                shift += 7
                if not byte & 128:
                    return value - (1 << shift) if byte & 64 else value

        remaining, offset = signed_value(), signed_value()
        addend = 0
        if not 0 <= remaining <= 100000:
            raise AssertionError('invalid packed relocation count')
        while remaining:
            count, flags = signed_value(), signed_value()
            if not 0 < count <= remaining or flags & ~15:
                raise AssertionError('invalid packed relocation group')
            delta = signed_value() if flags & 2 else 0
            info = signed_value() if flags & 1 else 0
            increment = signed_value() if flags & 8 and flags & 4 else 0
            if flags & 8 and flags & 4:
                addend += increment
            elif not flags & 8:
                addend = 0
            for _ in range(count):
                offset += delta if flags & 2 else signed_value()
                current = info if flags & 1 else signed_value()
                if flags & 8 and not flags & 4:
                    addend += signed_value()
                yield {'r_offset': offset, 'r_info_type': current & 0xffffffff,
                       'r_info_sym': current >> 32, 'r_addend': addend}
            remaining -= count
        if position != len(data):
            raise AssertionError('trailing packed relocation data')

    def import_stub(self, name):
        if name not in self.import_names:
            self.import_names[name] = self.stub(lambda: self.import_call(name))
        return self.import_names[name]

    def import_call(self, name):
        first, second, third = (self.argument(index) for index in range(3))
        if name in ('malloc', '_Znam', '_Znwm'):
            return self.allocate(first)
        if name == 'calloc':
            return self.allocate(first * second)
        if name == 'realloc':
            target = self.allocate(second)
            if first:
                self.uc.mem_write(target, bytes(self.uc.mem_read(first, min(second, self.allocations[first]))))
            return target
        if name == '__android_log_print':
            self.logs.append(self.cstring(third))
            return 0
        if name in ('free', '_ZdaPv', '_ZdlPv', '__cxa_atexit', '__cxa_finalize',
                    'pthread_mutex_lock', 'pthread_mutex_unlock', 'pthread_rwlock_trywrlock', 'pthread_rwlock_unlock'):
            return 0
        if name in ('memcpy', 'memmove', '__memcpy_chk'):
            self.uc.mem_write(first, bytes(self.uc.mem_read(second, third)))
            return first
        if name == 'memset':
            self.uc.mem_write(first, bytes([second & 255]) * third)
            return first
        if name in ('strlen', '__strlen_chk'):
            return len(self.cstring(first).encode())
        if name in ('strcmp', 'strncmp'):
            left, right = self.cstring(first), self.cstring(second)
            if name == 'strncmp':
                left, right = left[:third], right[:third]
            return (left > right) - (left < right)
        if name == 'memcmp':
            left, right = bytes(self.uc.mem_read(first, third)), bytes(self.uc.mem_read(second, third))
            return (left > right) - (left < right)
        if name == 'strdup':
            return self.string(self.cstring(first))
        if name in ('strncpy', '__strncpy_chk2'):
            data = self.cstring(second).encode()[:third]
            self.uc.mem_write(first, data + bytes(third - len(data)))
            return first
        if name in ('strncat', '__strncat_chk'):
            self.uc.mem_write(first + len(self.cstring(first).encode()), self.cstring(second).encode()[:third] + b'\0')
            return first
        if name in ('strrchr', '__strrchr_chk'):
            data = self.cstring(first)
            position = data.rfind(chr(second))
            return first + position if position >= 0 else 0
        if name == 'strtok_r':
            return self.strtok()
        if 'String8' in name and ('C1E' in name or 'C2E' in name or 'setTo' in name):
            if name.endswith('EPKc'):
                pointer = self.string(self.cstring(second))
            elif 'ERKS' in name:
                pointer = self.get64(second)
            else:
                pointer = self.string('')
            self.put64(first, pointer)
            return first
        if 'String8D' in name:
            return 0
        if name == 'property_get':
            value = self.cstring(third)
            self.uc.mem_write(second, value.encode() + b'\0')
            return len(value)
        if name == 'sscanf':
            if self.cstring(second) != '%hhd.%hhd':
                raise AssertionError('unexpected sscanf reference format')
            major, minor = (int(value) for value in self.cstring(first).split('.'))
            self.uc.mem_write(third, bytes([major]))
            self.uc.mem_write(self.argument(3), bytes([minor]))
            return 2
        if name in ('__vsnprintf_chk', 'vsnprintf', '__vsprintf_chk'):
            if name == '__vsnprintf_chk':
                return self.printf(first, second, self.argument(4), self.argument(5))
            if name == '__vsprintf_chk':
                return self.printf(first, third, self.argument(3), self.argument(4))
            return self.printf(first, second, third, self.argument(3))
        raise AssertionError('unhandled native external call: ' + name)

    def printf(self, target, capacity, format_address, argument_list):
        format_string = self.cstring(format_address)
        stack, general, vectors, general_offset, vector_offset = struct.unpack('<QQQii', bytes(self.uc.mem_read(argument_list, 32)))

        def substitute(match):
            nonlocal stack, general_offset
            if match.group() == '%%':
                return '%'
            if general_offset < 0:
                value = self.get64(general + general_offset)
                general_offset += 8
            else:
                value = self.get64(stack)
                stack += 8
            kind = match.group()[-1]
            if kind == 's':
                return self.cstring(value)
            if kind == 'p':
                return '0x' + format(value, 'x')
            if kind in 'di':
                value = value & 0xffffffff
                if value & 0x80000000:
                    value -= 0x100000000
                return str(value)
            if kind in 'xX':
                return format(value & 0xffffffff, kind)
            return str(value & 0xffffffff)

        output = re.sub(r'%%|%[-+ #0]*[0-9]*(?:\.[0-9]+)?(?:ll|l|z|hh|h)?[sdiuxXp]', substitute, format_string).encode()
        if capacity:
            self.uc.mem_write(target, output[:capacity - 1] + b'\0')
        return len(output)

    def strtok(self):
        source, separators, state = (self.argument(index) for index in range(3))
        pointer = source or self.get64(state)
        delimiters = self.cstring(separators)
        if not pointer:
            return 0
        while self.uc.mem_read(pointer, 1)[0] and chr(self.uc.mem_read(pointer, 1)[0]) in delimiters:
            pointer += 1
        if not self.uc.mem_read(pointer, 1)[0]:
            self.put64(state, pointer)
            return 0
        start = pointer
        while self.uc.mem_read(pointer, 1)[0] and chr(self.uc.mem_read(pointer, 1)[0]) not in delimiters:
            pointer += 1
        if self.uc.mem_read(pointer, 1)[0]:
            self.uc.mem_write(pointer, b'\0')
            pointer += 1
        self.put64(state, pointer)
        return start

    def initialize_fixtures(self):
        directory = self.xml_directory
        self.options = {entry.get('name'): entry.get('value') for entry in ET.parse(directory / 'AudioParamOptions.xml').getroot()}
        for name in ('Speech', 'SpeechDMNR', 'SpeechGeneral', 'SpeechMagiClarity', 'SpeechNetwork'):
            descriptor = ET.parse(directory / (name + '_ParamUnitDesc.xml'))
            document = ET.parse(directory / (name + '_AudioParam.xml'))
            audio = self.allocate(256)
            self.audio_types[name] = audio
            self.type_names[audio] = name
            self.put64(audio, self.string(name))
            parent, listing = self.allocate(80), self.allocate(32)
            self.put64(audio + 104, parent)
            self.put64(parent + 64, listing)
            types = []
            for category in descriptor.findall('./CategoryTypeList/CategoryType'):
                category_pointer = self.allocate(32)
                self.put64(category_pointer + 8, self.string(category.get('name')))
                values = []
                for item in category.iter('Category'):
                    pointer = self.allocate(32)
                    self.put64(pointer + 8, self.string(item.get('name')))
                    values.append(pointer)
                self.categories[category_pointer] = values
                types.append(category_pointer)
            self.categories[audio] = types
            self.uc.mem_write(listing + 16, struct.pack('<I', len(types)))
            paths = {entry.get('path'): int(entry.get('param_id')) for entry in document.findall('./ParamTree/Param')}
            pool = {}
            for unit in document.findall('./ParamUnitPool/ParamUnit'):
                identifier = int(unit.get('param_id'))
                pointer = self.allocate(32)
                self.uc.mem_write(pointer, struct.pack('<I', identifier))
                self.uc.mem_write(pointer + 8, struct.pack('<I', identifier))
                fields = {}
                for entry in unit.findall('Param'):
                    field_name = entry.get('name')
                    if field_name not in ('speech_mode_para', 'sph_in_fir', 'sph_out_fir', 'sph_in_iir_mic1_dsp',
                                          'sph_in_iir_mic2_dsp', 'sph_in_iir_enh_dsp', 'sph_out_iir_enh_dsp',
                                          'speech_mode_para_ext', 'dmnr_para', 'speech_common_para', 'debug_info',
                                          'shape_rx_fir_para', 'speech_network_support'):
                        continue
                    values = [int(value, 0) for value in entry.get('value').split(',')]
                    contents = struct.pack('<' + 'H' * len(values), *values)
                    data, field, kind = self.allocate(len(contents)), self.allocate(32), self.allocate(16)
                    self.uc.mem_write(data, contents)
                    self.put64(field + 8, data)
                    self.uc.mem_write(field + 16, struct.pack('<H', len(values)))
                    self.put64(field + 24, kind)
                    self.uc.mem_write(kind + 8, struct.pack('<I', 7))
                    fields[field_name] = field
                self.fields[pointer] = fields
                pool[identifier] = pointer
            self.documents[audio] = (paths, pool)

    def get_audio_type(self):
        return self.audio_types[self.cstring(self.argument(1))]

    def get_option(self):
        return self.string(self.options.get(self.cstring(self.argument(1)), ''))

    def count_types(self):
        return len(self.categories[self.argument(0)])

    def type_at(self):
        return self.categories[self.argument(0)][self.argument(1)]

    def type_by_name(self):
        audio, pointer = self.argument(0), self.argument(1)
        name = self.cstring(pointer)
        return next(item for item in self.categories[audio] if self.cstring(self.get64(item + 8)) == name)

    def category_count(self):
        return len(self.categories[self.argument(0)])

    def category_at(self):
        pointer, index = self.argument(0), self.argument(1)
        values = self.categories[pointer]
        if index >= len(values):
            raise AssertionError('native category index out of range: ' +
                                 repr((hex(pointer), self.cstring(self.get64(pointer + 8)), index, len(values),
                                       hex(self.uc.reg_read(UC_ARM64_REG_LR)))))
        return values[index]

    def category_by_name(self):
        name = self.cstring(self.argument(1))
        return next(item for item in self.categories[self.argument(0)] if self.cstring(self.get64(item + 8)) == name)

    def get_field(self):
        return self.fields[self.argument(0)].get(self.cstring(self.argument(1)), 0)

    def resolve_unit(self):
        audio = self.argument(0)
        pairs = self.cstring(self.argument(1)).split(',')
        selection = dict(zip(pairs[::2], pairs[1::2], strict=True))
        values = [selection[self.cstring(self.get64(item + 8))] for item in self.categories[audio]
                  if self.cstring(self.get64(item + 8)) in selection]
        path = ','.join(values)
        paths, pool = self.documents[audio]
        if path in paths:
            return pool[paths[path]]
        self.continuations.append((self.uc.reg_read(UC_ARM64_REG_LR), audio))
        continuation = self.stub(self.finish_resolution)
        self.uc.reg_write(UC_ARM64_REG_LR, continuation)
        self.uc.reg_write(UC_ARM64_REG_X0, audio)
        self.uc.reg_write(UC_ARM64_REG_X0 + 1, self.string(path))
        self.uc.reg_write(UC_ARM64_REG_PC, APP_BASE + 0x202bc)
        return None

    def finish_resolution(self):
        original_return, audio = self.continuations.pop()
        result = self.argument(0)
        if not result:
            paths, pool = self.documents[audio]
            if '' not in paths:
                raise AssertionError('native category search has no parameter match')
            result = pool[paths['']]
        self.uc.reg_write(UC_ARM64_REG_LR, original_return)
        return result

    def find_subset(self):
        values, indices, count, audio = (self.argument(index) for index in range(4))
        order = struct.unpack('<' + 'I' * count, bytes(self.uc.mem_read(indices, 4 * count)))
        path = ','.join(self.cstring(self.get64(values + index * 8)) for index in order)
        self.lookup_trace.append((self.type_names[audio], path))
        paths, pool = self.documents[audio]
        return pool[paths[path]] if path in paths else 0

    def call(self, address, arguments):
        for index in range(8):
            self.uc.reg_write(UC_ARM64_REG_X0 + index, arguments[index] if index < len(arguments) else 0)
        self.uc.reg_write(UC_ARM64_REG_SP, STACK + 0x1fff0)
        self.uc.reg_write(UC_ARM64_REG_LR, RETURN)
        self.uc.emu_start(address, RETURN, count=10000000)
        if self.uc.reg_read(UC_ARM64_REG_PC) != RETURN:
            raise AssertionError('native parser instruction limit reached')
        return self.argument(0)

    def compile(self, input_device, output_device, volume, features=0, counter=0, nb_quality=False, scene='Default'):
        self.uc.mem_write(0xcd00, struct.pack('<I', 0x3000))
        self.uc.mem_write(self.symbols[(0, 'gCustScene')], scene.encode() + b'\0')
        self.uc.mem_write(0xce6c, struct.pack('<H', counter))
        self.uc.mem_write(0xccfc, bytes([int(nb_quality)]))
        attributes = struct.pack('<5IH4B', input_device, output_device, volume, 0, 0, features, 0, 0, 0, 0) + bytes(14)
        self.uc.mem_write(SCRATCH + 0x10000, attributes)
        self.uc.mem_write(SCRATCH + 0x11000, struct.pack('<IIQ', 49152, 0, SCRATCH))
        status = self.call(0x75c8, [1, SCRATCH + 0x10000, SCRATCH + 0x11000])
        if status & 0xffffffff:
            raise AssertionError('native Gen95 packer failed: ' + hex(status) + repr(self.logs[-10:]))
        capacity, used = struct.unpack('<II', bytes(self.uc.mem_read(SCRATCH + 0x11000, 8)))
        if capacity != 49152 or used != 49152:
            raise AssertionError('native Gen95 packer returned an unexpected extent')
        return bytes(self.uc.mem_read(SCRATCH, used))

    def speech_profile(self, output_device, features):
        attributes = struct.pack('<5IH4B', 0x80000004, output_device, 3, 0, 0, features, 0, 0, 0, 0) + bytes(14)
        self.uc.mem_write(SCRATCH + 0x10000, attributes)
        return self.call(0x65ec, [SCRATCH + 0x10000])
