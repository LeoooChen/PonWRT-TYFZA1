#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
REQUIRE_IMAGE_METADATA=1
RAMFS_COPY_BIN='fw_printenv fw_setenv fwtool jsonfilter'
RAMFS_COPY_DATA='/etc/fw_env.config /usr/share/tyfza1/overlay-seed.ubifs.gz'
CI_UBIPART=ubi_device
. /lib/upgrade/tyfza1-storage.sh

tyfza1_check_sizes() {
	local slot
	slot=$(tyfza1_boot_slot) || {
		echo "UBI sysupgrade requires a valid TYFZA1 boot slot" >&2
		return 1
	}
	local ubidev=$(nand_find_ubi "$CI_UBIPART")
	local rootvol kernelvol
	rootvol=$(nand_find_volume "$ubidev" "ubi_r$slot") || return 1
	kernelvol=$(nand_find_volume "$ubidev" "ubi_k$slot") || return 1
	tyfza1_plan_storage "$ubidev" "$rootvol" "$1" &&
		tyfza1_kernel_fits "$kernelvol" "$2"
}

tyfza1_member_size() (
	set -o pipefail
	tar xOf "$1" "$2" | wc -c
)

tyfza1_archive_sizes() {
	local members board_dir
	members=$(tar tf "$1") || return 1
	board_dir=$(printf '%s\n' "$members" | awk '
		/^sysupgrade-[^\/]+\/$/ { dir = $0; count++ }
		END { if (count != 1) exit 1; print dir }') || return 1
	TYFZA1_ROOT_SIZE=$(tyfza1_member_size "$1" "${board_dir}root") || return 1
	TYFZA1_KERNEL_SIZE=$(tyfza1_member_size "$1" "${board_dir}kernel") || return 1
	[ "$TYFZA1_ROOT_SIZE" -gt 0 ] && [ "$TYFZA1_KERNEL_SIZE" -gt 0 ]
}

# A migrated unit has no ubi_Config. Older images cannot import its calibration.
tyfza1_check_storage_format() {
	local entry name migrated=0 metadata=/tmp/tyfza1-storage-image.json
	for entry in /sys/class/ubi/ubi0_12/name /sys/class/ubi/ubi0_13/name; do
		[ -f "$entry" ] || continue
		read -r name < "$entry"
		case "$name" in tyfza1_factory|tyfza1_factory_backup) migrated=1;; esac
	done
	[ "$migrated" = 1 ] || return 0
	fwtool -q -i "$metadata" "$1" || return 1
	[ "$(jsonfilter -i "$metadata" -e '@.tyfza1_storage')" = factory-v1 ] || {
		echo 'This unit requires factory-v1 firmware; restore the OEM layout before downgrading' >&2
		return 1
	}
}

platform_check_image() {
	case "$(board_name)" in
		tianyi,tyfza1|tianyi,tyfza1-2p5g) ;;
		*) echo "Unsupported TYFZA1 board" >&2; return 1 ;;
	esac
	tyfza1_check_storage_format "$1" || return 1
	# Both FIT configurations share one sysupgrade archive directory.
	nand_do_platform_check tianyi,tyfza1 "$1" || return 1
	tyfza1_archive_sizes "$1" || return 1
	tyfza1_check_sizes "$TYFZA1_ROOT_SIZE" "$TYFZA1_KERNEL_SIZE"
}

# Keep the OEM kernel/root volume IDs required by the signed FIT boot script.
nand_upgrade_prepare_ubi() {
	[ "$2" = squashfs ] || return 1
	tyfza1_check_sizes "$1" "$3" || return 1
	local ubidev=$(nand_find_ubi "$CI_UBIPART")
	local rootvol=$(nand_find_volume "$ubidev" "$CI_ROOTPART")
	local datavol=$(nand_find_volume "$ubidev" rootfs_data)
	local seed=/tmp/tyfza1-overlay-seed.ubifs
	gzip -dc /usr/share/tyfza1/overlay-seed.ubifs.gz > "$seed" || return 1
	nand_remove_ubiblock "$rootvol" || return 1
	[ -z "$datavol" ] || ubirmvol "/dev/$ubidev" -N rootfs_data || return 1
	# Clear the old image before shrinking, including on static UBI volumes.
	ubiupdatevol "/dev/$rootvol" -t || return 1
	tyfza1_resize_root "$ubidev" "$rootvol" || return 1
	tyfza1_grow_data "$ubidev" || return 1
	# Match first migration's growth limit, compression and usable capacity.
	ubiupdatevol "/dev/${ubidev}_11" "$seed" || return 1
	rm -f "$seed"
}

platform_do_upgrade() {
	# Recheck here as sysupgrade -F can bypass platform_check_image.
	tyfza1_check_storage_format "$1" || return 1
	tyfza1_archive_sizes "$1" || return 1
	tyfza1_check_sizes "$TYFZA1_ROOT_SIZE" "$TYFZA1_KERNEL_SIZE" || return 1
	local slot
	slot=$(tyfza1_boot_slot) || return 1
	CI_KERNPART="ubi_k$slot"
	CI_ROOTPART="ubi_r$slot"
	nand_do_upgrade "$1"
}
