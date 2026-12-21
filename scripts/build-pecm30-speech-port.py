#!/usr/bin/env python3
"""Build an opt-in speech-port MD candidate over the exact deployed owner/ATF source; never deploys or starts hardware."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'out/pecm30-md-owner-atf-20261210/module'
BASE_SOURCE = '315cfa33c831c6238e72628e64975109a35585ddf2e12f2218e9d2f59c851e03'
BASE_MODULE = 'fcba67455183be02ed488c59bac88af6a60349670674cac9ae15bfd9db95141a'
API_SHA = 'd42c385132446f0a71a036fe5193d47fd15b80a39ebea57e2787aab20ce1d916'
KERNEL_RELEASE = '7.3.0-00055-g3eb8974ab7f6-dirty'
CHANGED = {'handle_control_queue', 'at_dev_open', 'ccif_irqs_rearm', 'ccif_pm_idle_locked',
           'md_service_irq_thread', 'md_service_stop', 'md_loader_init', 'ccif_irqs_quiesce', 'ccif_pm_complete'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace(source, before, after):
    if source.count(before) != 1:
        raise ValueError('speech integration site changed: ' + before)
    return source.replace(before, after)


def function(source, name):
    match = re.search(r'^static [^\n;{}]*\b' + re.escape(name) + r'\s*\([^;{}]*\)\n\{', source, re.M)
    if not match:
        raise ValueError('function missing: ' + name)
    start = match.start()
    return source[start:source.index('\n}', match.end()) + 2]


def integrate(source):
    source = replace(source, '#include <linux/cdev.h>',
                     '#include <linux/cdev.h>\n#include <linux/capability.h>\n#include <linux/compat.h>\n#include <linux/miscdevice.h>\n#include <linux/unaligned.h>')
    source = replace(source, 'static void handle_control_queue(void __iomem *ccif);',
                     'static bool speech_port;\nmodule_param(speech_port, bool, 0444);\n'
                     'static void speech_receive_packet(const u8 *packet, unsigned int length);\n'
                     'static void speech_fail(int error);\n\nstatic void handle_control_queue(void __iomem *ccif);')
    source = replace(source, '\t\tcontrol_last_msg = data1;',
                     '\t\tif (speech_port && (chword & 0xffff) == 4) {\n'
                     '\t\t\tif (get_unaligned_le32(pkt + 8 + ALIGN(pkt_len, 8)) != RINGBUF_TAIL_MAGIC ||\n'
                     '\t\t\t    get_unaligned_le32(pkt + 12 + ALIGN(pkt_len, 8)) != RINGBUF_TAIL_MAGIC) {\n'
                     '\t\t\t\tspeech_fail(-EPROTO);\n\t\t\t\tkfree(pkt);\n\t\t\t\tbreak;\n\t\t\t}\n'
                     '\t\t\tspeech_receive_packet(pkt + 8, pkt_len);\n\t\t\tgoto consumed;\n\t\t}\n'
                     '\t\tcontrol_last_msg = data1;')
    control = function(source, 'handle_control_queue')
    source = source.replace(control, replace(control, '\t\trx_read += stride;', 'consumed:\n\t\trx_read += stride;'))
    source = replace(source, '\tif (at_tty_active || at_char_active)', '\tif (speech_port || at_tty_active || at_char_active)')
    source = replace(source, 'static unsigned long svc_loops, svc_rch_events, svc_q0, svc_q1, svc_q4;',
                     '#include "pecm30-speech-port.inc"\n#include "pecm30-speech-shm.inc"\n#include "pecm30-speech-call.inc"\n\nstatic unsigned long svc_loops, svc_rch_events, svc_q0, svc_q1, svc_q4;')
    source = replace(source, '\t\t!READ_ONCE(ccif_kick_pending) && kfifo_is_empty(&at_tty_tx_fifo);',
                     '\t\t!READ_ONCE(ccif_kick_pending) && kfifo_is_empty(&at_tty_tx_fifo) && !speech_busy_locked();')
    source = replace(source, '\t    !kfifo_is_empty(&at_tty_tx_fifo) ||',
                     '\t    !kfifo_is_empty(&at_tty_tx_fifo) || speech_busy_locked() ||')
    quiesce = function(source, 'ccif_irqs_quiesce')
    source = source.replace(quiesce, replace(quiesce, '\tspin_lock_irqsave(&ccif_irq_lock, flags);',
                                             '\tspeech_fail(-ENODEV);\n\tspin_lock_irqsave(&ccif_irq_lock, flags);'))
    complete = function(source, 'ccif_pm_complete')
    source = source.replace(complete, replace(complete, '\twake_up(&svc_event_wq);',
                                             '\twake_up(&svc_event_wq);\n\tif (speech_port)\n\t\twake_up_interruptible(&speech_wq);'))
    worker = function(source, 'md_service_irq_thread')
    updated = replace(worker, '\tset_freezable();',
                      '\tstruct ccif_retry speech_retry = { .budget_ms = CCIF_TX_RETRY_MS };\n\n\tset_freezable();')
    updated = replace(updated, '\t\tif (restarting) {\n\t\t\tresult = resend_runtime_query(svc_ccif);',
                      '\t\tif (restarting) {\n\t\t\tspeech_fail(-ESTALE);\n\t\t\tresult = resend_runtime_query(svc_ccif);')
    updated = replace(updated, '\t\t\tmd_exceptions++;', '\t\t\tmd_exceptions++;\n\t\t\tspeech_fail(-EIO);')
    updated = replace(updated, '\t\tfor (unsigned int index = 0; index < ARRAY_SIZE(queues); index++) {\n\t\t\tdelay = ccif_irq_drain(',
                      '\t\t{\n\t\t\tbool speech_progress;\n\t\t\tint speech_result = speech_tx_drain(&speech_progress);\n\n'
                      '\t\t\tif (speech_result && speech_result != -EAGAIN)\n\t\t\t\tspeech_fail(speech_result);\n'
                      '\t\t\tdelay = ccif_retry_timeout(&speech_retry, READ_ONCE(speech_tx_records) != 0, speech_progress);\n'
                      '\t\t\tif (delay < 0)\n\t\t\t\tspeech_fail(delay);\n\t\t\telse\n\t\t\t\ttimeout = min(timeout, delay);\n\t\t}\n'
                      '\t\tfor (unsigned int index = 0; index < ARRAY_SIZE(queues); index++) {\n\t\t\tdelay = ccif_irq_drain(')
    updated = replace(updated, 'failed:\n\tsvc_irq_fault = result;', 'failed:\n\tspeech_fail(result);\n\tsvc_irq_fault = result;')
    updated = replace(updated, '\t\tfor (unsigned int index = 0; index < ARRAY_SIZE(queues); index++) {\n\t\t\tdelay = ccif_irq_drain(',
                      '\t\tdelay = speech_call_timeout();\n\t\tif (delay < 0)\n\t\t\tspeech_fail(delay);\n'
                      '\t\telse\n\t\t\ttimeout = min(timeout, delay);\n'
                      '\t\tfor (unsigned int index = 0; index < ARRAY_SIZE(queues); index++) {\n\t\t\tdelay = ccif_irq_drain(')
    source = source.replace(worker, updated)
    source = replace(source, 'static void md_service_stop(void)\n{',
                     'static void md_service_stop(void)\n{\n\tmutex_lock(&at_tx_lock);\n\tspeech_stop();\n\tmutex_unlock(&at_tx_lock);')
    source = replace(source, '\tat_dev_exit();', '\tspeech_unregister();\n\tat_dev_exit();')
    initializer = function(source, 'md_loader_init')
    updated = replace(initializer, '\tif (service_irq && (!service ||',
                      '\tif (speech_port && (!service_irq || ctl4_reply || at_it_probe))\n\t\treturn -EINVAL;\n'
                      '\tspeech_prepare();\n\tif (service_irq && (!service ||')
    updated = replace(updated, '\t\t\tif (!md_fs_root_valid &&',
                      '\t\t\tret = speech_register();\n\t\t\tif (ret)\n\t\t\t\tgoto out_unmap;\n\t\t\tif (!md_fs_root_valid &&')
    updated = replace(updated, '\t\t\twake_up_process(svc_task);', '\t\t\tspeech_set_online();\n\t\t\twake_up_process(svc_task);')
    source = source.replace(initializer, updated)
    original = (BASE / 'pecm30-md-loader.c').read_text()
    names = set(re.findall(r'^static [^\n;{}]*\b([A-Za-z_]\w*)\s*\([^;{}]*\)\n\{', original, re.M))
    if {name for name in names if function(original, name) != function(source, name)} != CHANGED:
        raise ValueError('unexpected changes to deployed MD functions')
    return source


def build(output, compile_module=False):
    for name, expected in (('pecm30-md-loader.c', BASE_SOURCE), ('pecm30-md-loader.ko', BASE_MODULE),
                           ('pecm30-md-resource-api.h', API_SHA)):
        if digest(BASE / name) != expected:
            raise ValueError('deployed speech predecessor changed: ' + name)
    output = output.resolve()
    output.relative_to(ROOT / 'out')
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    output.mkdir(mode=0o700)
    (output / 'pecm30-md-loader.c').write_text(integrate((BASE / 'pecm30-md-loader.c').read_text()))
    shutil.copyfile(BASE / 'pecm30-md-resource-api.h', output / 'pecm30-md-resource-api.h')
    for name in ('pecm30-speech-port.inc', 'pecm30-speech-shm.inc', 'pecm30-speech-shm-core.h',
                 'pecm30-speech-shm-uapi.h', 'pecm30-speech-usip-core.h',
                 'pecm30-speech-call.inc', 'pecm30-speech-call-uapi.h', 'pecm30-speech-control-core.h'):
        shutil.copyfile(ROOT / 'scripts' / name, output / name)
    (output / 'Makefile').write_text('obj-m := pecm30-md-loader.o\n')
    metadata = {'source_predecessor': BASE_SOURCE, 'module_predecessor': BASE_MODULE,
                'default_enabled': False, 'automatic_ack': False, 'deployed': False,
                'hardware_access': False, 'kernel_release': KERNEL_RELEASE, 'business_validated': False,
                'speech_call': {'managed_claim_required': True, 'automatic_on_off': False,
                                'ack_timeout_caller_selected': True, 'matched_off_ack_required_for_index_reset': True,
                                'legacy_raw_diagnostics_available': True, 'live_parameter_updates_supported': True,
                                'live_gain_mute_supported': True, 'asynchronous_controls_require_no_ack': True,
                                'ucm_stop_complete': False, 'clean_release_supported': True,
                                'release_terminal_for_resource_generation': True,
                                'release_proves_pcm_or_route_quiet': False},
                'speech_memory': {'ccci_bytes': 53248, 'usip_ap_bytes': 196608,
                                  'usip_carveout_bytes': 393216, 'parameter_blob_bytes': 49152,
                                  'parameter_transport': 'usip', 'ccci_parameter_ioctl_supported': False,
                                  'parameter_generation_complete': False, 'modem_acceptance_proven': False},
                'changed_functions': sorted(CHANGED), 'source': {path.name: digest(path) for path in sorted(output.iterdir())}}
    if compile_module:
        if (ROOT / 'linux/out/second/include/config/kernel.release').read_text().strip() != KERNEL_RELEASE:
            raise ValueError('accepted #303 kernel build tree changed')
        subprocess.run(['make', '-C', str(ROOT / 'linux'), 'O=out/second', 'ARCH=arm64',
                        'CROSS_COMPILE=aarch64-linux-gnu-', 'W=1', 'M=' + str(output),
                        'KBUILD_EXTRA_SYMBOLS=' + str(BASE / 'Module.symvers'), 'modules'], check=True)
        module = output / 'pecm30-md-loader.ko'
        if subprocess.check_output(['modinfo', '-F', 'vermagic', str(module)], text=True).split()[0] != KERNEL_RELEASE:
            raise ValueError('speech module release mismatch')
        if subprocess.check_output(['modinfo', '-F', 'depends', str(module)], text=True).strip() != 'pecm30-md-resource-owner':
            raise ValueError('persistent resource dependency lost')
        metadata['module_sha256'] = digest(module)
    (output / 'speech-port-manifest.json').write_text(json.dumps(metadata, indent=2, sort_keys=True) + '\n')
    return metadata


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--compile', action='store_true')
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.output, arguments.compile), indent=2, sort_keys=True))
