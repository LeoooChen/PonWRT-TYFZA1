/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Execute native DQ/PUC sequences against ownership and indirect-table models. */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "rtl9617c-qm-deepq.h"
#include "rtl9617c-pon-queue.h"

struct model {
	unsigned int registers[0x10000 / 4];
	unsigned int credits[32], voq_profile[256], bp[256];
	unsigned int calls, fail_at;
	unsigned int shaper_index;
};

static unsigned int read_reg(void *context, unsigned int reg)
{
	struct model *m = context;
	assert(reg < 0x10000 && !(reg & 3));
	return m->registers[reg / 4];
}

static void write_reg(void *context, unsigned int reg, unsigned int value)
{
	struct model *m = context;
	assert(reg < 0x10000 && !(reg & 3));
	m->registers[reg / 4] = value;
}

static int indirect(void *context, unsigned int reg, unsigned int value)
{
	struct model *m = context;
	unsigned int index = value & 255;
	assert(value & 0x80000000U);
	if (++m->calls == m->fail_at)
		return -1;
	if (reg == 0x95a8) {
		assert((index >= 8 && index <= 12) || (index >= 16 && index < 32));
		m->credits[index] = read_reg(m, 0x95ac);
	} else if (reg == 0x95c0) {
		assert((index >= 64 && index < 104) || index >= 128);
		m->voq_profile[index] = read_reg(m, 0x95c4);
	} else if (reg == 0x9310) {
		assert(index >= 8 && index <= 12);
		m->shaper_index = index;
	} else if (reg == 0x80e8) {
		if (value & 0x40000000U)
			m->bp[index] = read_reg(m, 0x80ec);
		else
			write_reg(m, 0x80ec, m->bp[index]);
	} else {
		assert(reg == 0x95b0 && index == 3);
	}
	return 0;
}

static void claim_pool(unsigned char *used, unsigned int first, unsigned int count)
{
	assert(first < RTL_QM_MAX_BIDS && count <= RTL_QM_MAX_BIDS - first);
	for (unsigned int bid = first; bid < first + count; bid++)
		assert(!used[bid]++);
}

