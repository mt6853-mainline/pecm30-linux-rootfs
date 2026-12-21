#!/usr/bin/env bash
set -euo pipefail
umask 077
ulimit -c 0
if (( $# )); then
    echo 'Read-only IMS check; no arguments accepted.' >&2
    exit 2
fi

cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
source out/pecm30-ims-setlive-20261214/session.sh
receipts=artifacts/pecm30-ims-prefix-sync-20261214
installed=$(cat "$logs/masked-id.txt")
[[ $installed =~ ^[0-9a-f-]{36}$ ]]
(cd "$receipts"; sha256sum --quiet -c SHA256SUMS)
usb
current=$(remote 'cat /proc/sys/kernel/random/boot_id')
[[ $current =~ ^[0-9a-f-]{36}$ && $current != "$installed" ]]
verify_stage "$current"
grep -v '  timeline.py' "$receipts/files.sha256" |
    device "$current" "sudo -n sh -ec 'cd /var/lib && sha256sum --quiet -c -'"
device "$current" "$py - --boot $current --installed-from $installed" <scripts/pecm30-ims-registered-check.py
