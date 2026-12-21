#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Check the real Mesa shader-key initializers with poisoned stack storage."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tarfile


ROOT = Path(__file__).resolve().parents[1]


def declaration(source, marker):
    start = source.index(marker)
    end = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    assert source[end] == ";"
    return source[start:end + 1] + "\n"


def initializers(source):
    matches = re.findall(
        r"struct panfrost_shader_key key(?:\s*=\s*\{0\})?;"
        r"(?:\s*memset\(&key, 0, sizeof\(key\)\);)?", source)
    assert len(matches) == 2, "Expected variant-selection and precompile initializers"
    return matches


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mesa-root", type=Path, default=ROOT / "out/mesa-panfrost")
    parser.add_argument("--output", type=Path, default=ROOT / "out/mesa-panfrost/key-regression")
    args = parser.parse_args()
    mesa = args.mesa_root.resolve()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    source_root = mesa / "sources/mesa-24.3.0"
    shader_path = "src/gallium/drivers/panfrost/pan_shader.c"
    header = (source_root / "src/gallium/drivers/panfrost/pan_context.h").read_text()
    formats = (source_root / "src/util/format/u_formats.h").read_text()
    archive = mesa / "downloads/mesa-24.3.0.tar.xz"
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == (
        "97813fe65028ef21b4d4e54164563059e8408d8fee3489a2323468d198bf2efc")
    with tarfile.open(archive) as tar:
        original = tar.extractfile("mesa-24.3.0/" + shader_path).read().decode()
    patched = (source_root / shader_path).read_text()
    definitions = declaration(formats, "enum pipe_format {")
    for name in ("panfrost_fs_key", "panfrost_shader_key"):
        definitions += declaration(header, "struct " + name + " {")

    prelude = """#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
""" + definitions + """
__attribute__((noinline, noipa)) static void poison_stack(void)
{
    volatile unsigned char area[4096];
    for (unsigned i = 0; i < sizeof(area); i++) area[i] = 0xa5;
    __asm__ volatile("" : : "r"(area) : "memory");
}
"""
    summaries = []
    for label, driver, padding, expected in (
        ("original-standard", original, "standard", 1),
        ("original-all-padding-control", original, "all", 0),
        ("patched-standard", patched, "standard", 0),
    ):
        source = prelude
        for index, initializer in enumerate(initializers(driver)):
            source += f"""
__attribute__((noinline, noipa)) static void capture_{index}(unsigned char *data)
{{
    {initializer}
    memcpy(data, &key, sizeof(key));
}}
"""
        source += """
int main(void)
{
    unsigned char data[sizeof(struct panfrost_shader_key)];
    void (*captures[])(unsigned char *) = {capture_0, capture_1};
    unsigned failures = 0;
    for (unsigned n = 0; n < 2; n++) {
        poison_stack();
        captures[n](data);
        unsigned nonzero = 0;
        for (unsigned i = 0; i < sizeof(data); i++) nonzero += data[i] != 0;
        unsigned offset = offsetof(struct panfrost_shader_key, fs.line_smooth);
        printf("initializer=%u bytes=%zu nonzero=%u line_smooth_raw=%u\\n",
               n, sizeof(data), nonzero, data[offset]);
        failures += nonzero != 0;
    }
    return failures ? 1 : 0;
}
"""
        cfile = out / (label + ".c")
        cfile.write_text(source)
        # Run the target compiler's code locally under QEMU; no GPU or phone.
        binary = out / label
        command = ["aarch64-linux-gnu-gcc", "-std=gnu11", "-O2", "-Wall", "-Wextra",
                   "-Werror", "-static", "-fzero-init-padding-bits=" + padding,
                   str(cfile), "-o", str(binary)]
        subprocess.run(command, check=True)
        result = subprocess.run(["qemu-aarch64-static", str(binary)],
                                capture_output=True, text=True, timeout=10)
        (out / (label + ".log")).write_text(result.stdout + result.stderr)
        assert result.returncode == expected, (label, result.returncode, result.stdout)
        rows = re.findall(r"nonzero=(\d+) line_smooth_raw=(\d+)", result.stdout)
        assert len(rows) == 2
        assert all((int(count) != 0) == bool(expected) for count, _ in rows)
        assert all((int(raw) != 0) == bool(expected) for _, raw in rows)
        summaries.append({"case": label, "exit_code": result.returncode,
                          "output": result.stdout, "compile_command": command})
        print(label + ": " + result.stdout.strip().replace("\n", "; "))
    (out / "summary.json").write_text(json.dumps(summaries, indent=2) + "\n")
    print("PASS: original union initialization reproduces stale shader fields; "
          "both patched initializers clear the complete key")


if __name__ == "__main__":
    main()
