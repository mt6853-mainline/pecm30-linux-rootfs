#!/bin/sh
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
ramdisk=${1:-"$project_dir/ramdisk"}
output=${2:-"$project_dir/initramfs.cpio.gz"}
staging="${TMPDIR:-/tmp}/pecm30-initramfs.$$.cpio.gz"
ramdisk_real=$(readlink -f -- "$ramdisk")
output_real=$(readlink -f -- "$output")

case "$output_real" in
	"$ramdisk_real"/*)
		echo "output must not be inside ramdisk source: $output" >&2
		exit 1
		;;
esac

if [ ! -x "$ramdisk/init" ]; then
	echo "missing executable init: $ramdisk/init" >&2
	exit 1
fi

cleanup()
{
	rm -f -- "$staging"
}
trap cleanup EXIT HUP INT TERM

(
	cd "$ramdisk"
	find . -print0 | LC_ALL=C sort -z \
		| cpio --null --create --format=newc --owner=0:0 --reproducible
) | gzip -9 > "$staging"

gzip -t "$staging"
mkdir -p -- "$(dirname -- "$output")"
cp -- "$staging" "$output"
trap - EXIT HUP INT TERM
rm -f -- "$staging"

echo "created $output"
