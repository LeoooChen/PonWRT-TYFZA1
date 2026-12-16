# A53 package compatibility on TYFZA1

The default online repositories are OpenWrt's signed A53 snapshot userspace
feeds: base, luci, packages, routing, telephony and video. The firmware keeps
A55 code generation and
the `aarch64_cortex-a55` primary APK architecture, adding
`aarch64_cortex-a53` as a compatible architecture on first boot and upgrades.
The local repository in `/usr/share/tyfza1/kmods/` supplies optional modules
and dependencies signed by the same build as the kernel. APK reads its index
via `/lib/apk/repositories.d/tyfza1-kmods.list` even without a network connection.
The index and packages are replaced with the root filesystem on upgrade.

This is a default feed selection, not a source whitelist. Cortex-A55 runs A53
userspace binaries directly. APK accepts `aarch64_cortex-a53` packages from
official feeds, third-party feeds and local files, as well as `noarch` packages.
On an initial connection failure or empty response from these six official feeds,
APK retries the same index or package path via the USTC OpenWrt HTTPS mirror.
This does not redirect third-party feeds or relax package signatures, hashes or TLS
checks. A55 remains the compilation target for this board's own code; there is
no need to relabel A55 binaries as A53 to install A53 applications.

`openwrt-keyring` supplies the official snapshot signing key, and `ca-bundle`
supplies HTTPS trust. The first-boot migration checks that the signing key is
installed before updating `/etc/apk/arch`. This happens after APK's rootfs
assembly transaction, which otherwise writes only the primary architecture.

## Preinstalled dependency selection

`port/configs/tyfza1-compat.config` is the authoritative selection. The sync
script applies it to retained and custom configurations, and the build script
checks every selection after `defconfig`. The table covers the preinstalled
packages (`=y`). Selections marked `=m` in that file, any other kmods built as
`=m`, and their uninstalled dependencies go into the local repository.
Keeping an APK there consumes flash without installing or loading its module.

| Use | Dependencies included in the firmware |
| --- | --- |
| General C/C++ applications | libatomic, libstdcpp, libpthread, librt, existing libc/libgcc |
| Legacy LuCI applications | luci-compat, luci-lua-runtime and ucode-mod-lua built with the image's ucode |
| WireGuard and OpenVPN | TUN, WireGuard, OpenVPN DCO/backports; selected crypto and UDP tunnel dependencies |
| SQM | IFB, scheduler core, CAKE, connmark and ctinfo |
| Traffic accounting and diagnostics | conntrack netlink, INET_DIAG |
| Proxy and policy routing | dnsmasq-full (IPset and nftset), ip-full, nftables socket, TPROXY, compat and queue; ipset and matching iptables extensions |
| Multi-WAN | IPv4/IPv6 iptables using the nft backend, conntrack-extra, ipopt and NAT modules |

This selection follows actual official package dependencies checked on
2026-10-18. For example, `sqm-scripts` requires IFB and CAKE,
`wireguard-tools` requires its kernel module, `openvpn-openssl` requires both
TUN and `kmod-ovpn-backports`, and `nlbwmon` requires conntrack netlink.
`mwan3` also requires userspace iptables commands and extensions, so installing
kernel modules alone is insufficient.

The toolchain packages require particular attention. They are not in the
official generic userspace feeds. `libiperf3` requires `libatomic1`, while btop
and ICU require `libstdcpp6`. SmartDNS, collectd and several other libraries
declare `libpthread`, and libuuid declares `librt`. On musl, the latter two
package records are needed by APK even though their functions live in libc.
These libraries and package records are therefore included in the image.

## Installation

After flashing a firmware built with these changes:

```sh
apk update
apk add htop nano iperf3
apk add luci-app-sqm luci-proto-wireguard luci-app-nlbwmon
apk --no-network add kmod-usb-serial-option
```

Application installation uses normal dependency resolution and signature
verification. Additional kernel modules must be built for the same TYFZA1
kernel ABI and supplied by the matching build. A plugin requiring a different
hardware driver or an unselected kernel subsystem may still need a new image.
Future snapshot packages can also introduce new runtime requirements. Firmware
upgrades use this project's sysupgrade images.

