/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef RTL_AX_AMSDU_QUEUE_H
#define RTL_AX_AMSDU_QUEUE_H
/* txsc_amsdu_enqueue@eaf00 and txsc_amsdu_deque_check@ead18,
 * ordinary tx_mode=0, size mode=1. Bits above the size/count carry
 * the host's two-second traffic decisions to the PE queue owner. */
#define RTL_AX_AMSDU_BATCH (1U << 24)
#define RTL_AX_AMSDU_SHORT_TIMER (1U << 25)
#define RTL_AX_AMSDU_MAX_SUBFRAMES 9U
#define RTL_AX_AMSDU_SUBFRAMES_SHIFT 26

static inline unsigned int rtl_ax_amsdu_queue_max_subframes(unsigned int policy)
{
	unsigned int limit = policy >> RTL_AX_AMSDU_SUBFRAMES_SHIFT;

	return limit ? limit : RTL_AX_AMSDU_MAX_SUBFRAMES;
}

static inline unsigned int rtl_ax_amsdu_queue_policy(unsigned int bytes,
	unsigned int num, unsigned int bandwidth, unsigned int band5g,
	unsigned int tx_kbits, unsigned int rx_kbits, unsigned int peer_max_subframes)
{
	unsigned int tx = tx_kbits >> 10, rx = rx_kbits >> 10;
	unsigned int limit = peer_max_subframes < RTL_AX_AMSDU_MAX_SUBFRAMES ?
		peer_max_subframes : RTL_AX_AMSDU_MAX_SUBFRAMES;

	if (limit == 1)
		return 0;
	return bytes | num << 16 |
		(limit << RTL_AX_AMSDU_SUBFRAMES_SHIFT) |
		(bandwidth == 3 && tx > 1300 ? RTL_AX_AMSDU_BATCH : 0) |
		(band5g && rx > 16 && rx < 680 && tx < 16 ? RTL_AX_AMSDU_SHORT_TIMER : 0);
}
static inline unsigned int rtl_ax_amsdu_queue_ready(unsigned int policy,
	unsigned int count, unsigned int bytes)
{
	unsigned int num = policy >> 16 & 255, size = policy & 65535;
	if (!num) return 1;
	return count >= rtl_ax_amsdu_queue_max_subframes(policy) ||
		(count >= num && bytes + count * 8 >= size);
}
static inline unsigned int rtl_ax_amsdu_queue_timeout(unsigned int policy)
{
	return policy & RTL_AX_AMSDU_SHORT_TIMER ? 500 : 1000;
}
#endif
