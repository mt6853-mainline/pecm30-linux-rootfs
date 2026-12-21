#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
"""Replay Mesa's AFBC descriptors locally; the no-op shim never renders pixels."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path,
                        default=ROOT / "out/mesa-panfrost/runtime/opt/pecm30-gpu")
    parser.add_argument("--shim", type=Path, default=ROOT / (
        "out/mesa-panfrost/build-shim/src/panfrost/drm-shim/libpanfrost_noop_drm_shim.so"))
    parser.add_argument("--output", type=Path,
                        default=ROOT / "out/mesa-panfrost/afbc-replay-fixed")
    parser.add_argument("--rounds", type=int, default=16)
    parser.add_argument("--observe-baseline", action="store_true",
                        help="record old shader behavior without requiring it to be fixed")
    args = parser.parse_args()
    if not 1 <= args.rounds <= 100:
        parser.error("rounds must be between 1 and 100")
    bundle = args.runtime.resolve()
    shim = args.shim.resolve()
    for path in (bundle / "lib/ld-linux-aarch64.so.1", shim,
                 bundle / "bin/pecm30-gpu-render", bundle / "lib/libgallium-24.3.0.so"):
        if not path.is_file():
            parser.error("Missing replay dependency: " + str(path))
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    overrides = {
        "GBM_BACKENDS_PATH": str(bundle / "lib/gbm"),
        "MESA_LOADER_DRIVER_OVERRIDE": "panfrost",
        "GALLIUM_DRIVER": "panfrost",
        "MESA_SHADER_CACHE_DISABLE": "true",
        "PAN_GPU_ID": "9093",
        "PAN_MESA_DEBUG": "trace",
        # Use a writable, known location even if the caller has a dump override.
        "PANDECODE_DUMP_FILE": "pandecode.dump",
    }
    env = os.environ.copy()
    for name in ("LD_PRELOAD", "BIFROST_MESA_DEBUG", "NIR_DEBUG", "NIR_SKIP",
                 "MESA_GLES_VERSION_OVERRIDE", "MESA_GL_VERSION_OVERRIDE"):
        env.pop(name, None)
    env.update(overrides)
    command = ["qemu-aarch64-static", str(bundle / "lib/ld-linux-aarch64.so.1"),
               "--library-path", str(bundle / "lib"), "--preload", str(shim),
               str(bundle / "bin/pecm30-gpu-render")]
    results = []
    for index in range(args.rounds):
        directory = out / f"round-{index:02d}"
        directory.mkdir(exist_ok=False)
        with (directory / "run.log").open("w") as output:
            result = subprocess.run(command, env=env, cwd=directory,
                                    stdout=output, stderr=subprocess.STDOUT, timeout=30)
        log = (directory / "run.log").read_text()
        # The shim ignores SUBMIT, so zero-filled readback must be rejected.
        assert result.returncode == 1 and "Pixel mismatch frame=0" in log, log[-2000:]
        dumps = sorted(directory.glob("pandecode.dump.ctx-0.*"))
        assert len(dumps) == 2, (directory, dumps)
        encoded, decoded = [path.read_text() for path in dumps]
        assert "Writeback Block Format: AFBC" in encoded
        assert "Plane type: AFBC" in decoded
        assert "Compression mode: R8G8B8A8" in encoded
        assert "Compression mode: R8G8B8A8" in decoded
        shaders = [re.findall(r"^[a-f0-9]{2}(?: [a-f0-9]{2}){7}    (.*)$", text, re.M)
                   for text in (encoded, decoded)]
        assert all(shaders)
        smoothing = "POPCOUNT.i32" in decoded
        row = {"round": index, "shim_exit_code": result.returncode,
               "unexpected_line_smoothing": smoothing,
               "shader_digest": hashlib.sha256(json.dumps(shaders).encode()).hexdigest()}
        results.append(row)
    summary = {
        "method": "QEMU + Mesa no-op DRM shim; descriptor/compiler checks only",
        "hardware_rendering_tested": False,
        "environment": overrides, "command": command,
        "gallium_sha256": digest(bundle / "lib/libgallium-24.3.0.so"),
        "shim_sha256": digest(shim),
        "rounds": results,
        "unexpected_line_smoothing_count": sum(r["unexpected_line_smoothing"] for r in results),
        "distinct_shader_variants": len({r["shader_digest"] for r in results}),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    if not args.observe_baseline:
        assert summary["unexpected_line_smoothing_count"] == 0, summary
        assert summary["distinct_shader_variants"] == 1, summary
    print(f"AFBC descriptor replays: {args.rounds}; spurious smoothing: "
          f"{summary['unexpected_line_smoothing_count']}; shader variants: "
          f"{summary['distinct_shader_variants']}")
    print("Descriptor/compiler checks complete; no GPU pixels were executed or validated")


if __name__ == "__main__":
    main()