The image pins board-modified core packages, its ucode interpreter, library and
installed modules, LuCI base and legacy LuCI runtime libraries to the exact image packages on first boot and
after an upgrade. The current snapshot feed can otherwise install a Lua bridge built
against a newer ucode ABI while the image still runs the older interpreter,
which prevents Lua-based applications such as EasyTier and OpenClash from
registering their menus. Other application packages remain installable from
the configured feeds; an application requiring a newer pinned runtime needs a
firmware update rather than an incompatible runtime replacement.

## Offline installation

Use `tyfza1-apk.tar.gz` from the **same build** as the installed `sysupgrade.bin`.
Verify both downloads against `SHA256SUMS` on the computer. The bundle also
records the firmware SHA-256 in `tyfza1-apk/firmware.sha256`. It contains only
packages produced by that build, including its target-specific kernel modules.
Copy the archive to `/tmp` on the device, then run:

```sh
tar -xzf /tmp/tyfza1-apk.tar.gz -C /tmp
apk --no-network --repositories-file /tmp/tyfza1-apk/repositories.list list --available
apk --no-network --repositories-file /tmp/tyfza1-apk/repositories.list add kmod-fs-exfat
```

The package manager verifies these local repositories with the public key in
the image. Do not add another board's kernel feed or disable signature checks.
Use sysupgrade to update the firmware and its pinned components together.

## Optional ImmortalWrt repositories

LuCI → System → Software → ImmortalWrt repositories enables or disables five
signed snapshot feeds for `aarch64_cortex-a53`: base, packages, luci, routing
and telephony. The CLI uses `tyfza1-immortalwrt status|enable|disable`; refresh
with `apk update` after a change. The default is off. The helper manages only
its own two links, one for the tagged feeds and one for the signing key. A
configuration-preserving sysupgrade saves those links. The public key is from
[ImmortalWrt's pinned keyring](https://github.com/immortalwrt/keyring/blob/14e1f88b521f6466dfcc06b055646cfa25e8e02f/apk/immortalwrt-snapshots.pem)
(SHA-256 `e4c8d058e46468b06c6bfedc858f0d90ddb36e00a42bbfe30b4e79569fe4121b`).

Use `apk add NAME@immortal` or enter `NAME@immortal` in LuCI. A tag permits
the extra source for that request and its dependencies; it does not force
every package to come from it. Untagged requests retain APK's default policy.
The list view offers a labelled install action for candidates found only in
these feeds. No target or kmod feeds are added. Do not mix release IPKs,
replace the system repositories or use `--allow-untrusted` for this source.

Before disabling, remove or re-select any world entries tagged `@immortal`;
otherwise APK refuses even unrelated transactions when their tag disappears.
The helper lists the blocking entries. Manually added repositories and keys
are not managed by the switch.

## Third-party packages

For a signed third-party APK repository, install the publisher's authenticated
APK public key under `/etc/apk/keys/` and put its repository URL in
`/etc/apk/repositories.d/customfeeds.list`. Then use normal `apk update` and
`apk add`. Do not replace the official key or the official feeds.

For a local package whose signing key is already trusted:

```sh
apk add /tmp/example.apk
```

The firmware uses APK. Install `.apk` packages and use the publisher's signing
key for third-party repositories.

## Verification scope

`scripts/test_luci_legacy_menus.sh` accepts a built root filesystem and the
EasyTier and OpenClash APKs. On an ARM64 Linux host with root access, it installs
the packages in a disposable chroot with their service scripts disabled and
checks the LuCI menu generated by the real dispatcher. It requires access to
the configured package feeds and does not test VPN connectivity. The disposable
chroot uses the current directory (or `TMPDIR`), on a filesystem that permits
device nodes rather than a `nodev` mount.

The checks execute the production feed-generation macro, configuration sync
and first-boot migration. Official indexes and application packages are
downloaded over HTTPS and verified using the official key. Native ARM64 APK
and binaries are exercised in a copied root filesystem in the Ubuntu VM;
this validates userspace package handling, not physical VPN, SQM or forwarding
performance on the ONU.

The 2026-10-18 full build passed with 83 preinstalled kmod packages (170 module
files). That rootfs was 8,067,088 bytes. A fresh copy passed first-boot architecture setup,
official index refresh, dependency resolution for 21 representative packages,
and actual installation of htop, nano, iperf3, curl, btop and luci-app-commands.
The five command-line programs ran successfully, curl accessed the official
HTTPS server, and removing trust in the official key correctly rejected an
index signature. All installed kmod package dependencies matched the image's
kernel ABI. Evidence is recorded in
`manifests/apk-official-compatibility-20261018.json`.
