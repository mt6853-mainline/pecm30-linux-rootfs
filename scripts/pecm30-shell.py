#!/usr/bin/env python3
import socket
import sys
import time

def run_cmd(cmd, timeout=5.0):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect(("192.168.42.1", 23))

    tag = f"===END_OF_CMD_{int(time.time()*1000)}==="
    payload = f"{cmd}\necho '{tag}'\n"
    s.sendall(payload.encode("utf-8"))

    buf = b""
    start = time.time()
    while time.time() - start < timeout:
        try:
            chunk = s.recv(8192)
            if not chunk:
                break
            buf += chunk
            if tag.encode("utf-8") in buf:
                break
        except socket.timeout:
            break

    s.close()
    text = buf.decode("utf-8", errors="replace")
    # Clean output between prompt and tag
    lines = text.splitlines()
    cleaned = []
    started = False
    for line in lines:
        if tag in line:
            break
        if "pecm30 #" in line:
            started = True
            cleaned.append(line)
        elif started:
            cleaned.append(line)
    return "\n".join(cleaned) if cleaned else text

if __name__ == "__main__":
    cmd = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "uname -a"
    print(run_cmd(cmd))
