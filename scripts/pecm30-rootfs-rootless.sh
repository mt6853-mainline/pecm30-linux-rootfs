#!/bin/bash
set -euo pipefail

project_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
if (( $# == 0 )); then
    echo "usage: $0 scripts/<rootfs-script> [arguments...]" >&2
    exit 2
fi
if (( EUID == 0 )); then
    exec "$@"
fi
user_name=$(id -un)
outer_uid=$(id -u)
outer_gid=$(id -g)
read -r subordinate_uid_start subordinate_uid_count < <(
    awk -F: -v user="$user_name" '$1 == user { print $2, $3; exit }' /etc/subuid
)
read -r subordinate_gid_start subordinate_gid_count < <(
    awk -F: -v user="$user_name" '$1 == user { print $2, $3; exit }' /etc/subgid
)
if (( subordinate_uid_count < 65536 || subordinate_gid_count < 65536 )); then
    echo "rootless builds require 65536 subordinate UIDs/GIDs" >&2
    exit 1
fi
cd "$project_root"
exec unshare --user \
    --map-users "0:$outer_uid:1" --map-users "1:$subordinate_uid_start:65536" \
    --map-groups "0:$outer_gid:1" --map-groups "1:$subordinate_gid_start:65536" \
    --mount --propagation private --kill-child --fork "$@"
