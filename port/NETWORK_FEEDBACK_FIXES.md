# LAN address validation and Wi-Fi cleanup

A CIDR-list LAN configuration such as `192.168.1.1/24` has no separate visible
netmask field. LuCI previously accepted a bare replacement address through
`ipmask4`. With no UCI netmask, netifd installs it as `/32`, losing the connected
subnet route and preventing ordinary LAN clients from reaching the router.

Patch115 requires explicit CIDR or dotted-mask notation in list mode, including
when switching from the traditional address/netmask form. The traditional form
and explicit `/32` addresses remain supported. Address-list additions, removals
and deletion now trigger the existing connectivity warning. A separate template
cache suffix prevents clients retaining old JavaScript without depending on the
other resource-version patches' suffix.

`test_lan_address_ui.py` executes the actual LuCI validation compiler and types,
static protocol form methods, and connectivity-warning code. It applies the
entire LuCI patch series twice. `--before` reproduces the bare-address bug.
The isolated network experiment used netifd/rpcd/uhttpd binaries identical to the
running device: explicit `/24` changes retained ping and HTTP access, bare IP
installed `/32` and lost both, restoring `/24` recovered both. The rpcd timeout
restored the original UCI address. The fixture manually dispatched network reload;
it did not exercise procd, DHCP renewal, a full browser apply, or the physical NI.

## Wi-Fi cleanup after missing completions

The existing retirement fix retains PE withdrawal progress. Ordinary ARM-owned
key or station packets can also remain pending, however. The cleanup worker still
waited one second per key and station/TID under the wiphy mutex. Multiple stale
items and repeated cleanup passes multiply this lock occupancy. nl80211 acquires
RTNL before waiting for wiphy, so this can delay unrelated network management.

Cleanup now checks the existing key and station pending predicates immediately
and retries through the existing delayed worker. STA DROP commands retain their
ordering, but their submission is not treated as DMA completion. BA stop also
waits asynchronously before issuing its firmware update or completion callback.
The first synchronous key deletion and BA-start SSN wait remain unchanged.
No missing completion permits reuse of a key, MACID or DMA buffer.

`test_wifi_cleanup_nonblocking.py` executes the real pending predicates, key
installation/deletion, key cleanup, station DROP and BA completion functions.
It models 100 retries with missing ARM-key and PE-station completions, checks no
retry waits, retains owners and unrelated keys, then verifies late completion
permits cleanup. The same regression fails at the extra-wait assertion on
`2e69ef6`. Existing key fault/PN/CAM, overlapping waiter, FE transaction,
RX BA, NI retirement, inflight release and authorization tests pass.

The driver compiles for ARM64 against an isolated copy of the prepared 6.18.55
kernel. No hardware module reload or firmware installation was performed.
This removes another completion-wait amplification path; it does not explain
the first missing/rejected RPQ, remove H2C or RCU waits, or establish a cure for
all SAE/RCU stalls. WPA2 has also exhibited the recorded retirement failure.

## Integration

Changes are isolated on `fix/network-feedback-20261103`, based on `2e69ef6`.
The shared source and its active build tree are not modified by this work.
Current shared edits were copied and checked for patch compatibility; future
concurrent changes must be checked again before integration. The existing
retirement fix `85e6eb3` is a prerequisite already contained in the base.
The independent workflow checks these regressions without editing the active
release or general PR workflows.

2.5G NI4 already has FE registration, ingress admission and egress mapping.
There is no evidence-based driver change for that port in this patch. The blue
`lan1` has no cable carrier in the captured device, so physical FE forwarding
and sustained 2.5G throughput remain unverified.

## Wireless Client and EPON feedback (November 2026)

The saved netifd configuration in `logs/wifi-native-uci-after-acl.txt` uses a
`platform/soc/...` radio path. LuCI only recognized the shorter `soc/...` key,
so Join Network could leave the AP on the radio selected for Client. The native
driver accepts only one of AP, STA and mesh per radio. Patch 116 lets both path
forms reach the existing replace-on-join behavior; use the other radio for the
downstream AP. `test_luci_feedback.py` passes the RPC backend's capability map
to the actual JavaScript guard. Association and DHCP were not tested on air.

[Issue #25](https://github.com/LeoooChen/PonWRT-TYFZA1/issues/25) reports TCP
stalls with hardware offload enabled and LCP negotiation failures with it off.
Two error paths were reproduced by running the driver code with injected faults:

- A single failed hardware flow deletion used to retry synchronously on every
  unrelated statistics request. With cleanup left to the existing worker,
  1,024 such requests trigger no delete retries. Other flows can still be
  retired; the failed flow keeps its cookie and hardware resources.
- During EPON offload disable, NI cleanup can fail after the PON classifier has
  already selected the CPU. An LLID change then used to route that slot back to
  FE. The classifier now tracks its destination independently of NI ownership.
  A partial table write is also retried on normal MPCP refresh once the hardware
  is idle; both business banks are repaired without changing the OAM rows.
  `test_pon_pdc_map.py` exercises both failures in asymmetric 10G EPON mode.
  `test_pon_data_path.py` checks VLAN 10 LCP Configure-Request and Ack bytes at
  the software transmit and receive endpoints.

These tests do not establish that a hardware timeout occurred on the reported
line, or reproduce the watchdog reset. For a remaining LCP stall, compare the
direction of Configure-Request/Ack on `pon0.10` with the PON `fe` and `pdc`
status and `pon0` carrier at the same instant, before toggling offload. No PPP
authentication data is needed. Software flow offload can be tested independently
with `flow_offloading=1` and `flow_offloading_hw=0`.

## IPv4 IPTV on VLAN 42 (issue #22)

[Issue #22](https://github.com/LeoooChen/PonWRT-TYFZA1/issues/22) reports a
picture breaking up only when the TYFZA1 terminates the optical line. In the
GPON family, the OLT can assign different groups to additional downstream GEMs
through the G.988 Class 281 IPv4 address table. Previously the ONU acknowledged
the table but programmed only the primary GEM. The table now uses the GEM and
secondary key for replacements and deletions. The additional GEMs inherit the
service VLAN policy; only the assigned IPv4 ranges pass, including inside PPPoE.
Range-only edits do not reprogram the optical hardware or cycle data carrier.
Install the OMCI daemon and kernel from the same build for this feature.

The OMCI/kernel tests exercise standard and extended table updates, and the FE
test checks that learned PPPoE bridge forwarding cannot bypass group admission.
The packet test sends IGMP reports upstream and checks RTP sequence and MPEG-TS
payload on VLAN 42 for both IPoE and PPPoE. These are driver tests, not an optical
line or rtp2httpd playback test. On a GPON-family line, check the affected
channel's group in `cat /sys/bus/platform/devices/4f5500000.pon/data_path`.
If the channel still breaks up, compare the RTP sequence on its ingress device
(`pon0.42` for IPoE, the IPTV PPP interface for PPPoE) with rtp2httpd's input.
LAN bridge snooping alone cannot recover packets already missing there. The
report does not identify the optical protocol; EPON does not use this OMCI table.
