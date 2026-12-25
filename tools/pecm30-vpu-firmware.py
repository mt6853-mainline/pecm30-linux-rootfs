import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from struct import pack, unpack_from
import subprocess

LEGACY_DIGESTS = (
    '92d65505f4d3937c7342a6438833c3fb0b0dc3a3101b29ac966c96656ab0744e',
    '32ab83956f1058d3f588472a886233bc02da1e9f0e069d737bd6357d2e825ab0',
    '788e62199afbb6eb58158fc4264e931ce1daf4c6b35a11ac5730bf68ff93d7aa',
)
DEVICE_DIGESTS = (
    '0085993e44d82063f18bd7532a81c2537724047cba745b3b81e87a7f8d26dacb',
    '6358db6d82b4ed83d02332a61f3cb2df8a8259f7b079e887c76e8835134b903d',
    '776c4a63fa1a4cb7d494e809e88dae36b81b878ae34d45a583f2e79739bbddc1',
)
BUILDS = {0x21001000: LEGACY_DIGESTS, 0x21004000: DEVICE_DIGESTS}
VECTORS = (0x7da00000, 0x7e300000)
IRAM = 0x7ff00000
IOVA_BANK = 0x300000000
CODE_START = 0x370000000
CODE_END = 0x382600000
VLM_WINDOW = (0x304000000, 0x308000000)
DATA_HOLE = (0x310000000, 0x320000000)
BOOT_DATA_START = (4 + 50 * 12 + 15) & ~15


def checked(data, offset, size):
    if not 0 <= offset <= offset + size <= len(data):
        raise ValueError('Truncated firmware range')
    return data[offset:offset + size]


def partition(directory, index, version):
    name = f'cam_vpu{index}'
    data = (directory / (name + '.img')).read_bytes()
    if sha256(data).hexdigest() != BUILDS[version][index - 1]:
        raise ValueError(f'{name}: unrecognized or mixed PECM30 firmware')
    magic, length, label = unpack_from('<II32s', data)
    if magic != 0x58881688 or label.rstrip(b'\0') != name.encode():
        raise ValueError(f'{name}: invalid partition')
    image = checked(data, 512, length)
    if unpack_from('<I', image)[0] != version:
        raise ValueError(f'{name}: unsupported image version')
    size, total, _, count, code, code_size, preloads, pre, _, algos, algo = unpack_from('<11I', image, 40)
    header = checked(image, 0, size)
    payload = checked(image, size, total)

    def table(start, entries, stride):
        return [checked(header, start + stride * row, stride) for row in range(entries)]

    return (payload, code_size, table(code, count, 20), table(pre, preloads, 64),
            table(algo, algos, 44))


def load_elf(data, start, expected_entry):
    header = checked(data, start, 52)
    entry, phoff = unpack_from('<II', header, 24)
    stride, count = unpack_from('<HH', header, 42)
    if (header[:7] != b'\x7fELF\x01\x01\x01' or unpack_from('<H', header, 18)[0] != 94
            or entry != expected_entry or stride != 32 or not 0 < count <= 128):
        raise ValueError('Unexpected Xtensa ELF header')
    segments = []
    for index in range(count):
        phdr = checked(data, start + phoff + index * stride, stride)
        kind, offset, virt, addr, length, size, flags, _ = unpack_from('<8I', phdr)
        if kind != 1:
            continue
        if addr != virt or length > size or addr + size > 2**32:
            raise ValueError('Invalid load segment')
        if not size:
            continue
        if length and start + offset + length > len(data):
            raise ValueError('Load segment exceeds ELF window')
        if any(addr < other + span and other < addr + size for _, other, span, _, _ in segments):
            raise ValueError('Overlapping ELF segments')
        segments.append((start + offset, addr, size, length, flags))
    if not any(addr <= entry < addr + length and flags & 1 for _, addr, _, length, flags in segments):
        raise ValueError('Entry outside executable segment')
    return segments


def iram_image(local, capacity, data_start=None):
    header_size = 4 + 12 * len(local)
    if data_start is None:
        data_start = header_size
    if not header_size <= data_start <= capacity:
        raise ValueError('Invalid IRAM data offset')
    header = bytearray(pack('<I', len(local)))
    content = bytearray()
    for addr, size, block in local:
        if not IRAM <= addr < addr + size <= IRAM + 0x70000:
            raise ValueError('Invalid core-local range')
        if block and len(block) != size:
            raise ValueError('Partial IRAM segment')
        position = data_start + len(content) if block else 0xffffffff
        header.extend(pack('<III', position, addr, size))
        content.extend(block)
    if data_start + len(content) > capacity:
        raise ValueError('IRAM image overflow')
    return (header.ljust(data_start, b'\0') + content).ljust(capacity, b'\0')


