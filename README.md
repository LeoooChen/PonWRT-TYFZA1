<div align="center">

# PonWRT-TYFZA1

**天翼 TYFZA1 光猫的原生 OpenWrt 固件 · v0.9.1-beta**

PON 光口 · 双频 Wi-Fi 6 · 双 PE 硬件加速 · 单镜像双机型兼容

<p>
  <a href="https://github.com/LeoooChen/PonWRT-TYFZA1/releases"><img src="https://img.shields.io/github/v/release/LeoooChen/PonWRT-TYFZA1?include_prereleases&amp;label=release&amp;color=0f766e" alt="Latest Release"></a>
  <a href="https://github.com/LeoooChen/PonWRT-TYFZA1/actions/workflows/build-release.yml"><img src="https://img.shields.io/github/actions/workflow/status/LeoooChen/PonWRT-TYFZA1/build-release.yml?label=build" alt="Build Status"></a>
  <img src="https://img.shields.io/badge/Linux-6.18-1d4ed8" alt="Linux 6.18">
  <a href="COPYING"><img src="https://img.shields.io/badge/license-GPL--2.0-blue" alt="License: GPL-2.0"></a>
</p>

<p>
  <a href="#核心特性">核心特性</a> ·
  <a href="#性能实测">性能实测</a> ·
  <a href="#安装与升级">安装与升级</a> ·
  <a href="#基础配置">基础配置</a> ·
  <a href="#软件包管理">软件包管理</a> ·
  <a href="#硬件加速架构">硬件加速架构</a> ·
  <a href="#自行编译">自行编译</a> ·
  <a href="RELEASE_NOTES.md">更新日志</a>
</p>

</div>

---

**PonWRT-TYFZA1** 是面向中国电信天翼 **TYFZA1**（Realtek RTL9617C 四核 Cortex-A55）光猫的原生 OpenWrt 固件，基于 **Linux 6.18.55** 构建。同一份镜像同时支持全千兆版与 2.5G 口版。

## 核心特性

- **PON 与 IPTV**：支持 EPON（未测试）、10G-EPON、XG-PON 与 XGS-PON 线路认证，内置多组播通道与 IGMP 侦听管理。
- **双频 Wi-Fi 6（HE160）**：5 GHz（RTL8852C）支持 160 MHz 频宽，2.4 GHz（RTL8192XB）支持 Wi-Fi 6，提供 AP、Client（STA）、Monitor 与 802.11s Mesh 模式。
- **全链路硬件加速**：基于 RTL9617C 双 Taroko PE 核心与 NI/FE/QM 硬件转发引擎，实现有线与无线流量双向硬件卸载，并在 LuCI 实时展示加速状态与硬件流表计数。
- **原生 OpenWrt 生态**：集成 LuCI 管理界面与 Argon 主题，内置 MACVLAN 与 SFTP 服务端，接入官方 APK 软件源并支持标准 `sysupgrade` 升级。
- **原厂数据保留与扩容**：自动读取本机身份、光学校准与射频校准；首次从原厂系统迁移时自动备份原厂数据，并释放多余系统分区扩展可写空间。

### 支持机型

| 硬件版本 | 芯片平台 | 无线芯片 | 机身网口与系统接口 | U-Boot 启动配置 |
| :--- | :--- | :--- | :--- | :--- |
| **全千兆版** | RTL9617C（四核 A55） | RTL8852C (5 GHz) + RTL8192XB (2.4 GHz) | 4× 千兆口（`lan1`–`lan4`）+ 光口（`pon0`） | `conf-1` |
| **2.5G 口版** | RTL9617C（四核 A55） | RTL8852C (5 GHz) + RTL8192XB (2.4 GHz) | 1× 2.5G 蓝口（`lan1`）+ 3× 千兆口（`lan2`–`lan4`）+ 光口（`pon0`） | `conf-0` |

## 性能实测

**v0.9.1-beta**　5 GHz HE160 单流下行实测，TYFZA1 向 Mac 发送，接收端统计 25 秒。UDP 固定 CPU1 为 1,965.80 Mbps，固定 CPU2 为 1,979.01 Mbps，TCP 固定 CPU1 为 1,757.39 Mbps。

