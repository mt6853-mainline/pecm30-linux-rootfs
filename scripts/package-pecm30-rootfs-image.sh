#!/bin/bash
set -euo pipefail

if (( $# != 2 )); then
    echo "usage: $0 <prepared-rootfs-directory> <new-release-directory>" >&2
    exit 2
fi
(( EUID == 0 )) || { echo "use scripts/pecm30-rootfs-rootless.sh" >&2; exit 1; }
rootfs=$(realpath -e -- "$1")
output=$(realpath -m -- "$2")
[[ ! -e $output && ! -L $output ]] || { echo "release directory must be new" >&2; exit 1; }
[[ -f $rootfs/etc/pecm30-rootfs-build-info ]] || { echo "missing PECM30 rootfs build metadata" >&2; exit 1; }
case "$output/" in
    "$rootfs/"*) echo "release directory must be outside rootfs" >&2; exit 1 ;;
esac
for tool in du truncate mkfs.ext4 e2fsck img2simg zstd sha256sum blkid; do
    command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 1; }
done
free_mib=${IMAGE_MIN_FREE_MIB:-2048}
slack_percent=${IMAGE_SLACK_PERCENT:-25}
[[ $free_mib =~ ^[0-9]+$ && $slack_percent =~ ^[0-9]+$ ]] || exit 2
used_bytes=$(du -sx --block-size=1 "$rootfs" | awk 'NR == 1 {print $1}')
free_bytes=$((used_bytes * slack_percent / 100))
(( free_bytes >= free_mib * 1048576 )) || free_bytes=$((free_mib * 1048576))
required_bytes=$((used_bytes + free_bytes))
if [[ -n ${IMAGE_SIZE_GIB:-} ]]; then
    [[ $IMAGE_SIZE_GIB =~ ^[1-9][0-9]*$ ]] || exit 2
    image_bytes=$((IMAGE_SIZE_GIB * 1073741824))
    (( image_bytes >= required_bytes )) || { echo "IMAGE_SIZE_GIB too small" >&2; exit 1; }
else
    image_bytes=$(((required_bytes + 268435455) / 268435456 * 268435456))
fi
mkdir -p "$output"
raw="$output/pecm30-rootfs.ext4.img"
sparse="$output/pecm30-rootfs.ext4.sparse.img"
truncate -s "$image_bytes" "$raw"
mkfs.ext4 -q -F -L linux -m 0 -E lazy_itable_init=0,lazy_journal_init=0 -d "$rootfs" "$raw"
e2fsck -fn "$raw"
[[ $(blkid -s LABEL -o value "$raw") == linux ]]
img2simg "$raw" "$sparse"
zstd -T"${ZSTD_THREADS:-4}" -"${ZSTD_LEVEL:-10}" "$sparse" -o "$sparse.zst"
zstd -t "$sparse.zst"
cp "$rootfs/etc/pecm30-rootfs-build-info" "$output/rootfs-build-info.txt"
[[ ! -f $rootfs/etc/pecm30-package-versions.txt ]] || cp "$rootfs/etc/pecm30-package-versions.txt" "$output/package-versions.txt"
printf 'filesystem_bytes=%s\nrootfs_used_bytes=%s\n' "$image_bytes" "$used_bytes" > "$output/image-info.txt"
(
    cd "$output"
    sha256sum pecm30-rootfs.ext4.img pecm30-rootfs.ext4.sparse.img \
        pecm30-rootfs.ext4.sparse.img.zst rootfs-build-info.txt image-info.txt > SHA256SUMS
)
echo "created $output (logical filesystem size: $image_bytes bytes)"
