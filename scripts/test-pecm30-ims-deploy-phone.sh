#!/usr/bin/env bash
set -euo pipefail
source out/pecm30-ims-lhif-live-20261213/session.sh
normal=$(cat "$logs/normal-id.txt")
package=out/pecm30-ims-smsqueue-20261213/stage-v1
anchors=$package/delta-v1/evidence/live.json
test "$(sha256sum "$anchors" | cut -d' ' -f1)" = d05dd05a68ecaa1e8627fc332bba6bd214a7c72be5a45ea10828fe9542411eb7
files=$(jq -er 'keys | select(length == 74) | map(ltrimstr("/") | @sh) | join(" ")' "$anchors")
python3 -IB scripts/build-pecm30-ims-smsqueue.py --verify-only
usb
runner=$(cat <<'RUNNER'
set -eu
umask 077
cd /run
test "$(stat -Lc %i /proc/self/ns/net)" != "$1"
for node in /sys /run/dbus /run/netns /dev/snd /dev/gsmtty1 /dev/mem /dev/net/tun /var/lib; do
    test ! -e "$node"
done
echo root:x:0:0:root:/run:/bin/sh >/etc/passwd
printf 'root:x:0:\naudio:x:995:\n' >/etc/group
dbus-uuidgen >/etc/machine-id
tar --no-same-owner -ixpf -
mkdir /var/lib
env -i PATH=/usr/bin:/usr/sbin LC_ALL=C /usr/bin/python3 -IB tests/pecm30-ims-deploy-phone.py --prestage
env -i PATH=/usr/bin:/usr/sbin LC_ALL=C /usr/bin/python3 -IB tests/pecm30-ims-admission-proof.py --inside -v
exec env -i PATH=/usr/bin:/usr/sbin LC_ALL=C /usr/bin/python3 -IB tests/pecm30-ims-deploy-phone.py
RUNNER
)
quoted=$(printf %s "$runner" | base64 -w0)
tar --owner=0 --group=0 -cf - -C "$package/.." stage-v1 -C "$PWD/scripts" pecm30-ims-admission.py \
    pecm30-ims-prestage.py tests/pecm30-ims-admission-proof.py tests/pecm30-ims-deploy-phone.py |
    device "$normal" "set -euo pipefail; ulimit -c 0; test \"\$(getent group audio | cut -d: -f3)\" = 995;
        before=\$(stat -Lc %i /proc/self/ns/net);
        { cat; sudo -n /usr/bin/tar -C / --no-recursion --transform='s,^,model/,' -cf - -- $files; } |
        unshare -Ur --map-auto bwrap --perms 0755 --tmpfs / --cap-add CAP_CHOWN --cap-add CAP_FOWNER --cap-add CAP_FSETID \
        --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/bin /bin --proc /proc --dev /dev \
        --unshare-pid --unshare-net --unshare-ipc --unshare-uts --new-session --die-with-parent \
        --dir /run --dir /etc --dir /var --dir /tmp --clearenv --setenv PATH /usr/bin --setenv LC_ALL C \
        /usr/bin/timeout -k 2 60 /usr/bin/sh -ec \"\$(printf %s '$quoted' | base64 -d)\" runner \"\$before\""
