#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
set -e

/usr/libexec/network/packet-steering.uc "$@"

online_mask=0
for range in $(tr ',' ' ' < /sys/devices/system/cpu/online); do
	cpu=${range%-*}
	while [ "$cpu" -le "${range#*-}" ]; do
		online_mask=$((online_mask | (1 << cpu)))
		cpu=$((cpu + 1))
	done
done

case "$1" in
	""|1) ni_cpus=$((0x4 & online_mask)) ;;
	*) ni_cpus=$((0xf & online_mask)) ;;
esac

# Keep the NI receive interrupt off the CPU servicing the radio interrupts.
if [ "$ni_cpus" -ne 0 ]; then
	ni_mask=$(printf '%x' "$ni_cpus")
	for irq in $(awk '$NF == "rtl9617c-rx0" { sub(":", "", $1); print $1 }' /proc/interrupts); do
		echo "$ni_mask" > "/proc/irq/$irq/smp_affinity"
		napi=/sys/class/net/lan4/threaded
		case "$1:$ni_mask" in
			:4|1:4)
				echo 1 > "$napi"
				[ -e /sys/class/net/lan4/gro_flush_timeout ] && echo 100000 > /sys/class/net/lan4/gro_flush_timeout
				[ -e /sys/class/net/lan4/napi_defer_hard_irqs ] && echo 2 > /sys/class/net/lan4/napi_defer_hard_irqs
				for process in /proc/[0-9]*; do
					read -r name 2>/dev/null < "$process/comm" || continue
					case "$name" in
						napi/lan4-*)
							taskset -p "$ni_mask" "${process##*/}" > /dev/null
							break
							;;
					esac
				done
				;;
			*)
				echo 0 > "$napi"
				[ -e /sys/class/net/lan4/gro_flush_timeout ] && echo 0 > /sys/class/net/lan4/gro_flush_timeout
				[ -e /sys/class/net/lan4/napi_defer_hard_irqs ] && echo 0 > /sys/class/net/lan4/napi_defer_hard_irqs
				;;
		esac
	done
fi

case "$1" in
	""|1) ;;
	*) exit 0 ;;
esac

# Keep local Wi-Fi ingress in CPU2's cache when threaded NI NAPI owns CPU2,
# avoiding cross-CPU RPS bounces into the TX softirq CPUs. Fall back to
# CPU1/CPU3 RPS if CPU2 is unavailable. PE forwarding bypasses RPS.
if [ "${ni_mask:-}" = "4" ]; then
	rps_mask=0
else
	rps_cpus=$((0xa & online_mask))
	[ "$rps_cpus" -ne 0 ] || exit 0
	rps_mask=$(printf '%x' "$rps_cpus")
fi
for driver in /sys/class/net/*/device/driver; do
	case "$(readlink "$driver")" in
		*/rtl_ax_ap)
			for queue in "${driver%/device/driver}"/queues/rx-*/rps_cpus; do
				echo "$rps_mask" > "$queue"
			done
			;;
	esac
done
