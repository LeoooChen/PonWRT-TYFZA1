#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only

tyfza1_parse_slot() {
	printf '%s\n' "$1" | awk '
		{
			while (length($0)) {
				sub(/^[[:space:]]+/, "")
				if ($0 == "") break
				if (!match($0, /^([^"[:space:]]|"[^"]*")+/)) {
					invalid = 1
					exit
				}
				arg = substr($0, 1, RLENGTH)
				$0 = substr($0, RLENGTH + 1)
				if (arg == "--") break
				if (arg !~ /^tyfza1[.]slot=/) continue
				if (arg !~ /^tyfza1[.]slot=[01]$/ || (slot != "" && slot != arg)) {
					invalid = 1
					exit
				}
				slot = arg
			}
		}
		END { if (invalid || slot == "") exit 1; print substr(slot, length(slot)) }'
}

tyfza1_boot_slot() {
	local cmdline
	read -r cmdline < /proc/cmdline && tyfza1_parse_slot "$cmdline"
}

tyfza1_find_volume() {
	local path
	for path in /sys/class/ubi/"$1"_*/name; do
		[ -f "$path" ] || continue
		[ "$(cat "$path")" = "$2" ] || continue
		path=${path%/name}
		echo "${path##*/}"
		return 0
	done
	return 1
}

tyfza1_kernel_fits() {
	local path="/sys/class/ubi/$1" bytes="$2" reserved leb capacity
	reserved=$(cat "$path/reserved_ebs") || return 1
	leb=$(cat "$path/usable_eb_size") || return 1
	capacity=$((reserved * leb))
	[ "$capacity" -le 6291456 ] || capacity=6291456
	[ "$bytes" -gt 0 ] && [ "$bytes" -le "$capacity" ] || {
		echo "Kernel image is $bytes bytes; $1 accepts 1 to $capacity bytes" >&2
		return 1
	}
}

# Only the selected OpenWrt root and rootfs_data participate in allocation.
# Keep every OEM volume, including the other boot slot, at its original size.
tyfza1_plan_storage() {
	local ubidev="$1" rootvol="$2" size="$3"
	local path="/sys/class/ubi/$rootvol" data free root_ebs data_ebs=0
	local leb total_ebs max_root
	local bad reserved shortfall bad_limit=$((2048 * 20 / 1024))
	case "$(cat "$path/name"):$rootvol" in
		ubi_r0:${ubidev}_4|ubi_r1:${ubidev}_7) ;;
		*) echo "Unexpected TYFZA1 root volume: $rootvol" >&2; return 1 ;;
	esac
	leb=$(cat "$path/usable_eb_size") && [ "$leb" -gt 0 ] || return 1
	free=$(cat "/sys/class/ubi/$ubidev/avail_eraseblocks") && [ "$free" -ge 0 ] || return 1
	bad=$(cat "/sys/class/ubi/$ubidev/bad_peb_count") && [ "$bad" -ge 0 ] || return 1
	reserved=$(cat "/sys/class/ubi/$ubidev/reserved_for_bad") && [ "$reserved" -ge 0 ] || return 1
	root_ebs=$(cat "$path/reserved_ebs") && [ "$root_ebs" -gt 0 ] || return 1
	data=$(tyfza1_find_volume "$ubidev" rootfs_data) || data=
	if [ -n "$data" ]; then
		[ "$data" = "${ubidev}_11" ] || return 1
		data_ebs=$(cat "/sys/class/ubi/$data/reserved_ebs") && [ "$data_ebs" -gt 0 ] || return 1
	else
		# Never overwrite a differently named volume occupying ID 11.
		[ ! -e "/sys/class/ubi/${ubidev}_11" ] || return 1
	fi
	total_ebs=$((free + root_ebs + data_ebs))
	shortfall=$((bad_limit - bad - reserved))
	[ "$shortfall" -le 0 ] || total_ebs=$((total_ebs - shortfall))
	max_root=$(( (total_ebs - (16777216 + leb - 1) / leb) * leb ))
	[ "$size" -gt 0 ] && [ "$size" -le "$max_root" ] || {
		echo "Cannot fit $size-byte rootfs in $total_ebs UBI blocks of $leb bytes with 16 MiB reserved for writable data" >&2
		return 1
	}
	TYFZA1_ROOT_BYTES=$(( (size + leb - 1) / leb * leb ))
	TYFZA1_DATA_BYTES=$((total_ebs * leb - TYFZA1_ROOT_BYTES))
}

tyfza1_resize_root() {
	local ubidev="$1" rootvol="$2"
	ubirsvol "/dev/$ubidev" -N "$(cat "/sys/class/ubi/$rootvol/name")" \
		-s "$TYFZA1_ROOT_BYTES"
}

tyfza1_grow_data() {
	local ubidev="$1" data current
	data=$(tyfza1_find_volume "$ubidev" rootfs_data) || data=
	if [ -n "$data" ]; then
		current=$(( $(cat "/sys/class/ubi/$data/reserved_ebs") * $(cat "/sys/class/ubi/$data/usable_eb_size") ))
		[ "$current" -le "$TYFZA1_DATA_BYTES" ] || {
			echo "Existing writable data cannot be shrunk; upgrade from OpenWrt" >&2
			return 1
		}
		[ "$current" -eq "$TYFZA1_DATA_BYTES" ] || \
			ubirsvol "/dev/$ubidev" -N rootfs_data -s "$TYFZA1_DATA_BYTES"
	else
		ubimkvol "/dev/$ubidev" -n 11 -N rootfs_data -m
	fi
}
