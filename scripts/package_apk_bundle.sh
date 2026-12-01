#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Keep the build's signed indexes intact. No private keys or foreign kmods.
set -eu
tree=$(realpath "$1")
out=$(realpath "$2")
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
repo=$stage/tyfza1-apk
mkdir "$repo"
(cd "$out" && sha256sum sysupgrade.bin) > "$repo/firmware.sha256"
for feed in target base luci packages routing telephony video; do
	case "$feed" in
		target) src=$tree/bin/targets/rtl9617c/generic/packages ;;
		*) src=$tree/bin/packages/aarch64_cortex-a55/$feed ;;
	esac
	set -- "$src"/*.apk
	if [ ! -f "$1" ]; then
		case "$feed" in target|base|luci|packages) echo "Missing build feed: $feed" >&2; exit 1;; esac
		continue
	fi
	mkdir "$repo/$feed"
	cp "$src/packages.adb" "$@" "$repo/$feed/"
	printf '/tmp/tyfza1-apk/%s/packages.adb\n' "$feed" >> "$repo/repositories.list"
done
tar -czf "$out/tyfza1-apk.tar.gz" -C "$stage" tyfza1-apk
