#!/bin/bash
set -euo pipefail
umask 077
ulimit -c 0
cd "$(dirname "$0")/.."
variant=ifdown
if [[ $# == 1 && $1 == --cutoff ]]; then
    variant=cutoff
elif [[ $# == 1 && $1 == --interlock ]]; then
    variant=interlock
elif [[ $# == 1 && $1 == --vops-gate ]]; then
    variant=vops-gate
elif [[ $# != 0 ]]; then
    exit 2
fi
package=$PWD/out/pecm30-ims-$variant-20261214/stage-v1
if [[ $variant == vops-gate ]]; then
    python3 -IB scripts/build-pecm30-ims-regrant.py --vops-gate --verify-only > /dev/null
else
    python3 -IB "scripts/build-pecm30-ims-$variant.py" --verify-only > /dev/null
fi
tar --owner=0 --group=0 -cf - -C scripts/tests pecm30-ims-listener.py \
    -C "$package" pecm30-ims-admission.py -C delta-v1 delta.json \
    isolated/{pecm30-ims-netagent,pecm30-ims-private,pecm30-netagent-codec}.py |
    unshare -Ur bwrap --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib /lib64 --symlink usr/bin /bin \
        --proc /proc --dev /dev --unshare-all --uid 0 --gid 0 --cap-add CAP_SYS_ADMIN --new-session --die-with-parent \
        --tmpfs /run --tmpfs /var/lib --clearenv --setenv PATH /usr/bin --setenv LC_ALL C --setenv PECM30_MOCK listener-only \
        /usr/bin/timeout -k 1 15 /usr/bin/sh -ec 'cd /run; tar -xf -; exec python3 -IB pecm30-ims-listener.py'
