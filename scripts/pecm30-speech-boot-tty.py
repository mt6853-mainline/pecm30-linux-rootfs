"""Pre-MUX self-test embedded only in the cold speech runtime."""

import fcntl
import json
import os
from pathlib import Path
import select
import stat
import struct
import termios
import time
import tty
import uuid


COMMANDS = (b'AT\r\n', b'ATI\r\n', b'AT+CGMR\r\n')
PARAMETERS = Path('/sys/module/pecm30_md_loader/parameters')
OWNER = Path('/sys/module/pecm30_md_resource_owner/parameters')
DEVICE = Path('/dev/ttyCCCI0')
ENDPOINT = Path('/sys/class/tty/ttyCCCI0')
PARENT = Path('/sys/devices/platform/pecm30-modem')
BOOT = Path('/proc/sys/kernel/random/boot_id')
CMDLINE = Path('/proc/cmdline')
MUX = Path('/run/pecm30-gsm-mux/ready.json')


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def verify_response(command, data):
    lines = [line for line in bytes(data).split(b'\r\n') if line]
    echo = command[:-2]
    require(data.endswith(b'\r\n') and lines.count(echo) == lines.count(b'OK') == 1 and
            lines.index(echo) < lines.index(b'OK') and not any(
                line.startswith((b'ERROR', b'+CME ERROR:', b'+CMS ERROR:')) or
                line in {item[:-2] for item in COMMANDS if item != command} for line in lines),
            'missing or ambiguous AT echo and completion')


def loader_state(opened, sent, parameters=PARAMETERS):
    expected = dict(speech_port='Y', speech_online='Y', speech_fault='0', speech_released='N', speech_client='N',
                    ccism_hs2_seen='Y', svc_irq_active='Y', md_exceptions='0', md_src_error='0', svc_irq_fault='0',
                    svc_pm_fault='0', fs_write_inplace='0', at_tty_enable='Y', at_char_active='N',
                    at_tty_active='Y' if opened else 'N', at_tty_tx_pending='0', at_tty_tx_records='0',
                    at_tty_tx_sent_bytes=str(sent), at_tty_tx_fault='0', at_tty_tx_cancelled_bytes='0')
    for key, value in expected.items():
        require((parameters / key).read_text().strip() == value, 'unexpected cold speech state: ' + key)
    return parameters.parent.stat().st_ino


def exchange(descriptor, check, timeout=2):
    discipline = fcntl.ioctl(descriptor, termios.TIOCGETD, bytes(4))
    require(struct.unpack('i', discipline) == (0,), 'MUX or other TTY discipline already active')
    fcntl.ioctl(descriptor, termios.TIOCEXCL)
    tty.setraw(descriptor, termios.TCSANOW)
    sent = 0
    for command in COMMANDS:
        check(True, sent)
        require(os.write(descriptor, command) == len(command), 'short TTY submission; no replay')
        sent += len(command)
        deadline = time.monotonic() + timeout
        data = bytearray()
        while (remaining := deadline - time.monotonic()) > 0:
            if not select.select([descriptor], [], [], remaining)[0]:
                break
            try:
                received = os.read(descriptor, 8192)
            except BlockingIOError:
                continue
            require(received and len(data) + len(received) <= 32768, 'closed or oversized TTY response')
            data.extend(received)
        verify_response(command, data)
        check(True, sent)
    return sent


def binding(opened, sent):
    boot = BOOT.read_text().strip()
    serials = [token.partition('=')[2] for token in CMDLINE.read_text().split()
               if token.startswith(('androidboot.serialno=', 'oplusboot.serialno='))]
    require(str(uuid.UUID(boot)) == boot and os.geteuid() == 0 and serials == ['PECM30TEST000001'] and
            not os.path.lexists(MUX) and not list(DEVICE.parent.glob('gsmtty*')), 'not the unclaimed target')
    generation = (OWNER / 'generation').read_text().strip()
    require(generation.isascii() and generation.isdecimal() and 0 < int(generation) <= 0x7fffffff and
            str(int(generation)) == generation, 'invalid owner generation')
    for directory, values in ((OWNER, dict(available='Y', pinned='Y', client_ready='Y', release_attempted='N',
                                          last_error='0', fault_events='0')),
                              (PARAMETERS, dict(resource_generation=generation, speech_epoch='1', ims_stop_stage='0',
                                                ims_stop_error='0', ims_stop_enabled='Y', svc_pm_preparing='N',
                                                svc_pm_noirq='N', svc_pm_suspended='N'))):
        for key, value in values.items():
            require((directory / key).read_text().strip() == value, 'unexpected provider state: ' + key)
    provider = loader_state(opened, sent, PARAMETERS)
    return f'{boot}:{serials[0]}:{OWNER.parent.stat().st_ino}:{provider}:{generation}'


def startup(log):
    identity = binding(False, 0)
    info = DEVICE.lstat()
    require(stat.S_ISCHR(info.st_mode) and not info.st_uid and not info.st_mode & 0o002 and
            (ENDPOINT / 'device').resolve(strict=True) == PARENT and
            (ENDPOINT / 'dev').read_text().strip() == f'{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}',
            'unexpected physical AT endpoint')

    def check(opened, sent):
        require(identity == binding(opened, sent) and os.path.samestat(info, DEVICE.lstat()), 'TTY owner changed')

    with Path(log).open('x', encoding='ascii') as evidence:
        descriptor = os.open(DEVICE, os.O_RDWR | os.O_NOCTTY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            require(os.path.samestat(info, os.fstat(descriptor)), 'TTY replaced during open')
            sent = exchange(descriptor, check)
            fcntl.ioctl(descriptor, termios.TIOCNXCL)
        finally:
            os.close(descriptor)
        check(False, sent)
        json.dump(dict(transport='ttyCCCI0', binding=identity, completed=len(COMMANDS), tty_tx_sent=sent,
                       released=True), evidence)
        evidence.write('\n')
