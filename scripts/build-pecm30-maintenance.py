#!/usr/bin/env python3
"""Bundle existing AArch64 filesystem tools with their shared libraries for rescue."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rootfs", type=Path)
    parser.add_argument("f2fs_package", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output must be new")
    args.output.mkdir(parents=True)
    binary_dir = args.output / "bin"
    library_dir = args.output / "lib"
    binary_dir.mkdir()
    library_dir.mkdir()
    roots = [args.f2fs_package / "usr", args.rootfs / "usr"]
    pending = []
    for name in ("fsck.f2fs", "resize.f2fs", "mkfs.f2fs", "zstd", "e2fsck", "resize2fs", "partx", "sha256sum"):
        source = next(root / "bin" / name for root in roots if (root / "bin" / name).is_file())
        destination = binary_dir / name
        shutil.copy2(source, destination)
        pending.append(destination)
    pending_names = ["ld-linux-aarch64.so.1"]
    while pending or pending_names:
        if pending:
            source = pending.pop()
            dynamic = subprocess.check_output(["aarch64-linux-gnu-readelf", "-d", source], text=True)
            pending_names.extend(re.findall(r"Shared library: \[([^]]+)\]", dynamic))
        else:
            name = pending_names.pop()
            destination = library_dir / name
            if destination.exists():
                continue
            source = next(root / "lib" / name for root in roots if (root / "lib" / name).is_file())
            shutil.copy2(source, destination)
            pending.append(destination)
    manifest = {}
    for source in sorted(args.output.rglob("*")):
        if source.is_file():
            manifest[str(source.relative_to(args.output))] = hashlib.sha256(source.read_bytes()).hexdigest()
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    archive = args.output.with_suffix(".tar")
    if archive.exists():
        parser.error("archive already exists")
    with tarfile.open(archive, "w") as stream:
        stream.add(args.output, arcname="maint")
    print(archive)


if __name__ == "__main__":
    main()
