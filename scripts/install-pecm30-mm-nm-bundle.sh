#!/bin/sh
set -eu

if [ "${1:-}" != --execute ]; then
    printf '%s\n' 'Dry-run: install native MM/NM files only; no module loading, modem reset, service restart or data activation.'
    exit 0
fi
test "$(id -u)" = 0
python3 - <<'PY'
from pathlib import Path
serials = [token.split('=', 1)[1] for token in Path('/proc/cmdline').read_text().split()
           if token.startswith(('androidboot.serialno=', 'oplusboot.serialno='))]
if not serials or any(serial != 'PECM30TEST000001' for serial in serials):
    raise SystemExit('Target serial mismatch.')
PY
if systemctl -q is-active ModemManager || systemctl -q is-active pecm30-gsm-mux; then
    printf '%s\n' 'Stop MM explicitly; native mux must not be running during installation.' >&2
    exit 1
fi
root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
cd "$root"
sha256sum -c SHA256SUMS
test "$(modinfo -F vermagic usr/local/lib/pecm30-cellular-mm/n_gsm.ko | cut -d' ' -f1)" = "$(uname -r)"
backup=/var/lib/pecm30-cellular-mm/backups/$(date +%Y%m%dT%H%M%S)
umask 077
mkdir -p "$backup"
find usr etc -type f | while IFS= read -r relative; do
    if [ -e "/$relative" ]; then
        mkdir -p "$backup/$(dirname -- "$relative")"
        cp -a "/$relative" "$backup/$relative"
    fi
done
find usr etc -type d | while IFS= read -r relative; do
    if [ ! -d "/$relative" ]; then
        install -d -m "$(stat -c %a "$relative")" -o root -g root "/$relative"
    fi
    chown root:root "/$relative"
done
find usr etc -type f | while IFS= read -r relative; do
    install -m "$(stat -c %a "$relative")" -o root -g root "$relative" "/$relative"
done
systemctl daemon-reload
udevadm control --reload
printf 'Installed files only; backup: %s\nNative transport has NOT been started.\n' "$backup"
