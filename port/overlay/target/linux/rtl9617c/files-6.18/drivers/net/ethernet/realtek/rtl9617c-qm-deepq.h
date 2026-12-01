/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef RTL9617C_QM_DEEPQ_H
#define RTL9617C_QM_DEEPQ_H

#include "../../../../include/linux/rtl9617c-qm-layout.h"

#define RTL_DQ_BUFFER_BYTES 2048
#define RTL_DQ_MEMORY_BYTES (RTL_DQ_POOLS * RTL_DQ_BUFFERS * RTL_DQ_BUFFER_BYTES)
#define RTL_DQ_LAN_BYTES (RTL_DQ_BUFFERS * RTL_DQ_BUFFER_BYTES)
#define RTL_DQ_EQ_PRIVATE 1
#define RTL_DQ_EQ_SHARED 2

struct rtl_dq_io {
	void *context;
	unsigned int (*read)(void *context, unsigned int reg);
	void (*write)(void *context, unsigned int reg, unsigned int value);
	int (*indirect)(void *context, unsigned int reg, unsigned int value);
};

/* GPL aal-77c/aal_l3qm.c init_DQ_shared_dram, init_empty_buffer_DQ_1;
 * field layouts from the RTL9617C register header. No vendor reserved RAM. */
static inline int rtl_qm_deepq_prepare(const struct rtl_dq_io *io, unsigned int address,
	unsigned int lan_address)
{
	unsigned int pool, port, voq;
	unsigned int count = RTL_DQ_BUFFERS;
	unsigned int low = (count * 2) / 3;
	unsigned int high = low * 2;
	int ret;

	/* Keep PUC dequeue disabled until the native pools and credits are ready. */
	io->write(io->context, 0x610c, io->read(io->context, 0x610c) & ~0xffffU);
	for (pool = 0; pool <= RTL_DQ_POOLS; pool++) {
		unsigned int eq = pool == RTL_DQ_POOLS ? 0 : RTL_DQ_EQ_PRIVATE + pool;
		unsigned int cfg = 0x61e8 + eq * 20;
		unsigned int base = eq ? address + pool * RTL_DQ_LAN_BYTES : lan_address;
		unsigned int first = eq ? RTL_DQ_BID_START + pool * count : RTL9617C_WIFI_BID_END;

		io->write(io->context, cfg, base | 1U);
		io->write(io->context, cfg + 4, (count << 16) | first);
		io->write(io->context, cfg + 8, 5); /* 2KiB, hardware-owned, no CPU refill. */
		/* Linux coherent allocations use the same CCI alias as native CPU EQs. */
		io->write(io->context, cfg + 12, 0x61008060);
		io->write(io->context, cfg + 16, 2);
	}
	io->write(io->context, 0x6128, RTL_DQ_EQ_SHARED << 4);
	io->write(io->context, 0x612c, RTL_DQ_EQ_PRIVATE | (RTL_DQ_EQ_SHARED << 4));
	io->write(io->context, 0x68f8, (io->read(io->context, 0x68f8) & ~15U) | 10);
	/* Stock TYFZA1 selects ordinary 2KiB buffers, without jumbo packing. */
	io->write(io->context, 0x68b0, io->read(io->context, 0x68b0) & ~0xc8000000U);
	io->write(io->context, 0x958c, low | (high << 16));
	io->write(io->context, 0x959c, 0x3fff3fff); /* Group admission thresholds disabled. */
	io->write(io->context, 0x95a4, ~0U); /* PON DQ ports16..31 use port profile3. */
	/* WAN VOQ profile3: high/low derived from its shared native pool. */
	io->write(io->context, 0x95b4, 0);
	io->write(io->context, 0x95b8, (25U << 24) | (0x3fffU << 10) | 0x3ffU);
	io->write(io->context, 0x95bc, low | (count << 14) | 0xf0000000U);
	ret = io->indirect(io->context, 0x95b0, 0xc0000003U);
	if (ret)
		return ret;
	io->write(io->context, 0x95a0, io->read(io->context, 0x95a0) | (0x3ffU << 16));
	for (port = 8; port < 32; port++) {
		if (port >= 13 && port < 16)
			continue;
		io->write(io->context, 0x6148 + port * 4, port >= 16);
		io->write(io->context, 0x63c4 + port * 4, 255);
		io->write(io->context, 0x6444 + port * 8, 0x01010101);
		io->write(io->context, 0x6448 + port * 8, 0x01010101);
		io->write(io->context, 0x95ac, count | (1U << 14) | (count << 16) | (1U << 30));
		ret = io->indirect(io->context, 0x95a8, 0xc0000000U | port);
		if (ret)
			return ret;
		for (voq = port * 8; voq < port * 8 + 8; voq++) {
			io->write(io->context, 0x95c4, 3);
			ret = io->indirect(io->context, 0x95c0, 0xc0000000U | voq);
			if (ret)
				return ret;
		}
	}
	io->write(io->context, 0xa1c8, io->read(io->context, 0xa1c8) | 0x1f);
	return 0;
}

static inline int rtl_qm_lan_dq_rate(const struct rtl_dq_io *io, unsigned int port,
	unsigned int speed_mbps, unsigned int frame_bytes)
{
	unsigned int index = 8 + port, burst = (frame_bytes + 255) / 256;
	unsigned int min_burst = (speed_mbps + 511) / 512;
	int ret = io->indirect(io->context, 0x9310, 0x80000000U | index);

	if (ret)
		return ret;
	if (burst < min_burst)
		burst = min_burst;
	io->write(io->context, 0x9318, (burst << 26) | (speed_mbps << 10));
	io->write(io->context, 0x9314, (io->read(io->context, 0x9314) & ~0x1ffU) |
		0x80U | (burst >> 6));
	return io->indirect(io->context, 0x9310, 0xc0000000U | index);
}
#endif