def boot_image(data, code_size, records, core):
    vector = VECTORS[core]
    table = [unpack_from('<5I', record)[1:] for record in records if record[0] == 0x61 + core]
    if not table:
        raise ValueError('Missing boot table')
    base = data.rfind(b'\x7fELF', 0, table[0][0])
    segments = load_elf(checked(data, 0, code_size), base, vector)
    if table != [segment[:4] for segment in segments if segment[3]]:
        raise ValueError('Boot table and program headers disagree')
    program = bytearray(0x400000)
    local = []
    for offset, addr, size, length, _ in segments:
        block = checked(data, offset, length)
        if IRAM <= addr and addr + size <= IRAM + 0x70000:
            if length:
                local.append((addr, size, block))
        elif vector <= addr and addr + size <= vector + len(program):
            program[addr - vector:addr - vector + length] = block
        else:
            raise ValueError('Boot destination outside core address space')
    return program, iram_image(local, 0x10000, BOOT_DATA_START)


def preload_image(data, code_size, rows):
    offset, entry, _, length, flags, span, _ = rows[0]
    first = entry & ~0xffff
    if flags != 1 or not span or span & 0xffff or span > 0x500000:
        raise ValueError('Invalid preload program size')
    start = data.rfind(b'\x7fELF', code_size, code_size + offset)
    segments = load_elf(data, start, entry)
    if segments[0][:4] != (code_size + offset, first, rows[0][2], length):
        raise ValueError('Preload entry and program header disagree')
    program = bytearray(span)
    local = []
    expected = []
    for pos, addr, size, count, _ in segments:
        block = checked(data, pos, count) if count else b''
        if addr >= IRAM:
            local.append((addr, size, block))
            if not count:
                continue
        elif first <= addr < addr + size <= first + span:
            program[addr - first:addr - first + count] = block
        else:
            raise ValueError('Preload segment outside program window')
        expected.append((pos - code_size, entry if addr == first else addr, size, count))
    if expected != [row[:4] for row in rows if row[1] != 0xffffffff]:
        raise ValueError('Preload records and ELF segments disagree')
    descriptors = [row for row in rows if row[1] == 0xffffffff]
    if len(descriptors) != 1:
        raise ValueError('Missing or duplicate IRAM descriptor')
    header, _, size, capacity, *_ = descriptors[0]
    if size != 4 + 12 * len(local) or not 0 < capacity <= 0x70000 or capacity & 0xfff:
        raise ValueError('Invalid IRAM descriptor')
    iram = iram_image(local, capacity)
    if checked(data, code_size + header, size) != iram[:size]:
        raise ValueError('Preload IRAM table and ELF segments disagree')
    return first, entry, program, iram


def inventory(parts, core, files):
    catalog = []
    regions = []
    for index, (data, code_size, _, preloads, algorithms) in enumerate(parts, 1):
        groups = {}
        for record in preloads:
            mask, *row, label = unpack_from('<8I32s', record)
            if mask == 0x61 + core:
                groups.setdefault(label.rstrip(b'\0').decode(), []).append(tuple(row))
        for name, rows in groups.items():
            first, entry, program, iram = preload_image(data, code_size, rows)
            end = first + len(program)
            window = 0x70000000 + core * 0x4000000
            if not window <= first < end <= window + 0x4000000:
                raise ValueError('Preload outside core window')
            if any(first < stop and start < end for start, stop in regions):
                raise ValueError('Overlapping preloads')
            prefix = f'vpu{core}-preload{len(regions)}'
            regions.append((first, end))
            files[prefix + '-program.bin'] = program
            files[prefix + '-iram.bin'] = iram
            catalog.append(dict(partition=index, name=name, entry=hex(entry), base=hex(first),
                                entry_offset=entry - first, preload_size=len(program),
                                iram_size=len(iram), prefix=prefix))
        for record in algorithms:
            mask, offset, length, label = unpack_from('<3I32s', record)
            if mask != 0x61 + core:
                continue
            elf = checked(data, offset, length)
            entry = unpack_from('<I', elf, 24)[0]
            if not VECTORS[core] + 0x400000 <= entry < VECTORS[core] + 0x900000:
                raise ValueError('Algorithm outside core library window')
            load_elf(elf, 0, entry)
            catalog.append(dict(partition=index, name=label.rstrip(b'\0').decode(),
                                entry=hex(entry), offset=offset, size=length))
    return catalog


