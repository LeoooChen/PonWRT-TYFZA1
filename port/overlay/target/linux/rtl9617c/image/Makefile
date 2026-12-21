# SPDX-License-Identifier: GPL-2.0-only
include $(TOPDIR)/rules.mk
include $(INCLUDE_DIR)/image.mk
TYFZA1_PROJECT ?= $(abspath $(TOPDIR)/../..)
TYFZA1_SIGNING_KEYS ?= $(TYFZA1_PROJECT)/evidence/rtl-workspace/private/tyfza1-build-keys

define Build/tyfza1-ubi-fit
	python3 $(TYFZA1_PROJECT)/scripts/make_ubi_fit.py \
		$@ $(KDIR)/image-rtl9617c-tyfza1-ubi.dtb $@.fit \
		--dtb-2p5g $(KDIR)/image-rtl9617c-tyfza1-ubi-2p5g.dtb \
		--keys $(TYFZA1_SIGNING_KEYS)
	$(CP) $@.fit/image.itb $@
endef

define Build/tyfza1-fttr-ubi-fit
	python3 $(TYFZA1_PROJECT)/scripts/make_ubi_fit.py \
		$@ $(KDIR)/image-rtl9617c-tyfza1-fttr-ubi.dtb $@.fit \
		--dtb-2p5g $(KDIR)/image-rtl9617c-tyfza1-fttr-ubi-2p5g.dtb \
		--keys $(TYFZA1_SIGNING_KEYS)
	$(CP) $@.fit/image.itb $@
endef

define Build/tyfza1-dtb
	$(CP) $(KDIR)/image-$(1).dtb $@
endef

define Build/tyfza1-rootfs-size
	@size="$$(stat -c%s $(IMAGE_ROOTFS))"; \
	[ "$$size" -le 33648640 ] || { \
		echo "TYFZA1 rootfs is $$size bytes; OEM rootfs volume holds 33648640 bytes" >&2; \
		exit 1; \
	}
endef

define Device/tianyi_tyfza1
  DEVICE_VENDOR := Tianyi
  DEVICE_MODEL := TYFZA1
  DEVICE_VARIANT := native bring-up
  SUPPORTED_DEVICES += tianyi,tyfza1-2p5g
  DEVICE_DTS := rtl9617c-tyfza1 rtl9617c-tyfza1-nand-readonly rtl9617c-tyfza1-stock-ubi-readonly rtl9617c-tyfza1-mdio rtl9617c-tyfza1-xram-lan rtl9617c-tyfza1-dma-tx rtl9617c-tyfza1-ni rtl9617c-tyfza1-pon-status rtl9617c-tyfza1-pcie rtl9617c-tyfza1-pcie-2p5g rtl9617c-tyfza1-ubi rtl9617c-tyfza1-ubi-2p5g
  DEVICE_DTS_DIR := ../dts
  IMAGE_METADATA := "tyfza1_storage": "factory-v1"
  DEVICE_PACKAGES := kmod-rtl-ax-ap tyfza1-pon-control tyfza1-storage luci-app-tyfza1-pon \
	ubi-utils nand-utils uboot-envtools iw wpad-mbedtls wifi-scripts wireless-regdb \
	kmod-gpio-button-hotplug kmod-usb3 kmod-usb-storage kmod-usb-storage-uas \
	kmod-usb-ledtrig-usbport kmod-tyfza1-usb-led block-mount kmod-fs-vfat kmod-fs-exfat \
	kmod-fs-ntfs3 kmod-fs-ext4 kmod-nls-utf8 kmod-nls-cp437 kmod-nls-iso8859-1
  KERNEL := kernel-bin | tyfza1-ubi-fit
  KERNEL_INITRAMFS := kernel-bin
  KERNEL_SUFFIX := -kernel.itb
  KERNEL_INITRAMFS_SUFFIX := -initramfs-Image
  KERNEL_INSTALL := 1
  FILESYSTEMS := squashfs
  IMAGES := rootfs.squashfs sysupgrade.bin
  IMAGE/rootfs.squashfs := append-rootfs | tyfza1-rootfs-size
  IMAGE/sysupgrade.bin := tyfza1-rootfs-size | sysupgrade-tar | append-metadata
  ARTIFACTS := board.dtb nand-readonly.dtb stock-ubi-readonly.dtb mdio-probe.dtb xram-lan.dtb dma-tx.dtb ni.dtb pon-status.dtb pcie.dtb pcie-2p5g.dtb ubi.dtb ubi-2p5g.dtb
  ARTIFACT/board.dtb := tyfza1-dtb rtl9617c-tyfza1
  ARTIFACT/nand-readonly.dtb := tyfza1-dtb rtl9617c-tyfza1-nand-readonly
  ARTIFACT/stock-ubi-readonly.dtb := tyfza1-dtb rtl9617c-tyfza1-stock-ubi-readonly
  ARTIFACT/mdio-probe.dtb := tyfza1-dtb rtl9617c-tyfza1-mdio
  ARTIFACT/xram-lan.dtb := tyfza1-dtb rtl9617c-tyfza1-xram-lan
  ARTIFACT/dma-tx.dtb := tyfza1-dtb rtl9617c-tyfza1-dma-tx
  ARTIFACT/ni.dtb := tyfza1-dtb rtl9617c-tyfza1-ni
  ARTIFACT/pon-status.dtb := tyfza1-dtb rtl9617c-tyfza1-pon-status
  ARTIFACT/pcie.dtb := tyfza1-dtb rtl9617c-tyfza1-pcie
  ARTIFACT/pcie-2p5g.dtb := tyfza1-dtb rtl9617c-tyfza1-pcie-2p5g
  ARTIFACT/ubi.dtb := tyfza1-dtb rtl9617c-tyfza1-ubi
  ARTIFACT/ubi-2p5g.dtb := tyfza1-dtb rtl9617c-tyfza1-ubi-2p5g