int main(void)
{
	struct model m = {};
	struct rtl_dq_io io = {&m, read_reg, write_reg, indirect};
	unsigned int cpu_pool[10], cpu_before[10];

	/* CPU EQ4/5 must retain their original BID regions and coherent attributes. */
	for (unsigned int i = 0; i < 10; i++)
		cpu_pool[i] = cpu_before[i] = m.registers[(0x61e8 + 4 * 20) / 4 + i] = 0x12340000 + i;
	write_reg(&m, 0x68f8, 0xa5a50003);
	write_reg(&m, 0x68b0, ~0U);
	write_reg(&m, 0x610c, ~0U);
	write_reg(&m, 0xa1c8, 0x80008000);
	assert(rtl_qm_deepq_prepare(&io, 0x12000000, 0x15000000) == 0);
	assert(read_reg(&m, 0xa1c8) == 0x8000801f);
	assert(read_reg(&m, 0x61e8) == 0x15000001 && read_reg(&m, 0x6128) == 0x20);
	assert(read_reg(&m, 0x61ec) == ((RTL_DQ_BUFFERS << 16) | RTL9617C_WIFI_BID_END));
	assert(read_reg(&m, 0x68f8) == 0xa5a5000a && !(read_reg(&m, 0x68b0) & 0xc8000000U));
	assert(read_reg(&m, 0x610c) == 0xffff0000U); /* no premature dequeue */
	assert(read_reg(&m, 0x612c) == 0x21);
	unsigned char bid_used[RTL_QM_MAX_BIDS] = {};
	for (unsigned int pool = 0; pool < RTL_QM_CPU_POOLS; pool++)
		claim_pool(bid_used, pool * RTL_QM_BUFFERS_PER_EQ, RTL_QM_BUFFERS_PER_EQ);
	for (unsigned int pool = 0; pool < RTL_DQ_POOLS; pool++) {
		unsigned int cfg = 0x61e8 + (pool + 1) * 20;
		unsigned int address = read_reg(&m, cfg) & ~127U;
		unsigned int count = (read_reg(&m, cfg + 4) >> 16) & 0x3fff;
		unsigned int first = read_reg(&m, cfg + 4) & 0x3fff;
		assert(address == 0x12000000 + pool * RTL_DQ_BUFFERS * RTL_DQ_BUFFER_BYTES);
		assert(count == RTL_DQ_BUFFERS);
		assert(read_reg(&m, cfg + 8) == 5 && read_reg(&m, cfg + 12) == 0x61008060);
		assert(read_reg(&m, cfg + 16) == 2);
		claim_pool(bid_used, first, count);
	}
	for (unsigned int pool = 0; pool < RTL_QM_PE_POOLS; pool++)
		claim_pool(bid_used, RTL9617C_WIFI_BID_START + pool * RTL9617C_WIFI_BUFFERS,
			   RTL9617C_WIFI_BUFFERS);
	claim_pool(bid_used, RTL9617C_WIFI_BID_END, RTL_DQ_BUFFERS);
	for (unsigned int bid = 0; bid < RTL_QM_MAX_BIDS; bid++)
		assert(bid_used[bid] == (bid < RTL9617C_WIFI_BID_END + RTL_DQ_BUFFERS));
	for (unsigned int i = 0; i < 10; i++)
		assert(m.registers[(0x61e8 + 4 * 20) / 4 + i] == cpu_before[i] && cpu_pool[i] == cpu_before[i]);
	for (unsigned int port = 8; port < 32; port++) {
		if (port >= 13 && port < 16) {
			assert(!m.credits[port]);
			continue;
		}
		assert(read_reg(&m, 0x6148 + port * 4) == (port >= 16));
		assert(read_reg(&m, 0x63c4 + port * 4) == 255);
		assert(m.credits[port] == 0x42004200);
		for (unsigned int q = port * 8; q < port * 8 + 8; q++) assert(m.voq_profile[q] == 3);
	}
	assert(m.calls == 190);
	const unsigned int speeds[] = {10, 100, 1000, 2500};
	for (unsigned int speed = 0; speed < sizeof(speeds) / sizeof(speeds[0]); speed++) {
		write_reg(&m, 0x9314, 0x3ffffe00);
		assert(!rtl_qm_lan_dq_rate(&io, 3, speeds[speed], 1526));
		assert(m.shaper_index == 11 && read_reg(&m, 0x9318) == ((6U << 26) | (speeds[speed] << 10)));
		assert(read_reg(&m, 0x9314) == 0x3ffffe80);
	}
	for (unsigned int failure = 1; failure <= 2; failure++) {
		memset(&m, 0, sizeof(m)); m.fail_at = failure;
		assert(rtl_qm_lan_dq_rate(&io, 4, 2500, 1526) == -1 && m.calls == failure);
	}
	/* Every table failure is observable; dequeue stays disabled throughout. */
	for (unsigned int fail = 1; fail <= 190; fail++) {
		memset(&m, 0, sizeof(m)); m.fail_at = fail;
		write_reg(&m, 0x610c, ~0U);
		assert(rtl_qm_deepq_prepare(&io, 0x12000000, 0x15000000) == -1);
		assert(!(read_reg(&m, 0x610c) & 0xffff));
	}
	memset(&m, 0, sizeof(m));
	for (unsigned int i = 0; i < 256; i++) m.bp[i] = 0xa55a0000U | i;
	assert(rtl_pon_queue_backpressure(&io) == 0 && m.calls == 512);
	for (unsigned int i = 0; i < 256; i++)
		assert(m.bp[i] == (0xa55a0000U | (i < 128 ? i + 64 : 255)));
	for (unsigned int fail = 1; fail <= 512; fail++) {
		memset(&m, 0, sizeof(m));m.fail_at=fail;
		assert(rtl_pon_queue_backpressure(&io) == -1);
	}
	puts("Native LAN/PON DQ: disjoint pools, LAN wire rates, queue credits and PUC mappings passed");
	return 0;
}
