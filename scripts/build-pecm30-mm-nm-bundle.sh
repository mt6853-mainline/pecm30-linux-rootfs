#!/bin/sh
set -eu

root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
stage=${1:-$root/out/pecm30-mm-nm-20261208/staging}
sh "$root/scripts/build-pecm30-modemmanager-plugin.sh"
make -C "$root/linux" O=out/second ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- \
    M="$root/out/pecm30-gsm-mux/module" W=1 modules -j8
install -d "$stage/usr/local/lib/pecm30-cellular-mm" "$stage/usr/lib/ModemManager" \
    "$stage/etc/udev/rules.d" "$stage/etc/systemd/system" \
    "$stage/etc/NetworkManager/system-connections"
for helper in pecm30-gsm-mux.py pecm30-cellular-mm-worker.py pecm30-cellular-mux-prepare.py \
    pecm30-cellular-device-test.py pecm30-cellular-plan.py pecm30-modem-mux.py \
    pecm30-modem-at.py pecm30-netagent-codec.py; do
    install -m 644 "$root/scripts/$helper" "$stage/usr/local/lib/pecm30-cellular-mm/$helper"
done
install -m 644 "$root/out/pecm30-gsm-mux/module/n_gsm.ko" "$stage/usr/local/lib/pecm30-cellular-mm/n_gsm.ko"
install -m 644 "$root/out/pecm30-modemmanager/libmm-plugin-pecm30.so" "$stage/usr/lib/ModemManager/"
install -m 644 "$root/scripts/78-mm-pecm30-native.rules" "$root/scripts/80-pecm30-native-data.rules" \
    "$stage/etc/udev/rules.d/"
install -m 644 "$root/scripts/pecm30-gsm-mux.service" "$stage/etc/systemd/system/"
install -m 600 "$root/scripts/pecm30-cmnet-guarded.nmconnection" "$stage/etc/NetworkManager/system-connections/"
install -m 755 "$root/scripts/install-pecm30-mm-nm-bundle.sh" "$stage/install.sh"
cd "$stage"
manifest=../.pecm30-mm-manifest-$$
find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > "$manifest"
mv "$manifest" SHA256SUMS
printf 'Prepared %s; no device accessed, no activation or service enable performed.\n' "$stage"
