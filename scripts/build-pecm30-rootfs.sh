#!/bin/bash
set -euo pipefail

project_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
if (( $# != 3 )); then
    echo "usage: $0 <new-rootfs-directory> <base-archive> <modules-install-directory>" >&2
    exit 2
fi
target=$(realpath -m -- "$1")
archive=$(realpath -e -- "$2")
module_tree=$(realpath -e -- "$3")
kernel_out=${KERNEL_OUT:-$project_root/linux/out/second}
kernel_out=$(realpath -e -- "$kernel_out")
firmware_dir=${FIRMWARE_DIR:-}
[[ -z $firmware_dir ]] || firmware_dir=$(realpath -e -- "$firmware_dir")
touch_firmware=${TOUCH_FIRMWARE:-}
[[ -z $touch_firmware ]] || touch_firmware=$(realpath -e -- "$touch_firmware")
nvram_wifi=${NVRAM_WIFI:-}
[[ -z $nvram_wifi ]] || nvram_wifi=$(realpath -e -- "$nvram_wifi")
profile=${PROFILE:-plasma-mobile}
root_partlabel=${ROOT_PARTLABEL:-linux}
mirror=${ARCHLINUXARM_MIRROR:-https://mirror.archlinuxarm.org}
mirror=${mirror%/}
package_cache=${PACKAGE_CACHE:-$project_root/out/pecm30-rootfs/pacman-cache}
package_cache=$(realpath -m -- "$package_cache")
package_snapshot=${PACKAGE_SNAPSHOT:-}
[[ -z $package_snapshot ]] || package_snapshot=$(realpath -e -- "$package_snapshot")
case "$profile" in
    plasma-mobile|console) ;;
    *) echo "PROFILE must be plasma-mobile or console" >&2; exit 2 ;;
esac
[[ $root_partlabel =~ ^[A-Za-z0-9_-]+$ ]] || exit 2
[[ $mirror == https://* ]] || { echo "package mirror must use HTTPS" >&2; exit 2; }
(( EUID == 0 )) || { echo "use scripts/pecm30-rootfs-rootless.sh" >&2; exit 1; }
[[ ! -L $target ]] || { echo "target must not be a symlink" >&2; exit 1; }
for tool in bsdtar chroot mount umount mountpoint rsync systemctl depmod modinfo sha256sum; do
    command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 1; }
done
kernel_release=$(<"$kernel_out/include/config/kernel.release")
modules="$module_tree/lib/modules/$kernel_release"
[[ -d $modules ]] || modules="$module_tree/usr/lib/modules/$kernel_release"
[[ -s $modules/modules.dep && -s $modules/modules.alias ]] || {
    echo "matching modules_install tree is missing: $kernel_release" >&2
    exit 1
}
if grep -qx 'CONFIG_DRM_PANFROST=y' "$kernel_out/.config"; then
    grep -qx 'kernel/drivers/gpu/drm/panfrost/panfrost.ko' "$modules/modules.builtin" || {
        echo "module metadata lacks built-in panfrost" >&2
        exit 1
    }
else
    panfrost=$(find "$modules" -type f -name 'panfrost.ko*' -print -quit)
    [[ -n $panfrost ]] || { echo "module tree lacks panfrost" >&2; exit 1; }
    [[ $(modinfo -F vermagic "$panfrost") == "$kernel_release "* ]] || {
        echo "panfrost vermagic does not match $kernel_release" >&2
        exit 1
    }
fi
for option in CONFIG_EXT4_FS CONFIG_SCSI_UFSHCD CONFIG_SCSI_UFS_MEDIATEK CONFIG_BLK_DEV_SD CONFIG_DEVTMPFS CONFIG_CGROUPS CONFIG_FHANDLE CONFIG_USB_CONFIGFS_ACM CONFIG_USB_CONFIGFS_ECM; do
    grep -qx "$option=y" "$kernel_out/.config" || {
        echo "direct-root kernel requires $option=y" >&2
        exit 1
    }
done
native=0
case $(uname -m) in
    aarch64|arm64) native=1 ;;
    *)
        command -v qemu-aarch64-static >/dev/null
        [[ -r /proc/sys/fs/binfmt_misc/qemu-aarch64 ]] &&
            grep -q '^enabled$' /proc/sys/fs/binfmt_misc/qemu-aarch64 || {
                echo "qemu-aarch64 binfmt must be enabled" >&2
                exit 1
            }
        ;;
