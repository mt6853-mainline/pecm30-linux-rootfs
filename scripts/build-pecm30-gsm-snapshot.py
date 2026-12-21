#!/usr/bin/env python3
"""Build a read-only snapshot against the exact deployed n_gsm source and kernel layout."""

import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'linux/drivers/tty/n_gsm.c'
SOURCE_SHA256 = '1f56f0237a7b7d64e493362ab93b4012b6bb8cbcdc0c80a46fce6a2be7521af8'
MODULE = ROOT / 'out/pecm30-gsm-mux/module/n_gsm.ko'
MODULE_SHA256 = '6d45a1d46d341e4adec3d47169cce236e3981a45eaa35070320cfe916b78e94c'


def build(destination):
    for path, expected in ((SOURCE, SOURCE_SHA256), (MODULE, MODULE_SHA256)):
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError('deployed native GSM layout changed: ' + str(path))
    destination = destination.resolve()
    destination.relative_to(ROOT / 'out')
    destination.mkdir(mode=0o700, parents=True)
    source = SOURCE.read_text()
    declarations = ['#define NUM_DLCI 64']
    for kind, name in (('enum', 'gsm_dlci_state'), ('enum', 'gsm_dlci_mode'),
                       ('enum', 'gsm_encoding'), ('enum', 'gsm_mux_state'),
                       ('struct', 'gsm_dlci'), ('struct', 'gsm_mux')):
        match = re.search(r'^' + kind + ' ' + name + r'\s*\{.*?^};', source, re.M | re.S)
        if not match:
            raise ValueError('GSM declaration not found: ' + name)
        declaration = re.sub(r'/\*.*?\*/', '', match[0], flags=re.S)
        declaration = re.sub(r'^#define TX_SIZE[^\n]*', '', declaration, flags=re.M)
        declarations.append(declaration)
    (destination / 'gsm-layout.h').write_text('\n'.join(declarations) + '\n')
    shutil.copyfile(ROOT / 'scripts/pecm30-gsm-snapshot.c', destination / 'pecm30-gsm-snapshot.c')
    (destination / 'Makefile').write_text('obj-m := pecm30-gsm-snapshot.o\n')
    subprocess.run(['make', '-C', str(ROOT / 'linux'), 'O=' + str(ROOT / 'linux/out/second'),
                    'ARCH=arm64', 'CROSS_COMPILE=aarch64-linux-gnu-',
                    'M=' + str(destination), 'KCFLAGS=-Werror', 'modules'], check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    build(parser.parse_args().output)
