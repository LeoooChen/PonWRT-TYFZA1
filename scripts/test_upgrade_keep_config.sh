#!/bin/sh
# Exercise the image's sysupgrade, NAND backup handoff and boot-time restore.
# Run as root on ARM64 Linux with an extracted rootfs. No flash device is used.
set -eu
image=$(realpath "$1")
test -x "$image/sbin/sysupgrade"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp -a "$image/." "$work/"
mkdir -p "$work/tmp" "$work/proc" "$work/dev"
# Isolate the end of stage one: intercept the procd request before any upgrade.
printf '#!/bin/sh\necho "{\\"valid\\":1,\\"forceable\\":0}"\n' > "$work/usr/libexec/validate_firmware_image"
printf '#!/bin/sh\ntest "$1 $2" = "call system" && test "$3" = sysupgrade && echo "$4" > /tmp/request\n' > "$work/bin/ubus"
printf 'set_state() { :; }\n' > "$work/etc/diag.sh"
rm -f "$work/dev/console"
touch "$work/dev/console" "$work/tmp/image"
touch "$work/dev/null" "$work/dev/zero"
unshare -m --propagation private sh -ec '
  for name in null zero; do mount --bind /dev/$name "$1/dev/$name"; done
  mount -t proc proc "$1/proc"
  exec chroot "$1" /bin/sh -e' sh "$work" <<'ASH'
for section in network wireless pon; do
	printf "config test 'preserve'\n\toption value '%s-test'\n" "$section" > "/etc/config/$section"
done
echo /etc/test-custom >> /etc/sysupgrade.conf
echo retained > /etc/test-custom
sysupgrade -b /tmp/sysupgrade.tgz
cp /tmp/sysupgrade.tgz /tmp/reference
for path in /tmp/sysupgrade.tgz /tmp/backup-link; do
	[ "$path" = /tmp/sysupgrade.tgz ] || ln -s /tmp/sysupgrade.tgz "$path"
	sysupgrade -f "$path" /tmp/image
	[ "$(jsonfilter -i /tmp/request -e '@.backup')" = /tmp/sysupgrade.tgz ]
	cmp /tmp/reference /tmp/sysupgrade.tgz
	rm /tmp/request
done
# Default upgrade generates a valid backup and asks procd to carry it.
sysupgrade /tmp/image
[ "$(jsonfilter -i /tmp/request -e '@.backup')" = /tmp/sysupgrade.tgz ]
rm /tmp/request
. /lib/functions.sh
include /lib/upgrade
# Substitute a local bind mount for UBIFS at the real volume boundary.
mkdir /tmp/test-volume
nand_find_ubi() { [ "$1" = ubi_device ] && echo ubi0; }
nand_find_volume() { [ "$1/$2" = ubi0/rootfs_data ] && echo ubi0_11; }
mount() {
	case "$*" in
	'-t ubifs /dev/ubi0_11 /tmp/tyfza1-new-overlay') /bin/mount -o bind /tmp/test-volume /tmp/tyfza1-new-overlay;;
	'-t ubifs -o ro /dev/ubi0_11 /tmp/tyfza1-new-overlay')
		/bin/mount -o bind /tmp/test-volume /tmp/tyfza1-new-overlay &&
		/bin/mount -o remount,bind,ro /tmp/tyfza1-new-overlay;;
	*) return 1;;
	esac
}
UPGRADE_BACKUP=/tmp/other-name.tgz
mv /tmp/sysupgrade.tgz "$UPGRADE_BACKUP"
nand_do_restore_config
cmp "$UPGRADE_BACKUP" /tmp/test-volume/sysupgrade.tgz
# Readback mismatch must not report success or delete the in-RAM backup.
(cmp() { return 1; }; ! nand_do_restore_config) || exit 1
[ -s "$UPGRADE_BACKUP" ]
cp /tmp/test-volume/sysupgrade.tgz /sysupgrade.tgz
rm /etc/config/network /etc/config/wireless /etc/config/pon /etc/test-custom
INITRAMFS=1
. /lib/preinit/80_mount_root
mount_root() { :; }; boot_run_hook() { :; }; run_failsafe_hook() { touch /tmp/entered-failsafe; }
do_mount_root
for section in network wireless pon; do
	[ "$(uci get "$section.preserve.value")" = "$section-test" ]
done
[ "$(cat /etc/test-custom)" = retained ]
. /etc/init.d/done
boot
[ ! -e /sysupgrade.tgz ]
# A damaged archive before reboot must survive failed restore and boot cleanup.
head -c 64 /tmp/reference > /sysupgrade.tgz
if do_mount_root; then exit 1; fi
boot
[ -f /tmp/entered-failsafe ] && [ -s /sysupgrade.tgz ] || exit 1
# Reject valid gzip that is not a tar before notifying procd; -n explicitly clears.
echo invalid | gzip > /tmp/invalid.tgz
if sysupgrade -f /tmp/invalid.tgz /tmp/image; then exit 1; fi
[ ! -e /tmp/request ]
sysupgrade -n /tmp/image
[ -s /tmp/request ] && ! grep -q '"backup"' /tmp/request && [ ! -e /tmp/sysupgrade.tgz ] || exit 1
ASH
echo 'Configuration export, same-path staging, volume readback, boot restore, failure handling and explicit reset passed.'