### v0.9.0-beta 历史实测

> 测试条件：Mac 通过 5 GHz Wi-Fi 6（160 MHz）连接运行 `v0.9.0-beta` 的 TYFZA1；iperf3 为单流 20 秒测试，取正式固件记录的最高接收端均值。

#### iperf3 单流吞吐

| 协议 | 上行 · Mac → TYFZA1（Mbps） | 下行 · TYFZA1 → Mac（Mbps） |
| :--- | ---: | ---: |
| **TCP** | **1710.6** | **1766.2** |
| **UDP** | **1920.5** | **1985.5** |

#### LibreSpeed 测速

下载 **1848 Mbps** · 上传 **1825 Mbps** · 延迟 **2.80 ms** · 抖动 **0.10 ms**

<p align="center">
  <a href="assets/librespeed-0.9.0-beta.png">
    <img src="assets/librespeed-0.9.0-beta.png" width="380" alt="LibreSpeed 测速：下载 1848 Mbps，上传 1825 Mbps，延迟 2.80 ms，抖动 0.10 ms">
  </a>
</p>

## 安装与升级

### 1. 下载固件

前往 **[GitHub Releases](https://github.com/LeoooChen/PonWRT-TYFZA1/releases)** 获取最新固件：

| 文件 | 说明 |
| :--- | :--- |
| `sysupgrade.bin` | 原生 U-Boot 首次刷入，或 OpenWrt 后续升级 |
| `tyfza1-telnet-install.tar.gz` | 从原厂系统通过 Telnet 安装至备用系统槽 |
| `tyfza1-apk.tar.gz` | 与本版固件匹配的离线 APK 软件源，含内核模块 |
| `SHA256SUMS` | 发布文件 SHA-256 校验值 |

### 2. 通过原生 U-Boot 安装（推荐）

#### 第一步：安装 U-Boot 1.7

参照 [TYFZA1 U-Boot 安装指南](https://github.com/LeoooChen/U-Boot-TYFZA1#安装) 完成安装，重启前请务必将安装器生成的 boot 备份复制到电脑或 U 盘保存。已安装该 U-Boot 的设备可跳过此步。

#### 第二步：进入恢复网页

1. 使用网线将电脑连接到光猫的**普通千兆 LAN 口**（2.5G 版请连接 LAN2、LAN3 或 LAN4），并将电脑网卡设为自动获取 IP（手动配置请使用 `192.168.0.2/24`）。
2. 断开光猫电源，**按住 Reset 键不放再接通电源**。
3. 待面板 **PON 与 LOS 指示灯同时亮起**后松开 Reset 键。
4. 浏览器访问 **[http://192.168.0.1](http://192.168.0.1/)**。

#### 第三步：刷入固件

1. 首次刷机前，先在 **「OpenWrt 启动配置」** 中选择对应机型并保存：**全千兆版选 `conf-1`**，**2.5G 版选 `conf-0`**。
2. 进入 **「刷机 → 刷写系统」**，选择 `sysupgrade.bin` 并点击 **「上传并刷写」**。
3. 刷写完成后点击 **「启动系统」**。
4. 待电脑重新获取 IP 后，访问 **[http://192.168.1.1](http://192.168.1.1/)** 进入 OpenWrt 管理后台。

> [!NOTE]
> 首次从原厂系统启动时，固件会自动将原厂配置、校准与应用数据保存为双份压缩副本，随后移除原厂系统卷并将剩余闪存分配给 OpenWrt 可写空间。日后如需退回原厂系统或旧布局固件，请先恢复原厂分区卷布局。

### 3. 日常升级

在 LuCI **「系统 → 备份与更新」** 中上传 `sysupgrade.bin`，或通过 SSH 执行：

```sh
# 保留配置升级
sysupgrade /tmp/sysupgrade.bin

# 清空配置升级
sysupgrade -n /tmp/sysupgrade.bin
```

升级前可在 LuCI 下载配置备份。日常升级保留已有的网络、无线和 ONU 配置。

## 基础配置

首次登录 **[http://192.168.1.1](http://192.168.1.1/)** 后请先设置管理员密码。主要配置入口如下：

| LuCI 入口 | 配置项 |
| :--- | :--- |
| **ONU → 线路与认证** | 选择 PON 制式并填写运营商认证参数（MAC、SN 等留空即自动沿用原厂值） |
| **ONU → 上网配置** | 查看业务接口地址，设置 WAN 的 DHCP 或 PPPoE（上网 VLAN 与 IPv6 在「网络 → 接口」中配置） |
| **ONU → IPTV 与组播** | 查看 OLT 下发的组播通道，配置网桥 IGMP Snooping 与组播查询器 |
| **ONU → 硬件加速** | 查看转发引擎状态、硬件流表计数及流量卸载开关 |
| **网络 → 接口 → 设备** | 在 `pon0` 上创建 802.1Q VLAN（如 `pon0.41`），或按需创建 MACVLAN 虚拟接口 |
| **网络 → 无线** | 配置 2.4 GHz / 5 GHz 的 SSID、加密方式、信道与频宽 |

**接口与无线说明**

- **默认热点**：全新刷入或恢复出厂后，`TYFZA1-2.4G` 和 `TYFZA1-5G` 默认开启，使用 WPA2，初始密码均为 `88888888`。保留配置升级会沿用已有无线设置。
- **网口与 MAC**：`lan1`–`lan4` 与机身 LAN1–LAN4 一一对应（2.5G 版蓝口为 `lan1`），PON 业务接口为 `pon0`。业务 MAC 默认读取自原厂 `ELAN_MAC_ADDR`，可在网络接口中自定义；**「ONU → 线路与认证」** 中的 ONU MAC 用于 EPON 注册与 OAM。
- **无线工作模式**：支持 AP、Client（STA）、Monitor 和 802.11s Mesh（每个射频支持运行一个主接口）。可使用单频段 STA 连接上级 Wi-Fi、另一频段开启 AP 组成无线中继。STA 支持 CCMP 及 PE/NI/FE 硬件加速（详见 [STA 实现记录](docs/sta-hardware-offload.md)）；Mesh 由 mac80211 转发并采用 SAE 软件加密。
- **DFS 信道**：选用 5 GHz DFS 信道时，无线会先执行雷达检测（CAC），完成后自动广播 SSID。

## 软件包管理

v0.9.1-beta 内置 `ip-full`、`dnsmasq-full` 和 `kmod-dummy`。可用 `ip link add dummy0 type dummy` 创建虚拟接口。

固件已配置 OpenWrt 官方 snapshot 软件源及签名公钥，可通过 LuCI **「系统 → 软件包」** 或终端直接安装应用：

```sh
apk update
apk add htop nano iperf3
```

- **开箱预装**：内置 SFTP 服务端、MACVLAN 以及 VPN、SQM、透明代理、多 WAN 和流量统计插件所需的内核模块与运行库，完整清单见 [tyfza1-compat.config](port/configs/tyfza1-compat.config)。
- **架构兼容**：Cortex-A55 可直接运行官方 `aarch64_cortex-a53` 用户态软件包，同时支持添加第三方 APK 源或安装本地 `.apk` 包（新增内核模块需匹配本固件内核 ABI）。详见 [APK 兼容说明](port/APK_COMPATIBILITY.md)。

## 硬件加速架构

PonWRT-TYFZA1 利用 RTL9617C 内置的两颗 MIPS32 / Taroko 包处理核心（PE），将 PCIe 无线收发直接桥接至 NI / FE / QM 硬件转发管线；5 GHz（RTL8852C）与 2.4 GHz（RTL8192XB）共享双 PE 数据通路，ARM Cortex-A55 仅负责连接管理、密钥协商、流表下发与例外报文处理。

![Wi-Fi 硬件加速架构：PE0 负责上行，PE1 负责下行及发送完成回收，ARM 负责控制与例外报文](assets/wifi-offload-architecture.png)

- **上行通路（PE0）**：捕获无线 RX 报文并补充 RXBD，完成重排序与 PN/SN 校验后送入 NI；FE 按硬件流表执行 NAT / VLAN / PPPoE 改写并转发至 PON 或 LAN。
- **下行通路（PE1）**：PON / LAN 报文经 FE / NI / QM 进入无线 EPP 队列，由 PE1 选包、执行 A-MSDU 聚合，生成 WD / TXBD 并通过 PCIe 交由无线芯片发送。
- **缓冲回收**：PE1 处理 RPQ 发送完成通知并回收 BID / EQ 缓冲；PE0 依据 NI 消费进度回收上行缓冲并补充 RXBD。
- **职责分离**：无线芯片负责射频收发与加解密，FE 负责网络层硬件改写，双 PE 承担高速数据面转发。

硬件流量卸载在首次启动后自动启用，可在 **「ONU → 硬件加速」** 查看或调整。核心实现参见 [PE 固件源码](port/pe/rtl9617c-radio-wd.c) 与 [无线驱动源码](port/overlay/target/linux/rtl9617c/files-6.18/drivers/net/wireless/realtek/rtl_ax_ap)。

## 自行编译

### 使用 GitHub Actions（推荐）

工作流会自动获取编译依赖、运行时文件与 FIT 签名材料，无需配置本地环境：

1. **Fork** 本仓库，并在仓库的 **Actions** 页面启用工作流。
2. 打开 **Build TYFZA1 firmware → Run workflow**，选择目标分支并填写 `release_tag`（例如 `v0.9.1-beta`）。
3. 如需自定义软件包，可将配置文件提交至仓库，并在 `config_file` 中填写相对路径；如需覆写已有 Release，勾选 `replace_release`。
4. 构建完成后，在 **Releases** 或该次运行的 **Artifacts → firmware-and-build-log** 中下载成品固件。

<details>
<summary><strong>本地 Linux 环境编译</strong></summary>

准备 Linux 构建环境，安装 **LLVM/Clang 18**、**Rust 1.96.1** 及 `aarch64-unknown-linux-musl` 编译目标，并参照 [build-release.yml](.github/workflows/build-release.yml) 准备运行时文件与 FIT 签名目录后，在仓库根目录执行：

```sh
sh port/scripts/prepare.sh sources/openwrt
TYFZA1_RUNTIME_INPUTS=/path/to/runtime-inputs \
TYFZA1_SIGNING_KEYS=/path/to/signing \
sh port/scripts/build.sh sources/openwrt "$(nproc)"
sh scripts/package_release.sh sources/openwrt artifacts/release
```

如需自定义软件包：

```sh
sh port/scripts/sync-overlay.sh sources/openwrt
sh scripts/prepare_luci_feeds.sh sources/openwrt
make -C sources/openwrt menuconfig
```

后续构建会自动保留 `.config`，也可通过环境变量 `TYFZA1_CONFIG` 指定配置文件。同步脚本会自动合并 `port/configs/tyfza1-compat.config` 中的预装依赖。

> 固件沿用原厂 UBI 卷编号（内核上限 6 MiB，rootfs 上限约 32.09 MiB），构建脚本会自动校验镜像体积；刷入和升级时自动按 rootfs 体积调整可写数据卷大小。

</details>

## 参与贡献

LAN1 作为 DHCP WAN 时若重连后未能收包，可先采集端口状态和计数器。[LAN1 重连排查](docs/lan1-link-recovery.md)

欢迎通过以下渠道参与项目共建：

- **问题反馈**：在 [GitHub Issues](https://github.com/LeoooChen/PonWRT-TYFZA1/issues) 提交缺陷报告时，请附上固件版本、PON 制式、复现步骤及脱敏日志。
- **代码贡献**：欢迎提交 [Pull Requests](https://github.com/LeoooChen/PonWRT-TYFZA1/pulls)。
- **社区交流**：欢迎前往 [恩山无线论坛交流帖](https://www.right.com.cn/forum/forum.php?mod=viewthread&tid=8493081&page=1) 分享各地线路的实测反馈。

## 致谢与许可

- 感谢 [OpenWrt](https://github.com/openwrt/openwrt) 提供开源路由器系统基础。
- 感谢 [PonWrt](https://github.com/pbs05/ponwrt) 与 [openwrt-pon-userspace](https://github.com/pbs05/openwrt-pon-userspace) 提供 PON 集成架构与开源 OMCI 协议引擎实现。

本项目采用 [GNU GPL v2](COPYING) 协议开源；第三方组件及设备原厂微码遵循其各自许可协议。