def check_aperture(port, base, size):
    end = base + size
    if base % 4096 or size % 4096 or not IOVA_BANK <= base < end <= 1 << 34:
        raise ValueError('Unaligned or out-of-bank APU mapping')
    if port == 0x2a0 and CODE_START <= base < end <= CODE_END:
        return
    if port == 0x2a2 and VLM_WINDOW[0] <= base < end <= VLM_WINDOW[1]:
        return
    if port == 0x2a1 and all(base >= stop or end <= start for start, stop in
                             (VLM_WINDOW, DATA_HOLE, (CODE_START, CODE_END))):
        return
    raise ValueError(f'Invalid APU port or IOVA window: {port:#x} {base:#x}+{size:#x}')


def code_plan(manifest):
    windows = []
    pending = [('shared-algo', 0xb30000, 0x800000)]
    backing = []

    def reserve(name, base, size, offset, fixed):
        check_aperture(0x2a0, base, size)
        if any(base < start + length and start < base + size for start, length, *_ in windows):
            raise ValueError(f'Overlapping VPU code IOVA: {name}')
        if offset is not None:
            if (offset % 4096 or not 0 <= offset < offset + size <= 0x1b90000 or
                    (offset < 0x1357000 and offset + size > 0x1351000) or
                    any(offset < stop and start < offset + size for start, stop in backing)):
                raise ValueError(f'Invalid VPU backing: {name}')
            backing.append((offset, offset + size))
        windows.append((base, size, name, offset, fixed))

    for item in manifest:
        prefix = f'vpu{item["core"]}-'
        for name, window in item['android_windows'].items():
            offset = window['reserved_offset']
            offset = int(offset, 16) if offset is not None else None
            if window['iova34'] is not None:
                reserve(prefix + name, int(window['iova34'], 16), window['size'], offset, True)
            else:
                pending.append((prefix + name, window['size'], offset))
        for priority in range(3):
            pending.append((prefix + f'cmd{priority}', 0x2000, None))

    preload = 0x1357000
    for partition_id in (1, 2, 3):
        for item in manifest:
            for program in item['algorithms']:
                if program['partition'] != partition_id or 'preload_size' not in program:
                    continue
                base = IOVA_BANK | int(program['base'], 16)
                reserve(program['prefix'], base, program['preload_size'], preload, True)
                program['iova34'] = hex(base)
                preload += program['preload_size']
                pending.append((program['prefix'] + '-iram', program['iram_size'], preload))
                preload += program['iram_size']
    fixed_count = len(windows)
    fixed_end = max(base + size for base, size, *_ in windows)
    cursor = CODE_END
    for name, size, offset in pending:
        cursor = (cursor - size) & ~0xffff
        if cursor < fixed_end:
            raise ValueError('Insufficient dynamic CODE space')
        reserve(name, cursor, size, offset, False)
        cursor -= 4096
    print(f'Checked {fixed_count} fixed + {len(pending)} candidate dynamic M4U1 CODE windows')
    return [dict(name=name, fixed=fixed, iova34=hex(base), device_address=hex(base - IOVA_BANK),
                 size=size, reserved_offset=hex(offset) if offset is not None else None)
            for base, size, name, offset, fixed in sorted(windows)]


