/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef RTL_AX_PHYSTS_H
#define RTL_AX_PHYSTS_H
#include "rx-geometry.h"

/* Shared ARM/PE eligibility. Negative means malformed, zero means ineligible. */
static inline int rtl_ax_ppdu_ra_layout(const u8 *data, unsigned int bytes,
	u8 ppdu_type, int to_self, u32 *phy_offset, u32 *first_user)
{
	u32 first, second, users, offset, user;
	const u8 *phy;
	u8 type;

	if (!to_self || ppdu_type == 6 || ppdu_type == 9 || ppdu_type == 10) return 0;
	if (bytes < 8) return -1;
	first = get_unaligned_le32(data); second = get_unaligned_le32(data + 4);
	users = first & 15;
	if (users > 8) return -1;
	offset = 8 + ((users + 1) & ~1U) * 4 + (first & BIT(29) ? 96 : 0) + ((second >> 16) & 255) * 8;
	if (offset > bytes || bytes - offset < 8) return -1;
	phy = data + offset;
	if (!(phy[0] & BIT(7)) || phy[1] * 8 != bytes - offset || phy[1] < 1) return -1;
	type = phy[0] & 31;
	/* Factory types0..5 and8 clear the to-self/user flags. */
	if (!users || type <= 5 || type == 8) return 0;
	user = get_unaligned_le32(data + 8);
	if (!(user & BIT(0)) || !(user & (BIT(1) | BIT(4))) || ((user >> 8) & 255) >= 128) return 0;
	if (phy[1] < 3 || (phy[8] & 31) > 1) return 0;
	if ((phy[8] & 31) == 1 && phy[1] < 5) return 0;
	*phy_offset = offset;
	*first_user = user;
	return 1;
}

static inline int rtl_ax_physts_due(u32 last, u32 now)
{
	return !last || now - last >= RTL_AX_RX_PHYSTS_INTERVAL_US;
}

/* Generic reports keep ACI/scan information. RSSI and CFO each get an
 * independent opportunity: a beacon must not consume a CFO data slot. */
static inline int rtl_ax_physts_admit(u32 last[3], u32 now, int ra, int cfo)
{
	if (!rtl_ax_physts_due(last[0], now) &&
	    !(ra && rtl_ax_physts_due(last[1], now)) &&
	    !(cfo && rtl_ax_physts_due(last[2], now)))
		return 0;
	last[0] = now;
	if (ra) last[1] = now;
	if (cfo) last[2] = now;
	return 1;
}
#endif

