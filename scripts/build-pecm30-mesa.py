#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Build a small AArch64 Panfrost-only EGL/GLES runtime, without device access."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]
PREFIX = Path("/opt/pecm30-gpu")
SOURCES = [
    ("mesa-24.3.0.tar.xz", "mesa-24.3.0", "https://archive.mesa3d.org/mesa-24.3.0.tar.xz",
     "97813fe65028ef21b4d4e54164563059e8408d8fee3489a2323468d198bf2efc"),
    ("libdrm-2.4.123.tar.xz", "libdrm-2.4.123", "https://dri.freedesktop.org/libdrm/libdrm-2.4.123.tar.xz",
     "a2b98567a149a74b0f50e91e825f9c0315d86e7be9b74394dae8b298caadb79e"),
    ("expat-2.6.4.tar.xz", "expat-2.6.4", "https://github.com/libexpat/libexpat/releases/download/R_2_6_4/expat-2.6.4.tar.xz",
     "a695629dae047055b37d50a0ff4776d1d45d0a4c842cf4ccee158441f55ff7ee"),
    ("zlib-1.3.1.tar.gz", "zlib-1.3.1", "https://codeload.github.com/madler/zlib/tar.gz/refs/tags/v1.3.1",
     "17e88863f3600672ab49182f217281b6fc4d3c762bde361935e436a95214d05c"),
]


