#!/usr/bin/env python3
"""Check syntax and publication hygiene for the public PECM30 snapshot."""

from fnmatch import fnmatch
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN_SUFFIXES = {
    ".a", ".bak", ".bin", ".cpio", ".dtb", ".dtbo", ".elf", ".exe", ".gz",
    ".img", ".jpg", ".jpeg", ".ko", ".o", ".orig", ".pdf", ".png", ".pyc",
    ".pyo", ".qcow2", ".raw", ".rej", ".so", ".swp", ".tar", ".webp", ".xz",
    ".zip", ".zst",
}
FORBIDDEN_GLOBS = ("*.bak-*",)
IGNORED_PARTS = {
    ".git", "__pycache__", "artifacts", "build", "device-info", "initramfs",
    "linux", "out", "reference", "work",
}

LOCAL_HOME_RE = re.compile(r"(?<![A-Za-z0-9_])/home" + r"/(?!alarm(?:/|\b)|attached\b)")
LAN_IPV4_RE = re.compile(r"(?<![0-9])192\.168\.1\.")
FILE_URL = "file:" + "//"
CAIHONG_LOCAL = "caihong-" + "mainline"


def repository_files():
    try:
        result = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=ROOT, capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        files = []
        for path in sorted(ROOT.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            if any(part in IGNORED_PARTS for part in path.relative_to(ROOT).parts):
                continue
            files.append(path)
        return files
    return [ROOT / entry for entry in result.stdout.decode().split("\0")
            if entry and (ROOT / entry).is_file()]


def shell_for(path, data):
    first = data.splitlines()[0].strip() if data else b""
    shebang = first.decode("utf-8", "replace")
    if path.suffix == ".sh":
        return "bash" if "bash" in shebang or not shebang else "sh"
    if path.suffix != "" or not first.startswith(b"#!"):
        return None
    if "python" in shebang or "perl" in shebang:
        return None
    if re.search(r"(?:^|/)(?:ba|da|k|z)?sh(?:\s|$)", shebang):
        return "bash" if "bash" in shebang else "sh"
    return None


def main():
    errors = []
    python_files = 0
    shell_files = 0
    files = repository_files()

    for path in files:
        rel = path.relative_to(ROOT)
        if any(fnmatch(path.name, pattern) for pattern in FORBIDDEN_GLOBS):
            errors.append(f"{rel}: backup file name is not allowed")
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            errors.append(f"{rel}: binary/firmware/backup file extension is not allowed")
        try:
            data = path.read_bytes()
        except OSError as error:
            errors.append(f"{rel}: cannot read: {error}")
            continue
        if b"\x00" in data:
            errors.append(f"{rel}: NUL byte / binary content is not allowed")
        if data.startswith(b"\x7fELF"):
            errors.append(f"{rel}: ELF binary is not allowed")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            errors.append(f"{rel}: non-UTF-8 file is not allowed")
            continue
        if path.suffix == ".py":
            python_files += 1
            try:
                compile(text, str(rel), "exec")
            except SyntaxError as error:
                errors.append(f"{rel}:{error.lineno}: Python syntax error: {error.msg}")
        shell = shell_for(path, data)
        if shell is not None:
            shell_files += 1
            binary = shutil.which(shell)
            if binary is None:
                errors.append(f"{rel}: required shell not found: {shell}")
            else:
                result = subprocess.run([binary, "-n", str(path)],
                                        capture_output=True, text=True)
                if result.returncode:
                    detail = result.stderr.strip().splitlines()[0] if result.stderr.strip() else "syntax error"
                    errors.append(f"{rel}: {shell} syntax check failed: {detail}")
        for lineno, line in enumerate(text.splitlines(), 1):
            if LOCAL_HOME_RE.search(line):
                errors.append(f"{rel}:{lineno}: host-specific /home path is not allowed")
            if LAN_IPV4_RE.search(line):
                errors.append(f"{rel}:{lineno}: private LAN address is not allowed")
            if FILE_URL in line:
                errors.append(f"{rel}:{lineno}: local file URL is not allowed")
            if CAIHONG_LOCAL in line:
                errors.append(f"{rel}:{lineno}: local sibling-repository path is not allowed")

    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        print(f"publication check failed: {len(errors)} issue(s)", file=sys.stderr)
        return 1
    print(f"publication check passed: {len(files)} files, "
          f"{python_files} Python, {shell_files} shell")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