esac
archive_sha256=$(sha256sum "$archive" | awk '{print $1}')
staging_identity=$(printf '%s\n%s\n%s\n%s\n' "$archive_sha256" "$kernel_release" "$profile" "$root_partlabel")
if [[ -e $target ]]; then
    [[ ${RESUME:-0} == 1 && -f $target/.pecm30-rootfs-staging &&
        $(cat "$target/.pecm30-rootfs-staging") == "$staging_identity" ]] || {
        echo "target must be new, or use RESUME=1 with matching PECM30 staging" >&2
        exit 1
    }
fi
mkdir -p "$target" "$package_cache"
mounted=()
cleanup()
{
    status=$?
    trap - EXIT
    if declare -F in_root >/dev/null && [[ -x $target/usr/bin/gpgconf ]]; then
        in_root gpgconf --homedir /etc/pacman.d/gnupg --kill all 2>/dev/null || true
    fi
    if [[ -d $target/var/cache/pacman/pkg ]]; then
        rsync -a --no-owner --no-group --include='*.pkg.tar.*' --exclude='*' \
            "$target/var/cache/pacman/pkg/" "$package_cache/" || status=1
    fi
    for ((index=${#mounted[@]}-1; index>=0; index--)); do
        umount --lazy "${mounted[index]}" || status=1
    done
    echo "rootfs staging preserved at $target"
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
printf '%s  %s\n' "$archive_sha256" "$archive"
if [[ -n ${ROOTFS_ARCHIVE_SHA256:-} ]]; then
    printf '%s  %s\n' "$ROOTFS_ARCHIVE_SHA256" "$archive" | sha256sum --check -
fi
if [[ ! -f $target/.pecm30-rootfs-staging ]]; then
    bsdtar --numeric-owner --acls --xattrs -xpf "$archive" -C "$target"
    printf '%s\n' "$staging_identity" > "$target/.pecm30-rootfs-staging"
fi
[[ -x $target/usr/bin/pacman && -x $target/usr/lib/systemd/systemd ]] || {
    echo "input must be an Arch Linux ARM base rootfs" >&2
    exit 1
}
mkdir -p "$target"/{dev,proc,sys,run,tmp,etc/pacman.d}
chmod 1777 "$target/tmp"
rm -f "$target/etc/resolv.conf"
cp -L /etc/resolv.conf "$target/etc/resolv.conf"
printf 'Server = %s/$arch/$repo\n' "$mirror" > "$target/etc/pacman.d/mirrorlist"
mount --bind "$target" "$target"
mounted+=("$target")
mount --make-private "$target"
for api_directory in dev proc sys; do
    mount --rbind "/$api_directory" "$target/$api_directory"
    mounted+=("$target/$api_directory")
    mount --make-rprivate "$target/$api_directory"
done
mount -t tmpfs -o mode=0755,nosuid,nodev tmpfs "$target/run"
mounted+=("$target/run")
if (( ! native )); then
    install -m 0755 "$(command -v qemu-aarch64-static)" "$target/usr/bin/qemu-aarch64-static"
fi
chroot_env=(/usr/bin/env -i HOME=/root LANG=C PATH=/usr/local/sbin:/usr/local/bin:/usr/bin SYSTEMD_OFFLINE=1)
for variable in http_proxy https_proxy all_proxy no_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY NO_PROXY; do
    [[ -z ${!variable:-} ]] || chroot_env+=("$variable=${!variable}")
done
in_root()
{
    chroot "$target" "${chroot_env[@]}" "$@"
}
[[ $(in_root uname -m) == aarch64 ]] || { echo "base rootfs is not AArch64" >&2; exit 1; }
in_root /usr/bin/true
mkdir -p "$target/var/cache/pacman/pkg"
rsync -a --no-owner --no-group --include='*.pkg.tar.*' --exclude='*' \
    "$package_cache/" "$target/var/cache/pacman/pkg/"
in_root pacman-key --init
in_root pacman-key --populate archlinuxarm
packages=()
mapfile -t packages < "$project_root/scripts/configs/pecm30-rootfs-base.packages"
if [[ $profile == plasma-mobile ]]; then
    mapfile -t mobile_packages < "$project_root/scripts/configs/pecm30-rootfs-plasma-mobile.packages"
    packages+=("${mobile_packages[@]}")
fi
if in_root pacman -Qq linux-aarch64 >/dev/null 2>&1; then
    in_root pacman -R --noconfirm linux-aarch64
fi
if [[ -n $package_snapshot ]]; then
    cached_packages=()
    while read -r package_name package_version extra; do
        [[ -n $package_name ]] || continue
        [[ -n $package_version && -z $extra ]] || { echo "invalid package snapshot" >&2; exit 1; }
        matches=()
        for candidate in "$target/var/cache/pacman/pkg/$package_name-$package_version-"*.pkg.tar.*; do
            [[ -f $candidate && $candidate != *.sig ]] || continue
            matches+=("$candidate")
        done
        (( ${#matches[@]} <= 1 )) || { echo "ambiguous cached package: $package_name" >&2; exit 1; }
        if (( ${#matches[@]} == 1 )); then
            [[ -s ${matches[0]}.sig ]] || { echo "missing package signature: ${matches[0]}" >&2; exit 1; }
            cached_packages+=("/${matches[0]#"$target/"}")
        fi
    done < "$package_snapshot"
    (( ${#cached_packages[@]} > 0 )) || { echo "package cache does not match snapshot" >&2; exit 1; }
    printf '[options]\nArchitecture = aarch64\nSigLevel = Required DatabaseOptional\nLocalFileSigLevel = Required\n' \
        > "$target/run/pecm30-offline-pacman.conf"
    in_root pacman --config /run/pecm30-offline-pacman.conf -U \
        --disable-sandbox --noconfirm --needed "${cached_packages[@]}"
    in_root pacman -Q > "$target/etc/pecm30-package-versions.txt"
    diff -u <(LC_ALL=C sort "$package_snapshot") \
        <(LC_ALL=C sort "$target/etc/pecm30-package-versions.txt")
else
    in_root pacman -Syu --disable-sandbox --noconfirm --needed "${packages[@]}"
fi
in_root pacman -Q "${packages[@]}" >/dev/null || {
    echo "required rootfs package missing from installed snapshot" >&2
    exit 1
}
rm -rf "$target/usr/lib/modules"
install -d -m 0755 "$target/usr/lib/modules/$kernel_release"
rsync -aH --no-owner --no-group "$modules/" "$target/usr/lib/modules/$kernel_release/"
rm -f "$target/usr/lib/modules/$kernel_release/build" "$target/usr/lib/modules/$kernel_release/source"
depmod -b "$target" "$kernel_release"
rsync -a --chown=0:0 "$project_root/rootfs/archlinuxarm/" "$target/"
chmod 0600 "$target/etc/NetworkManager/system-connections/pecm30-usb.nmconnection"
chmod 0600 "$target/etc/NetworkManager/system-connections/pecm30-cmnet-manual.nmconnection"
install -d -m 0755 "$target/usr/lib/firmware"
if [[ -n $firmware_dir ]]; then
    rsync -a --chown=0:0 "$firmware_dir/" "$target/usr/lib/firmware/"
else
    echo "firmware: FIRMWARE_DIR not set; skipping firmware copy" >&2
fi
if [[ -n $touch_firmware ]]; then
    install -D -m 0644 "$touch_firmware" \
        "$target/usr/lib/firmware/tp/20041/FW_NF_NT36672C_BOE.img"
fi
if [[ -n $nvram_wifi ]]; then
    install -D -m 0600 "$nvram_wifi" \
        "$target/usr/lib/firmware/mediatek/mt6853/WIFI"
fi
find "$target/usr/local/bin" "$target/usr/local/sbin" -type f -name 'pecm30-*' -exec chmod 0755 {} +
printf '%s\n' pecm30 > "$target/etc/hostname"
printf '/dev/disk/by-partlabel/%s / ext4 defaults,noatime 0 1\n' "$root_partlabel" > "$target/etc/fstab"
printf 'LANG=en_US.UTF-8\n' > "$target/etc/locale.conf"
sed -i 's/^#en_US.UTF-8 UTF-8/en_US.UTF-8 UTF-8/' "$target/etc/locale.gen"
in_root locale-gen
in_root usermod -aG wheel,video,input,audio,rfkill alarm
if [[ -f $target/etc/pacman.conf ]]; then
    sed -i 's/^DownloadUser/#DownloadUser/' "$target/etc/pacman.conf"
fi
if [[ -f $target/etc/bluetooth/main.conf ]]; then
    sed -i -E 's/^#?AutoEnable=.*/AutoEnable=true/' "$target/etc/bluetooth/main.conf"
fi
install -d -m 0755 "$target/etc/sudoers.d"
printf '%%wheel ALL=(ALL:ALL) ALL\n' > "$target/etc/sudoers.d/10-pecm30-wheel"
chmod 0440 "$target/etc/sudoers.d/10-pecm30-wheel"
in_root visudo -cf /etc/sudoers
systemctl --root="$target" disable dhcpcd.service systemd-networkd.service systemd-networkd-wait-online.service pecm30-watchdog.service 2>/dev/null || true
systemctl --root="$target" enable NetworkManager.service sshd.service bluetooth.service \
    pecm30-usb-gadget.service pecm30-nvram.service \
    serial-getty@ttyGS0.service
rm -f "$target/etc/systemd/system/pecm30-watchdog.service"
# Mask systemd-vconsole-setup: on this board any tty service started with
# systemd.debug_shell= (debug-shell.service) holds flock(LOCK_EX) on
# /dev/console for its whole lifetime, which makes vconsole-setup block
# forever and the normal boot stop at "Starting Virtual Console Setup...".
# See docs/pecm30-rootfs-plasma-mobile.md (2026-12-06 entry).
systemctl --root="$target" mask pecm30-watchdog.service sleep.target suspend.target hibernate.target hybrid-sleep.target suspend-then-hibernate.target \
    systemd-vconsole-setup.service
if [[ $profile == plasma-mobile ]]; then
    [[ -f $target/usr/share/wayland-sessions/plasma-mobile.desktop ]] || {
        echo "Plasma Mobile Wayland session was not installed" >&2
        exit 1
    }
    systemctl --root="$target" enable sddm.service
    systemctl --root="$target" set-default graphical.target
else
    systemctl --root="$target" set-default multi-user.target
fi
in_root pacman -Q > "$target/etc/pecm30-package-versions.txt"
printf 'device=pecm30\nprofile=%s\nkernel_release=%s\nroot_partlabel=%s\n' \
    "$profile" "$kernel_release" "$root_partlabel" > "$target/etc/pecm30-rootfs-build-info"
sha256sum "$archive" "$kernel_out/.config" "$kernel_out/arch/arm64/boot/Image" \
    "$kernel_out/Module.symvers" >> "$target/etc/pecm30-rootfs-build-info"
[[ -z $package_snapshot ]] || sha256sum "$package_snapshot" >> "$target/etc/pecm30-rootfs-build-info"
rsync -a --no-owner --no-group --include='*.pkg.tar.*' --exclude='*' \
    "$target/var/cache/pacman/pkg/" "$package_cache/"
find "$target/var/cache/pacman/pkg" -mindepth 1 -maxdepth 1 -type f -delete
rm -f "$target/usr/bin/qemu-aarch64-static" "$target/etc/resolv.conf" "$target/var/lib/dbus/machine-id"
ln -s /run/NetworkManager/resolv.conf "$target/etc/resolv.conf"
: > "$target/etc/machine-id"
rm -f "$target/etc/ssh/ssh_host_"*
echo "prepared $profile rootfs for $kernel_release"