def check_power(android, linux):
    def read(path, node, key, kind='x'):
        value = subprocess.check_output(['fdtget', '-t', kind, path, node, key], text=True)
        return value.strip() if kind == 's' else tuple(int(word, 16) for word in value.split())

    stock_pmic = '/pwrap@10026000/mt6359-pmic/mt6359regulator/'
    main_pmic = '/soc/pwrap@10026000/pmic/regulators/'
    supplies = {
        'vvpu_6315': ('/spmi@10027000/mt6315@3/mt6315_3_regulator/3_vbuck3',
                      '/soc/spmi@10027000/pmic@3/regulators/vbuck3'),
        'vsram_apu': (stock_pmic + 'ldo_vsram_others', main_pmic + 'ldo_vsram_others'),
        'vcore': (stock_pmic + 'buck_vcore', main_pmic + 'buck_vcore'),
    }
    for name, (stock, main) in supplies.items():
        phandle, = read(android, stock, 'phandle')
        if read(android, '/apusys_power', name + '-supply') != (phandle,):
            raise ValueError(f'Unexpected Android {name} provider')
        if linux:
            for key in ('regulator-min-microvolt', 'regulator-max-microvolt'):
                if read(linux, main, key) != read(android, stock, key):
                    raise ValueError(f'{main}: different {key}')
            label = read(linux, main, 'regulator-name', 's')
            print(f'{name}: {main} ({label})')
    if linux:
        node = '/reserved-memory/vpu@b7e70000'
        if read(linux, node, 'reg') != (0, 0xb7e70000, 0, 0x1b90000) or read(linux, node, 'no-map'):
            raise ValueError('Invalid Linux VPU reservation')
        children = subprocess.check_output(['fdtget', '-l', linux, '/soc'], text=True).split()
        if 'power-controller@190f0000' in children:
            controller = '/soc/power-controller@190f0000'
            top, = read(linux, '/soc/clock-controller@10000000', 'phandle')
            domain_cells, = read(linux, controller, '#power-domain-cells')
            if domain_cells not in (0, 1):
                raise ValueError('Invalid APUSYS #power-domain-cells')
            clock_names = ['ipu-if', 'dsp']
            clock_ids = [117, 112]
            if domain_cells:
                clock_names += ['dsp1', 'dsp2', 'npupll', 'dsp1-npupll', 'dsp2-npupll']
                clock_ids += [113, 115, 111, 114, 116]
            expected = {
                'reg': (0, 0x190f0000, 0, 0x1000, 0, 0x19029000, 0, 12, 0, 0x19020000, 0, 12),
                'mediatek,spm': read(linux, '/soc/syscon@10006000', 'phandle'),
                'clocks': tuple(value for number in clock_ids for value in (top, number)),
            }
            for name, original in [('vvpu', 'vvpu_6315'), ('vsram', 'vsram_apu'), ('vcore', 'vcore')]:
                expected[name + '-supply'] = read(linux, supplies[original][1], 'phandle')
            for key, cells in expected.items():
                if read(linux, controller, key) != cells:
                    raise ValueError(f'Invalid APUSYS {key}')
            if (read(linux, controller, 'compatible', 's') != 'mediatek,mt6853-apu-power' or
                    read(linux, controller, 'reg-names', 's').split() != ['rpc', 'vcore', 'conn'] or
                    read(linux, controller, 'clock-names', 's').split() != clock_names):
                raise ValueError('Invalid APUSYS power resources')
            print('Checked Linux APUSYS RPC, gates, SPM, source clocks and regulator phandles')
        if 'iommu@19010000' in children:
            if 'power-controller@190f0000' not in children:
                raise ValueError('Missing M4U1 power controller')
            m4u = '/soc/iommu@19010000'
            if read(linux, m4u, 'compatible', 's') != 'mediatek,mt6853-iommu-apu':
                raise ValueError('Invalid M4U1 compatible')
            for key in ('reg', 'interrupts', '#iommu-cells'):
                if read(linux, m4u, key) != read(android, '/m4u@19010000', key):
                    raise ValueError(f'Invalid M4U1 {key}')
            domain = read(linux, controller, 'phandle') + (0,) * domain_cells
            if read(linux, m4u, 'power-domains') != domain:
                raise ValueError('Invalid M4U1 power domain')
            if (read(linux, m4u, 'status', 's') != 'disabled' and
                    read(linux, controller, 'status', 's') not in ('okay', 'ok')):
                raise ValueError('M4U1 enabled without APUSYS power')
            print('Checked Linux M4U1 bank 0, SPI 395 and APUSYS power domain')
    names = read(android, '/apusys_power', 'clock-names', 's').split()
    clocks = read(android, '/apusys_power', 'clocks')
    if len(clocks) != len(names) * 2 or len(set(names)) != len(names):
        raise ValueError('Unexpected APUSYS clock list')
    clock_map = dict(zip(names, zip(clocks[::2], clocks[1::2]), strict=True))
    conn, = read(android, '/syson@19020000', 'phandle')
    gates = {
        'apu_conn': (0x19020000, {1: 'ahb', 2: 'axi', 3: 'isp', 6: 'emi_26m', 7: 'vpu_udi',
                                  12: 'mnoc', 13: 'tcm', 14: 'md32', 15: 'iommu_0', 16: 'md32_32k'}),
        'apusys_vcore': (0x19029000, dict(enumerate(('ahb', 'axi', 'adl', 'qos')))),
        'apu_core0': (0x19030000, {0: 'apu', 1: 'axi_m', 2: 'jtag'}),
        'apu_core1': (0x19031000, {0: 'apu', 1: 'axi_m', 2: 'jtag'}),
    }
    for group, (address, entries) in gates.items():
        node = f'/syson@{address:x}'
        provider, = read(android, node, 'phandle')
        if read(android, node, 'reg') != (0, address, 0, 0x1000):
            raise ValueError(f'Invalid clock bank: {group}')
        for index, name in entries.items():
            if clock_map.get(f'clk_{group}_{name}_cg') != (provider, index):
                raise ValueError(f'Invalid APUSYS clock: {group} {name}')
    gate = clock_map['clk_apu_conn_iommu_0_cg']
    power = clock_map['mtcmos_scp_sys_vpu']
    if (gate != (conn, 15) or power[1] != 18 or
            read(android, '/m4u@19010000', 'clocks') != gate + power):
        raise ValueError('APUSYS and M4U1 have inconsistent gate or power clocks')
    print('Checked APUSYS supplies, 20 local gates and shared M4U1 gate/power clocks')


