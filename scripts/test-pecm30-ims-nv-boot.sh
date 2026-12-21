set -euo pipefail
umask 077
ulimit -c 0
root=$(cd "$(dirname "$0")/.." && pwd)
work=$root/out/pecm30-ims-early-20261213
log=$root/artifacts/pecm30-ims-early-20261213
cd "$work"
test "$(sha256sum kbuild/arch/arm64/boot/Image |cut -d' ' -f1)" = db09547727426f3ce8b5c4555e92a55ba410cf9e5bf72314f5b71893c781cd73
test "$(sha256sum "$root/linux/out/second/arch/arm64/boot/Image" |cut -d' ' -f1)" = beb69d6e04aa963d67cb9634d8cab6dfa3b04c028efbe0adb7e51d285bb6dfae
export TMPDIR=$work
guest=$(mktemp -d "$work/guest.XXXXXXXX")
cd "$guest"
aarch64-linux-gnu-gcc -O2 -static -Wall -Wextra -Werror -o init "$root/scripts/tests/pecm30-ims-nv-guest.c"
printf '%s\n' 'dir /dev 0755 0 0' 'dir /sys 0755 0 0' 'dir /proc 0755 0 0' 'nod /dev/console 0600 0 0 c 5 1' 'file /init init 0700 0 0' > init.list
"$work/kbuild/usr/gen_init_cpio" init.list > init.cpio
truncate -s 224M mock.raw
sfdisk --quiet mock.raw <<'GPT'
label: gpt
size=64MiB, name=nvram
size=64MiB, name=nvdata
size=32MiB, name=nvcfg
size=8MiB, name=protect1
size=8MiB, name=protect2
size=8MiB, name=linux
size=8MiB, name=nvram2
size=8MiB, name=NVRAM
GPT
sha256sum mock.raw > disk.sha256
machine=virt,gic-version=3
options=(-cpu cortex-a76 -m 1024 -nodefaults -nic none -display none -nographic -serial stdio -monitor none -no-reboot
         -drive file=mock.raw,format=raw,if=none,id=mock,snapshot=on -device virtio-blk-device,drive=mock,serial=ims-nv-mock)
qemu-system-aarch64 -machine "$machine,dumpdtb=virt.dtb" "${options[@]}" -kernel "$work/kbuild/arch/arm64/boot/Image"
test "$(fdtget virt.dtb / compatible)" = linux,dummy-virt
fdtput -t s virt.dtb / compatible linux,dummy-virt
cp virt.dtb target.dtb
fdtput -t s target.dtb / compatible oppo,pecm30 linux,dummy-virt
for variant in target ordinary baseline; do
    kernel=$work/kbuild/arch/arm64/boot/Image
    dtb=target.dtb
    expected=0
    case $variant in
        target) expected=1;;
        ordinary) dtb=virt.dtb;;
        baseline) kernel=$root/linux/out/second/arch/arm64/boot/Image;;
    esac
    report=$log/${guest##*/}-$variant.log
    timeout 80 qemu-system-aarch64 -machine "$machine" "${options[@]}" -kernel "$kernel" -dtb "$dtb" -initrd init.cpio \
        -append "console=ttyAMA0 rdinit=/init nv_guest=$expected panic=-1 loglevel=7" >"$report" 2>&1
    grep -q 'NV-GUEST pass' "$report" || { tail -15 "$report"; exit 1; }
    test "$(grep -c "NV-GUEST floor=$expected labels=8" "$report")" = 2
    test "$(grep -c 'pecm30-nv: .*read-only before publication' "$report" || :)" = "$((expected * 10))"
    sha256sum --quiet -c disk.sha256
    echo "$variant: initial scan + rescan verified, mock disk unchanged"
done
