#!/bin/sh
set -eu
tree=$1
root=$2
index=$3
key=$4
apk="$tree/staging_dir/host/bin/apk"
repo="$root/usr/share/tyfza1/kmods"
config="$(dirname "$0")/../port/configs/tyfza1-compat.config"

packages=$(awk -F= '
    NR == FNR { if ($1 ~ /^CONFIG_PACKAGE_/ && $2 == "m") wanted[$1] = 1; next }
    ($1 in wanted || $1 ~ /^CONFIG_PACKAGE_kmod-/) && $2 == "m" { print substr($1, 16) }
' "$config" "$tree/.config")
[ -n "$packages" ] || exit 0
set --
while IFS= read -r package; do
    set -- "$@" "$package"
done <<EOF
$packages
EOF

mkdir -p "$repo" "$root/lib/apk/repositories.d"
"$apk" --keys-dir "$tree" --no-network --repositories-file /dev/null \
    --arch aarch64_cortex-a55 -X "file://$index" fetch --recursive -o "$repo" "$@"
installed=$(awk -F: '/^P:/ { name=$2 } /^V:/ { print name "-" $2 ".apk" }' "$root/lib/apk/db/installed")
while IFS= read -r package; do
    rm -f "$repo/$package"
done <<EOF
$installed
EOF
(
    cd "$repo"
    "$apk" --keys-dir "$tree" mkndx --sign "$key" --output packages.adb ./*.apk
)
"$apk" --root "$root" --no-network --repositories-file /dev/null \
    -X "file://$repo/packages.adb" add --simulate "$@"
printf '%s\n' '/usr/share/tyfza1/kmods/packages.adb' > "$root/lib/apk/repositories.d/tyfza1-kmods.list"