def check_android_dtb(path, manifest, linux=None):
    def cells(node, name):
        output = subprocess.check_output(['fdtget', '-t', 'x', path, node, name], text=True)
        return tuple(int(value, 16) for value in output.split())

    def require(node, name, *expected):
        if cells(node, name) != expected:
            raise ValueError(f'Unexpected {node} {name}')

    iommu, = cells('/m4u@19010000', 'phandle')
    require('/m4u@19010000', 'reg', 0, 0x19010000, 0, 0x1000)
    require('/m4u@19010000', 'interrupts', 0, 395, 4)
    for port, kind in enumerate(('code', 'data', 'vlm'), 0x2a0):
        require('/pseudo_m4u-vpu-' + kind, 'iommus', iommu, port)
    require('/apusys_reviser@19021000', 'iommus', iommu, 0x2a2)
    require('/apusys_power', 'reg', 0, 0x190f0000, 0, 0x1000, 0, 0x190f1000, 0, 0x1000,
            0, 0x19029000, 0, 0x1000)
    check_power(path, linux)
    first = '/vpu_core0@19030000'
    require(first, 'bin-phy-addr', 0xb7e70000)
    require(first, 'bin-size', 0x1b90000)
    require(first, 'img-head', 0x1351000)
    require(first, 'pre-bin', 0x1357000)
    require(first, 'algo', 0, 0xb30000, 0x800000)
    for item in manifest:
        core = item['core']
        node = f'/vpu_core{core}@{0x19030000 + core * 0x1000:x}'
        require(node, 'id', core)
        require(node, 'reg', 0, 0x19030000 + core * 0x1000, 0, 0x1000,
                0, 0x1d100000 + core * 0x100000, 0, 0x40000,
                0, 0x1d140000 + core * 0x100000, 0, 0x30000,
                0, 0xd190000 + core * 0x4000, 0, 0x4000)
        require(node, 'interrupts', 0, 421 + core, 4)
        require(node, 'iommus', iommu, 0x2a0)
        windows = {
            'reset-vector': (VECTORS[core], 0x100000, core * 0x400000),
            'main-prog': (VECTORS[core] + 0x100000, 0x300000, core * 0x400000 + 0x100000),
            'kernel-lib': (VECTORS[core] + 0x400000, 0x500000, 0xffffffff),
            'iram-data': (0, 0x10000, 0x1330000 + core * 0x10000),
            'work-buf': (0, 0x12000, 0xffffffff),
        }
        item['android_windows'] = {}
        for name, (addr, size, offset) in windows.items():
            require(node, name, addr, size, offset)
            item['android_windows'][name] = dict(
                size=size, iova34=hex(IOVA_BANK | addr) if addr else None,
                reserved_offset=hex(offset) if offset != 0xffffffff else None)
    plan = code_plan(manifest)
    print('Verified Android VPU windows and shared M4U port for both cores')
    return plan


