"""Execute configSpeechInfo from the pinned handset HAL with explicit external object and I/O fixtures."""

import importlib.util
from pathlib import Path
import struct


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('speech_info_native_loader',
                                            ROOT / 'scripts/tests/pecm30-speech-parser-reference.py')
LOADER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LOADER)
HAL = ROOT / 'artifacts/pecm30-ims-speech-20261210/vendor/audio.primary.mt6853.so'
HAL_SHA = 'f113d81a3880944ac1e8af052af469870046aeb44b92bf020c88dc810f57eb95'


class InfoReference(LOADER.ParserReference):
    def __init__(self):
        self.uc = LOADER.Uc(LOADER.UC_ARCH_ARM64, LOADER.UC_MODE_ARM)
        for address, size in ((LOADER.HEAP, 0x1000000), (LOADER.STUBS, 0x10000),
                              (LOADER.STACK, 0x20000), (LOADER.SCRATCH, 0x40000),
                              (LOADER.RETURN, 0x1000), (LOADER.TLS, 0x1000)):
            self.uc.mem_map(address, size)
        self.uc.reg_write(LOADER.UC_ARM64_REG_TPIDR_EL0, LOADER.TLS)
        self.heap_cursor = LOADER.HEAP
        self.callbacks = {}
        self.allocations = {}
        self.import_names = {}
        self.continuations = []
        self.logs = []
        self.symbols = {}
        self.load(HAL, 0, HAL_SHA)
        self.uc.hook_add(LOADER.UC_HOOK_CODE, self.dispatch,
                         begin=LOADER.STUBS, end=LOADER.STUBS + 0xffff)
        self.driver = self.allocate(4096)
        self.vtable = self.allocate(2048)
        self.messenger = self.allocate(256)
        self.messenger_vtable = self.allocate(256)
        self.smartpa = self.allocate(1024)
        self.opendsp = self.allocate(1024)
        self.enhancement = self.allocate(256)
        self.put64(self.driver, self.vtable)
        self.put64(self.driver + 456, self.messenger)
        self.put64(self.messenger, self.messenger_vtable)
        self.put64(self.messenger_vtable + 104, 0x17c028)
        self.install(0x14f118, lambda: self.opendsp)
        self.install(0x199568, lambda: 0)
        self.install(self.symbols[(0, '_ZN7android22AudioSmartPaController11getInstanceEv')], lambda: self.smartpa)
        self.install(0x15b7ec, lambda: self.config.smartpa_echo_ref)
        self.install(0x1ae5c4, lambda: self.enhancement)
        self.put64(self.vtable + 1008, self.stub(self.copy_parameters))
        self.put64(self.vtable + 808, self.stub(self.general_parameters))
        self.put64(self.vtable + 744, self.stub(lambda: self.config.enhancement))
        self.parameter_calls = 0
        self.events = []
        self.properties = {}
        self.send_status = 0
        self.parser = self.allocate(128)
        self.parser_vtable = self.allocate(128)
        self.put64(self.parser, self.parser_vtable)
        self.put64(self.parser_vtable + 40, self.stub(lambda: self.event('parser-load', self.argument(1))))
        self.install(0x178074, lambda: self.parser)
        self.install(0x2aa57c, lambda: 0)
        self.install(0x2aa380, lambda: 0)
        self.install(0x2b1500, self.set_property)
        self.put64(self.vtable + 816, 0x165fec)
        self.put64(self.vtable + 880, self.stub(self.send_payload))
        self.put64(self.vtable + 872, self.stub(self.send_mailbox))
        for offset, name in ((1000, 'update-parameters'), (912, 'after-on'),
                              (736, 'off-request-cleanup'), (920, 'off-ack-cleanup')):
            self.put64(self.vtable + offset, self.stub(lambda name=name: self.event(name)))
        self.put64(self.messenger_vtable + 72, self.stub(lambda: self.event('reset-indices')))
        self.put64(self.driver + 472, self.allocate(256))

    def event(self, name, *values):
        self.events.append((name, *values))
        return 0

    def set_property(self):
        self.properties[self.cstring(self.argument(0))] = self.argument(1) & 0xffffffff
        return 0

    def send_payload(self):
        self.event('payload', self.argument(2), self.argument(3),
                   bytes(self.uc.mem_read(self.argument(4), self.argument(5))))
        return self.send_status

    def send_mailbox(self):
        self.event('mailbox', self.argument(2), self.argument(3), self.argument(4))
        return self.send_status

    def import_call(self, name):
        if name == 'mmqos_scen_change':
            return self.event('mmqos', self.argument(0), self.argument(1))
        if name == 'clock_gettime':
            self.uc.mem_write(self.argument(1), struct.pack('<qq', 1, 0))
            return 0
        if name == 'aee_system_warning':
            return self.event('warning')
        return super().import_call(name)

    def copy_parameters(self):
        self.parameter_calls += 1
        self.uc.mem_write(self.argument(1), struct.pack('<I', self.receipt.length))
        self.uc.mem_write(self.argument(2), struct.pack('<I', self.receipt.write_index))
        return 0

    def general_parameters(self):
        debug = self.argument(1)
        source, count = (3116, 32) if debug else (3090, 24)
        self.uc.mem_write(self.argument(2), self.parameters[source:source + count])
        return 0

    def configure(self, config, receipt, parameters):
        self.config, self.receipt, self.parameters = config, receipt, parameters
        for offset, value in ((608, config.application), (184, config.loopback_flags),
                              (712, config.loopback_delay)):
            self.uc.mem_write(self.driver + offset, bytes([value]))
        for offset, value in ((620, config.output_device), (24, config.mute_info)):
            self.uc.mem_write(self.driver + offset, struct.pack('<I', value))
        self.uc.mem_write(self.smartpa + 480, struct.pack('<I', 2 if config.dual_smartpa else 1))
        for offset in (60, 64):
            self.uc.mem_write(self.smartpa + offset, struct.pack('<I', config.smartpa_delay_us))
        self.call(0x170574, [self.driver, config.sample_rate])
        self.parameter_calls = 0
        status = self.call(0x165fec, [self.driver, LOADER.SCRATCH])
        if status or self.parameter_calls != 1:
            raise AssertionError('native speech info did not complete exactly one parameter-copy fixture')
        return bytes(self.uc.mem_read(LOADER.SCRATCH, 128))

    def on(self):
        self.events.clear()
        status = self.call(0x16c620, [self.driver, 0]) & 0xffffffff
        return status, list(self.events)

    def off(self):
        self.events.clear()
        status = self.call(0x16cac8, [self.driver, 0]) & 0xffffffff
        return status, list(self.events)

    def ack(self, message_id, pending, param16=0, param32=0):
        self.events.clear()
        self.uc.mem_write(self.driver + 744, struct.pack('<H', pending))
        self.uc.mem_write(LOADER.SCRATCH, struct.pack('<BBHHHI', 0, 0, message_id, param16, 0, param32) + bytes(20))
        self.call(0x168734, [self.driver, LOADER.SCRATCH])
        return {'pending': struct.unpack('<H', bytes(self.uc.mem_read(self.driver + 744, 2)))[0],
                'modem_status': struct.unpack('<I', bytes(self.uc.mem_read(self.driver + 496, 4)))[0],
                'events': list(self.events)}
