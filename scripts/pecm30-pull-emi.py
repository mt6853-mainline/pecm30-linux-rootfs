#!/usr/bin/env python3
"""Stream a (possibly large) debugfs file off the PECM30 initramfs console."""
import importlib.util, sys, time, pathlib

SPEC = pathlib.Path(__file__).with_name("pecm30-console.py")
spec = importlib.util.spec_from_file_location("pc", SPEC)
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)

path = sys.argv[1]
out = sys.argv[2]
limit = float(sys.argv[3]) if len(sys.argv) > 3 else 180.0

c = pc.Console()
c.drain(0.3)
c.write(b"\x03")
time.sleep(0.2)
c.drain(0.2)

marker = "__EMIDONE__"
c.write(f"cat {path}\necho {marker}\n".encode())

buf = bytearray()
start = time.time()
with open(out, "wb") as fh:
    while time.time() - start < limit:
        chunk = c.read(1000)
        if not chunk:
            continue
        buf += chunk
        if marker.encode() in buf:
            break
        # flush complete data, keep a small tail for marker matching
        if len(buf) > 4096:
            fh.write(bytes(buf[:-64]))
            del buf[:-64]
    fh.write(bytes(buf))
c.close()
print("bytes:", pathlib.Path(out).stat().st_size)
