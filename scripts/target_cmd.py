#!/usr/bin/env python3
import sys
import time
import serial

def read_until(s, pattern, timeout=4):
    start = time.time()
    buf = b""
    while time.time() - start < timeout:
        chunk = s.read(1024)
        if chunk:
            buf += chunk
            if pattern in buf:
                return buf
        time.sleep(0.05)
    return buf

def ensure_logged_in(s):
    # Check if already at prompt
    s.write(b"\n")
    time.sleep(0.2)
    buf = s.read_all()
    if b"#" in buf or b"$" in buf:
        return

    # If login is needed
    for attempt in range(3):
        if b"login:" not in buf:
            s.write(b"\x03\n\n")
            time.sleep(0.5)
            buf = s.read_all()
            if b"login:" not in buf:
                s.write(b"\n")
                buf = read_until(s, b"login:", 3)
        
        if b"login:" in buf:
            s.write(b"root\n")
            buf2 = read_until(s, b"Password:", 3)
            if b"Password:" in buf2:
                s.write(b"root\n")
                time.sleep(0.5)
                buf3 = s.read_all()
                if b"#" in buf3 or b"$" in buf3:
                    return
                # Send extra newline
                s.write(b"\n")
                time.sleep(0.2)
                buf4 = s.read_all()
                if b"#" in buf4 or b"$" in buf4:
                    return

def main():
    if len(sys.argv) < 2:
        print("Usage: target_cmd.py <cmd>")
        sys.exit(1)
    
    cmd = " ".join(sys.argv[1:])
    try:
        s = serial.Serial('/dev/ttyACM0', 115200, timeout=0.1)
    except Exception as e:
        print(f"Error opening serial: {e}")
        sys.exit(1)

    ensure_logged_in(s)

    marker = "===RET_" + str(int(time.time() * 1000)) + "==="
    full_cmd = f"\n{cmd}\necho {marker}:$?\n"
    s.write(full_cmd.encode())

    buf = ""
    start = time.time()
    ret_code = 0
    timeout = 15

    while time.time() - start < timeout:
        n = s.in_waiting
        if n:
            chunk = s.read(n).decode('utf-8', errors='replace')
            buf += chunk
            if marker in buf:
                break
        else:
            time.sleep(0.05)

    s.close()
    
    if marker in buf:
        parts = buf.split(marker + ":")
        out_part = parts[0]
        # Clean terminal escapes
        try:
            ret_code = int(parts[1].split("\n")[0].strip())
        except:
            ret_code = 0
        sys.stdout.write(out_part)
        sys.exit(ret_code)
    else:
        sys.stdout.write(buf)
        print("\n[TIMEOUT]")
        sys.exit(124)

if __name__ == "__main__":
    main()
