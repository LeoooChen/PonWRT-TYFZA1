# TYFZA1 全千兆版 LAN1 重连后无法收包的排查方法

适用于 TYFZA1 全千兆版（`tianyi,tyfza1`）以 `lan1` 作为 DHCP WAN 时，链路恢复到 `1Gbps/Full`，但 IPv4 仍在等待租约的情况。用另一个 LAN 口连接设备，在重启或重开 LAN1 之前采样。

## 对比 NI 硬件计数和 Linux 接口计数

以下命令从现有 `pm_counters` 读取 UNI1（全千兆版的 NI port 3）的帧计数。每条记录为 304 字节，第 0 条对应 PON，第 1 条对应 UNI1。读取不清除计数器。若链路没有 IPv6，可让已知对端在两次采样之间向 LAN1 发送 ARP 请求。

```sh
set -eu
compat=$(tr '\000' '\n' < /sys/firmware/devicetree/base/compatible | head -1)
[ "$compat" = 'tianyi,tyfza1' ]
pm=/sys/devices/platform/soc/4f5500000.pon/pm_counters

sample() {
    date '+%F %T'
    for metric in carrier speed; do
        printf '%s=' "$metric"
        head -1 "/sys/class/net/lan1/$metric"
    done
    frames=$(dd if="$pm" bs=304 skip=1 count=1 2>/dev/null |
        hexdump -v -e '8/1 "%02x" "\n"' |
        awk 'NR==6 || NR==7 {print "0x" $0}
             END {if (NR != 38) exit 1}')
    set -- $frames
    [ "$#" -eq 2 ]
    printf 'NI_TX_frames=%d\nNI_RX_frames=%d\n' "$1" "$2"
    for metric in rx_packets rx_dropped tx_packets; do
        printf 'Linux_%s=' "$metric"
        head -1 "/sys/class/net/lan1/statistics/$metric"
    done
}

sample
# fe80::1 是示例，请替换为上游实际的 IPv6 链路本地地址。
ping -6 -I lan1 -c 4 -W 1 fe80::1 || true
sample
```

- **NI RX 增长，Linux RX 停滞**。先确认增长来自发往本机的报文。硬件转发的流量也计入 NI RX。若预期的 ARP、NDP 或 DHCP 应答未到 Linux，检查 FE、QM、DMA 和 NAPI 接收路径。
- **NI TX 增长，NI RX 停滞**。对端回包、网线、PHY 和 MAC 接收仍是候选。只有本机数据时无法区分。
- **Linux TX 增长，NI TX 停滞**。检查本机发送路径。

## 保存现场并恢复

保留两次采样、`ubus call network.interface.wanb status`（如果接口名为 `wanb`）以及故障前后的 `lan1` 链路和 DHCP 日志。可在其他 LAN 口保持 SSH 连接，采样后用下面的命令重开端口。

```sh
ifdown wanb
ip link set dev lan1 down
sleep 2
ip link set dev lan1 up
ifup wanb
```

在 `0.9.1-beta`、Linux `6.18.55` 的一次现场中，LAN1 恢复到千兆全双工后，本机侧抓到 5 个发出的 DHCP Discover，没有看到 Offer。Linux RX 计数停滞。重开端口后收包和 DHCP 恢复。单独重启 PHY 协商未能复现故障。硬件计数读取已在恢复后的真机上验证，故障期间的 NI 计数仍待采集。