def call(args, log, **kwargs):
    with log.open("a") as output:
        output.write("\n" + " ".join(map(str, args)) + "\n")
        output.flush()
        subprocess.run(list(map(str, args)), stdout=output, stderr=subprocess.STDOUT,
                       check=True, **kwargs)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "out/mesa-panfrost")
    parser.add_argument("--jobs", type=int, default=12)
    args = parser.parse_args()
    out = args.output.resolve()
    for folder in ("downloads", "sources", "stage"):
        (out / folder).mkdir(parents=True, exist_ok=True)
    stage = out / "stage"
    staged_prefix = stage / PREFIX.relative_to("/")
    manifest = {"sources": {}, "gallium_drivers": ["panfrost"], "software_drivers": []}
    for filename, directory, url, expected in SOURCES:
        archive = out / "downloads" / filename
        if not archive.exists():
            temporary = archive.with_suffix(archive.suffix + ".download")
            call(["curl", "-fL", "--retry", "2", "--continue-at", "-", url,
                  "-o", temporary], out / "download.log")
            temporary.rename(archive)
        if digest(archive) != expected:
            raise RuntimeError(f"Source SHA-256 mismatch: {archive}")
        manifest["sources"][filename] = {"url": url, "sha256": expected}
        if not (out / "sources" / directory).exists():
            with tarfile.open(archive) as source:
                source.extractall(out / "sources", filter="data")
    mesa = out / "sources/mesa-24.3.0"
    patches = [ROOT / "scripts/patches" / name for name in (
        "mesa-24.3.0-glibc-c11.patch",
        "mesa-24.3.0-panfrost-shader-key-init.patch",
    )]
    for patch in patches:
        applied = subprocess.run(
            ["patch", "-R", "--dry-run", "--batch", "-p1", "-i", str(patch)],
            cwd=mesa, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if applied.returncode:
            call(["patch", "--batch", "-p1", "-i", patch], out / "patch.log", cwd=mesa)
    manifest["mesa_compat_patch_sha256"] = digest(patches[0])
    manifest["mesa_shader_key_patch_sha256"] = digest(patches[1])
    cross = out / "aarch64.ini"
    cross.write_text(f"""[binaries]
c = 'aarch64-linux-gnu-gcc'
cpp = 'aarch64-linux-gnu-g++'
ar = 'aarch64-linux-gnu-ar'
strip = 'aarch64-linux-gnu-strip'
pkg-config = 'pkg-config'
[host_machine]
system = 'linux'
cpu_family = 'aarch64'
cpu = 'aarch64'
endian = 'little'
[properties]
needs_exe_wrapper = true
sys_root = '{stage}'
pkg_config_libdir = ['{staged_prefix}/lib/pkgconfig']
""")
    env = os.environ.copy()
    env.update(CC="aarch64-linux-gnu-gcc", AR="aarch64-linux-gnu-ar",
               RANLIB="aarch64-linux-gnu-ranlib")
    print("Building target dependencies", flush=True)
    zlib = out / "sources/zlib-1.3.1"
    log = out / "build-zlib.log"
    call(["./configure", f"--prefix={PREFIX}", f"--libdir={PREFIX}/lib"], log, cwd=zlib, env=env)
    call(["make", f"-j{args.jobs}"], log, cwd=zlib, env=env)
    call(["make", f"DESTDIR={stage}", "install"], log, cwd=zlib, env=env)
    log = out / "build-expat.log"
    call(["cmake", "-S", out / "sources/expat-2.6.4", "-B", out / "build-expat", "-GNinja",
          "-DCMAKE_SYSTEM_NAME=Linux", "-DCMAKE_SYSTEM_PROCESSOR=aarch64",
          "-DCMAKE_C_COMPILER=aarch64-linux-gnu-gcc", "-DCMAKE_BUILD_TYPE=Release",
          f"-DCMAKE_INSTALL_PREFIX={PREFIX}", "-DCMAKE_INSTALL_LIBDIR=lib",
          "-DEXPAT_BUILD_EXAMPLES=OFF", "-DEXPAT_BUILD_TESTS=OFF", "-DEXPAT_BUILD_TOOLS=OFF",
          "-DEXPAT_BUILD_DOCS=OFF"], log)
    call(["cmake", "--build", out / "build-expat", f"-j{args.jobs}"], log)
    call(["cmake", "--install", out / "build-expat"], log, env=os.environ | {"DESTDIR": str(stage)})
    for name, source, options in (
        ("libdrm", out / "sources/libdrm-2.4.123", ["-Dtests=false", "-Dudev=false"]),
        ("mesa", mesa, ["-Dplatforms=[]", "-Dvulkan-drivers=[]", "-Dgallium-drivers=panfrost",
                        "-Dgles1=disabled", "-Dgles2=enabled", "-Dgbm=enabled", "-Degl=enabled",
                        "-Dglx=disabled", "-Dglvnd=disabled", "-Dshared-glapi=enabled",
                        "-Dopengl=false", "-Dllvm=disabled", "-Dvideo-codecs=[]", "-Dbuild-tests=false"]),
    ):
        build = out / ("build-" + name)
        log = out / ("build-" + name + ".log")
        if not (build / "meson-private/coredata.dat").exists():
            call(["meson", "setup", build, source, "--cross-file", cross,
                  "--prefix", PREFIX, "--libdir", "lib", "--buildtype", "release",
                  "-Dauto_features=disabled", *options], log)
        print("Compiling " + name, flush=True)
        call(["meson", "compile", "-C", build, f"-j{args.jobs}"], log)
        call(["meson", "install", "-C", build, "--destdir", stage], log)
    print("Building shader verifier and runtime bundle", flush=True)
    binaries = []
    for name in ("pecm30-gpu-render", "pecm30-gpu-scanout"):
        binary = out / name
        call(["aarch64-linux-gnu-gcc", "-O2", "-Wall", "-Wextra", "-Werror",
              "-I" + str(staged_prefix / "include"), "-I" + str(staged_prefix / "include/libdrm"),
              "-L" + str(staged_prefix / "lib"), "-Wl,-rpath-link," + str(staged_prefix / "lib"),
              ROOT / "scripts" / (name + ".c"), "-o", binary,
              "-lEGL", "-lGLESv2", "-lgbm", "-ldrm", "-lm"], out / "render-build.log")
        binaries.append(binary)
    runtime = out / "runtime"
    target = runtime / PREFIX.relative_to("/")
    (target / "bin").mkdir(parents=True, exist_ok=True)
    if (target / "lib").exists():
        shutil.rmtree(target / "lib")
    shutil.copytree(staged_prefix / "lib", target / "lib", symlinks=True, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("*.a", "pkgconfig", "cmake"))
    for binary in binaries:
        shutil.copy2(binary, target / "bin" / binary.name)
    queue = [*(target / "bin" / binary.name for binary in binaries),
             *(target / "lib").rglob("*.so*")]
    seen = set()
    while queue:
        library = queue.pop().resolve()
        if library in seen:
            continue
        seen.add(library)
        dynamic = subprocess.check_output(["aarch64-linux-gnu-readelf", "-d", str(library)], text=True)
        for needed in re.findall(r"Shared library: \[([^]]+)\]", dynamic):
            dest = target / "lib" / needed
            if not dest.exists():
                found = Path(subprocess.check_output(
                    ["aarch64-linux-gnu-gcc", "-print-file-name=" + needed], text=True).strip())
                if not found.is_file():
                    raise RuntimeError(f"Missing runtime dependency: {needed}")
                shutil.copy2(found.resolve(), dest)
            queue.append(dest)
    loader = target / "lib/ld-linux-aarch64.so.1"
    shutil.copy2(Path(subprocess.check_output(
        ["aarch64-linux-gnu-gcc", "-print-file-name=ld-linux-aarch64.so.1"], text=True).strip()).resolve(), loader)
    for binary in binaries:
        wrapper = target / "bin" / (binary.name + "-run")
        wrapper.write_text(f"""#!/bin/sh
export GBM_BACKENDS_PATH={PREFIX}/lib/gbm
export MESA_LOADER_DRIVER_OVERRIDE=panfrost
export GALLIUM_DRIVER=panfrost
export MESA_SHADER_CACHE_DISABLE=true
# AFBC passed PECM30 hardware regression with the shader-key fix.
# Preserve caller debug flags; use noafbc for an uncompressed control run.
export PAN_MESA_DEBUG="${{PAN_MESA_DEBUG-}}"
printf 'PECM30 Mesa: PAN_MESA_DEBUG=%s\\n' "$PAN_MESA_DEBUG" >&2
exec {PREFIX}/lib/ld-linux-aarch64.so.1 --library-path {PREFIX}/lib {PREFIX}/bin/{binary.name} "$@"
""")
        wrapper.chmod(0o755)
    sources = target / "share/pecm30-gpu"
    sources.mkdir(parents=True, exist_ok=True)
    for binary in binaries:
        source = ROOT / "scripts" / (binary.name + ".c")
        shutil.copy2(source, sources / source.name)
    for patch in patches:
        shutil.copy2(patch, sources / patch.name)
    for name, source in (
        ("mesa", mesa / "docs/license.rst"),
        ("libdrm", out / "sources/libdrm-2.4.123/xf86drm.c"),
        ("zlib", zlib / "README"),
        ("expat", out / "sources/expat-2.6.4/COPYING"),
    ):
        shutil.copy2(source, sources / (name + "-license.txt"))
    manifest["render_source_sha256"] = digest(ROOT / "scripts/pecm30-gpu-render.c")
    manifest["scanout_source_sha256"] = digest(ROOT / "scripts/pecm30-gpu-scanout.c")
    manifest["pan_mesa_debug_default"] = ""
    for elf in seen | {loader.resolve()}:
        if not elf.is_relative_to(runtime):
            raise RuntimeError(f"Runtime symlink escapes bundle: {elf}")
        call(["aarch64-linux-gnu-strip", "--strip-unneeded", elf], out / "strip.log")
    manifest["compiler"] = subprocess.check_output(["aarch64-linux-gnu-gcc", "--version"], text=True).splitlines()[0]
    manifest["files"] = {str(p.relative_to(runtime)): digest(p)
                         for p in runtime.rglob("*") if p.is_file() and not p.is_symlink()
                         and p != sources / "runtime-manifest.json"}
    (out / "runtime-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    shutil.copy2(out / "runtime-manifest.json", sources / "runtime-manifest.json")
    for binary in binaries:
        call(["qemu-aarch64-static", loader, "--library-path", target / "lib",
              target / "bin" / binary.name, "--help"], out / "runtime-loader-check.log")
    print("Runtime ready: " + str(runtime))


if __name__ == "__main__":
    main()