endef
TARGET_DEVICES += tianyi_tyfza1

define Device/tianyi_tyfza1_fttr
  DEVICE_VENDOR := Tianyi
  DEVICE_MODEL := TYFZA1
  DEVICE_VARIANT := native FTTR
  SUPPORTED_DEVICES += tianyi,tyfza1 tianyi,tyfza1-2p5g
  DEVICE_DTS := rtl9617c-tyfza1-fttr-ubi rtl9617c-tyfza1-fttr-ubi-2p5g
  DEVICE_DTS_DIR := ../dts
  IMAGE_METADATA := "tyfza1_storage": "factory-v1"
  DEVICE_PACKAGES := kmod-rtl-ax-ap tyfza1-pon-control tyfza1-storage luci-app-tyfza1-pon \
	tyfza1-fttr kmod-tyfza1-fttr kmod-tyfza1-fttr-fpga \
	ubi-utils nand-utils uboot-envtools iw wpad-mbedtls wifi-scripts wireless-regdb \
	kmod-gpio-button-hotplug kmod-usb3 kmod-usb-storage kmod-usb-storage-uas \
	kmod-usb-ledtrig-usbport kmod-tyfza1-usb-led block-mount kmod-fs-vfat kmod-fs-exfat \
	kmod-fs-ntfs3 kmod-fs-ext4 kmod-nls-utf8 kmod-nls-cp437 kmod-nls-iso8859-1
  KERNEL := kernel-bin | tyfza1-fttr-ubi-fit
  KERNEL_INITRAMFS := kernel-bin
  KERNEL_SUFFIX := -kernel.itb
  KERNEL_INITRAMFS_SUFFIX := -initramfs-Image
  KERNEL_INSTALL := 1
  FILESYSTEMS := squashfs
  IMAGES := rootfs.squashfs sysupgrade.bin
  IMAGE/rootfs.squashfs := append-rootfs | tyfza1-rootfs-size
  IMAGE/sysupgrade.bin := tyfza1-rootfs-size | sysupgrade-tar | append-metadata
  ARTIFACTS := fttr-ubi.dtb fttr-ubi-2p5g.dtb
  ARTIFACT/fttr-ubi.dtb := tyfza1-dtb rtl9617c-tyfza1-fttr-ubi
  ARTIFACT/fttr-ubi-2p5g.dtb := tyfza1-dtb rtl9617c-tyfza1-fttr-ubi-2p5g
endef
TARGET_DEVICES += tianyi_tyfza1_fttr

$(eval $(call BuildImage))