def verify_log(path, parts, manifest, files, plan=None):
    expected = {}
    ordinals = Counter()

    def add(core, kind, start, data):
        expected[core, kind, ordinals[core, kind]] = start, data
        ordinals[core, kind] += 1

    for item in manifest:
        core = item['core']
        for kind, start in [('reset', core * 0x400000), ('main', core * 0x400000 + 0x100000),
                            ('iram', 0x1330000 + core * 0x10000)]:
            add(core, kind, start, files[f'vpu{core}-{kind}.bin'])
    preload = 0x1357000
    library = 0x800000
    for partition_id, part in enumerate(parts, 1):
        for item in manifest:
            core = item['core']
            for row in item['algorithms']:
                if row['partition'] != partition_id:
                    continue
                if 'prefix' in row:
                    for kind, suffix in [('program', 'program'), ('preiram', 'iram')]:
                        data = files[f"{row['prefix']}-{suffix}.bin"]
                        add(core, kind, preload, data)
                        preload += len(data)
                else:
                    data = checked(part[0], row['offset'], row['size'])
                    add(core, 'algo', library, data)
                    library += (len(data) + 15) & ~15
    if library > 0x1330000 or preload > 0x1b90000:
        raise ValueError('Merged regions exceed reserved memory')
    if plan is not None:
        mapped = sorted((int(row['reserved_offset'], 16), row['size']) for row in plan
                        if row['reserved_offset'] is not None and row['name'] != 'shared-algo')
        regions = sorted((start, len(data)) for (_, kind, _), (start, data) in expected.items()
                         if kind != 'algo')
        if mapped != regions:
            raise ValueError('M4U1 backing ranges do not match firmware regions')
    count = len(expected)
    headers = {f'header={index} version={manifest[0]["version"]}' for index in range(len(parts))}
    for line in path.read_text().splitlines():
        if 'pecm30-vpu: header=' in line:
            header = line.split('pecm30-vpu: ', 1)[1].split(' size=', 1)[0]
            if header not in headers:
                raise ValueError(f'Duplicate or mismatched header: {header}')
            headers.remove(header)
            continue
        _, marker, record = line.partition('pecm30-vpu: region ')
        if not marker:
            continue
        core, kind, ordinal, start, length, digest = record.split()
        key = int(core), kind, int(ordinal)
        if key not in expected:
            raise ValueError(f'Duplicate or unknown region: {key}')
        offset, data = expected.pop(key)
        if (int(start, 0), int(length, 0), digest) != (offset, len(data), sha256(data).hexdigest()):
            raise ValueError(f'Region position, size or digest mismatch: {key}')
    if headers:
        raise ValueError(f'Missing headers: {sorted(headers)}')
    if expected:
        raise ValueError(f'Missing regions: {list(expected)}')
    print(f'Checked {count} reserved memory regions against original partitions')


def prepare(source, output, verify=None, android_dtb=None, linux_dtb=None):
    if linux_dtb and not android_dtb:
        raise ValueError('--linux-dtb requires --android-dtb')
    with (source / 'cam_vpu1.img').open('rb') as first:
        first.seek(512)
        version = int.from_bytes(first.read(4), 'little')
    if version not in BUILDS:
        raise ValueError('Unsupported PECM30 firmware version')
    parts = [partition(source, index, version) for index in (1, 2, 3)]
    files = {}
    manifest = []
    for core, vector in enumerate(VECTORS):
        program, iram = boot_image(*parts[0][:3], core)
        catalog = inventory(parts, core, files)
        manifest.append(dict(core=core, version=hex(version), reset=hex(vector), main=hex(vector + 0x100000),
                             algorithms=catalog))
        files[f'vpu{core}-reset.bin'] = program[:0x100000]
        files[f'vpu{core}-main.bin'] = program[0x100000:]
        files[f'vpu{core}-iram.bin'] = iram
        print(f'core{core}: vector={vector:#x}, {len(catalog)} algorithms')
    plan = None
    if android_dtb:
        plan = check_android_dtb(android_dtb, manifest, linux_dtb)
    if verify:
        verify_log(verify, parts, manifest, files, plan)
    if output is None:
        return
    output.mkdir(mode=0o700)
    for name, payload in files.items():
        (output / name).write_bytes(payload)
    (output / 'layout.json').write_text(json.dumps(manifest, indent=2) + '\n')
    if plan is not None:
        (output / 'm4u1-plan.json').write_text(json.dumps(plan, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Check original PECM30 cam_vpu images offline')
    parser.add_argument('source', type=Path)
    parser.add_argument('--output', type=Path, help='New private directory for local boot images')
    parser.add_argument('--verify-log', type=Path, help='Compare all regions with one read-only probe log')
    parser.add_argument('--android-dtb', type=Path, help='Check original Android VPU and M4U layout')
    parser.add_argument('--linux-dtb', type=Path, help='Compare mainline supply providers and VPU reservation')
    args = parser.parse_args()
    prepare(args.source, args.output, args.verify_log, args.android_dtb, args.linux_dtb)
