/* SPDX-License-Identifier: GPL-2.0-only */
#define RX_STATUS RTL_AX_RX_WORK_STATUS
#define RX_SLOW_RING RTL_AX_RX_ARM_RING
#define RX_PEER_CONFIG 0x10000
#define RX_ARM_DONE BIT(30)
#define RX_NI_PENDING BIT(31)
#define RX_MPDU_BATCH 32
/* Transient return value only; never stored as payload ownership. */
#define RX_NI_BUSY BIT(29)

static void __attribute__((section(".entry_tail"), noinline)) rx_idle_put(volatile u32 *mailbox, u8 *memory, u32 id,
	const u32 *addresses)
{
	u32 count = mailbox[RTL_AX_RX_IDLE_COUNT];
	volatile u32 *tag = uncached(addresses[id]);
	*tag = 0;
	/* Complete the clear before a new PCIe DMA may write this tag. */
	(void)*tag;
	*(u32 *)(memory + RTL_AX_RX_IDLE_IDS + count * 4) = id;
	mailbox[RTL_AX_RX_IDLE_COUNT] = count + 1;
}

static void __attribute__((noinline)) rx_buffer_recycle(volatile u32 *mailbox, u8 *memory, const u32 *addresses)
{
	u32 *held = (void *)(memory + RTL_AX_RX_NI_TAIL);
#pragma clang loop unroll(disable)
	for (u32 i = 0; i < 2; i++) {
		if (!held[i * 2]) continue;
		/* Stock NI completion retains the last two consumed descriptors. */
		if ((int)((mailbox[91] - held[i * 2 + 1] - 2) << 1) < 0) continue;
		rx_idle_put(mailbox, memory, held[i * 2] - 1, addresses);
		held[i * 2] = 0;
	}
}

static void __attribute__((noinline)) rx_work_recycle(volatile u32 *mailbox, u8 *memory, const u32 *addresses)
{
	u32 read = mailbox[RTL_AX_RX_WORK_READ];
	u32 process = mailbox[RTL_AX_RX_WORK_PROCESS], ni_read = mailbox[91];
	while (read != process) {
		/* Acquire ARM completion before returning a payload to RXQ. */
		sync();
		u32 *status = (void *)(memory + RX_STATUS + read * 4);
		u32 owner = *status;
		u32 id = *(u32 *)(memory + RTL_AX_RX_WORK_IDS + read * 4) & ~RTL_AX_RX_WORK_OLD;
		if (owner & RX_NI_PENDING) {
			u32 end = owner & ~RX_NI_PENDING;
			if ((int)((ni_read - end) << 1) < 0) break;
			if ((int)((ni_read - end - 2) << 1) < 0) {
				u32 *held = (void *)(memory + RTL_AX_RX_NI_TAIL);
				u32 index = held[0] ? 1 : 0;
				held[index * 2] = id + 1;
				held[index * 2 + 1] = end;
			} else rx_idle_put(mailbox, memory, id, addresses);
		} else {
			if (!(owner & RX_ARM_DONE)) break;
			rx_idle_put(mailbox, memory, id, addresses);
		}
		*status = 0;
		read = (read + 1) & 255;
	}
	mailbox[RTL_AX_RX_WORK_READ] = read;
}

static inline u8 *__attribute__((always_inline)) rx_prefix(u32 *out, const u8 *data, u32 words)
{
	/* DMA payload stays uncached. Parse its small prefix in private DMEM,
	 * using aligned DDR reads even when the WLAN header is only 2-aligned. */
	const u32 *in = (const void *)((u32)data & ~3U);
#pragma clang loop unroll(full)
	for (u32 i = 0; i < words; i++) out[i] = in[i];
	return (u8 *)out + ((u32)data & 3);
}

/* Admission compares the staged WLAN prefix with eight-byte aligned
 * address records. Read each reference word once, ignoring record padding.
 * The staged prefix includes the two bytes after each six-byte address. */
static inline u32 __attribute__((always_inline)) rx_address_equal(const u8 *frame, const u32 *address)
{
	return ((const struct packed_word *)frame)->value == address[0] &&
		!((((const struct packed_word *)(frame + 4))->value ^ address[1]) & 0xffff);
}

static u32 __attribute__((section(".rxq"), noinline, minsize)) rx_frame(
	volatile u32 *mailbox, u8 *buffer, u8 **frame, u32 *length, u32 *station, u32 *prefix)
{
	u32 info = *(u32 *)buffer, wd = *(u32 *)(buffer + 4);
	u32 bytes = wd & 0x3fff, written = info & 0x3fff;
	u32 offset = 4 + (wd & BIT(31) ? 32 : 16) + ((wd >> 14) & 3) * 2 + ((wd >> 28) & 7) * 16;
	if (wd & BIT(23)) offset += 4;
	if ((wd >> 24 & 15) || (info & 0xc000) != 0xc000 ||
	    written > 12288 || offset + bytes > written || bytes < 54) return 0;
	u32 crypto = *(u32 *)(buffer + 16);
	if (!(crypto & BIT(2)) || crypto & (BIT(1) | BIT(9) | BIT(10))) return 0;
	u8 *data = rx_prefix(prefix, buffer + offset, 10);
	u32 fc = data[0] | (u32)data[1] << 8;
	/* Check the DS direction against the admitted peer after MACID lookup. */
	if ((fc & 0x44ff) != 0x4088) return 0;
	if (data[22] & 15) return 0;
	u8 *memory = uncached(mailbox[187]);
	u8 *states = uncached(mailbox[106]);
	u32 macid = 128;
	/* Original RX WD5: MACID[23:16], address-CAM-valid[28]. */
	if (wd & BIT(31) && *(u32 *)(buffer + 24) & BIT(28)) macid = buffer[26];
	else for (u32 id = 1; id < 128; id++) {
		if (!(*(u32 *)(states + RX_PEER_CONFIG + id * 4) & BIT(31))) continue;
		u8 *address = memory + 0xe400 + id * 8;
		if (rx_address_equal(data + 10, (const u32 *)address)) { macid = id; break; }
	}
	if (macid >= 128) return 0;
	if (!*(volatile u32 *)(memory + 0x11a00 + macid * 4)) return 0;
	u32 config = *(u32 *)(states + RX_PEER_CONFIG + macid * 4);
	if (!(config & BIT(31))) return 0;
	u32 client = !!(*(u32 *)(memory + 0xd000 + macid * 32 + 16) & BIT(23));
	if ((fc & 0x0300) != (client ? 0x0200 : 0x0100)) return 0;
	u8 *peer = memory + 0xe400 + macid * 8;
	u8 *ap = memory + MAILBOX_OFFSET + 64;
	if (!rx_address_equal(data + 4, (const u32 *)ap) ||
	    !rx_address_equal(data + 10, (const u32 *)peer)) return 0;
	u32 header = fc & 0x80 ? 26 : 24;
	if (fc & 0x8000) header += 4;
	/* mac80211 handles PS transitions and trigger-enabled U-APSD frames. */
	u32 sleeping = !!(fc & BIT(12));
	u32 old_sleeping = !!*(u32 *)(memory + 0xe800 + macid * 16);
	u32 trigger_tids = (config >> 16) & 255;
	if (!client && (sleeping != old_sleeping || (sleeping && (trigger_tids & BIT(data[24] & 15))))) {
		mailbox[121]++;
		return 0;
	}
	if (data[header + 3] != (0x20 | (config & 3) << 6)) return 0;
	if (bytes < header + 28) return 0;
	*frame = buffer + offset; *length = bytes; *station = macid;
	return header;
}

static u32 __attribute__((section(".rxq"), noinline, minsize)) rx_encap_protocol(const u8 *wire, u32 bytes, u32 type)
{
	for (u32 tags = 0; tags < 2 && (type == 0x8100 || type == 0x88a8); tags++) {
		if (bytes < 4 || ((wire[0] & 15) == 15 && wire[1] == 255)) return 0;
		type = (u32)wire[2] << 8 | wire[3]; wire += 4; bytes -= 4;
	}
	if (type == 0x8864) {
		if (bytes < 8 || wire[0] != 0x11 || wire[1]) return 0;
		u32 sid = (u32)wire[2] << 8 | wire[3], length = (u32)wire[4] << 8 | wire[5];
		if (!sid || sid == 65535 || length < 2 || length > bytes - 6 || wire[6]) return 0;
		type = wire[7] == 0x21 ? 0x0800 : wire[7] == 0x57 ? 0x86dd : 0;
		wire += 8; bytes = length - 2;
	}
	u32 protocol, payload;
	if (type == 0x0800) {
		if (bytes < 20 || wire[0] != 0x45 || (wire[6] & 0xbf) || wire[7]) return 0;
		u32 length = (u32)wire[2] << 8 | wire[3];
		if (length < 20 || length > bytes) return 0;
		protocol = wire[9]; payload = length - 20; wire += 20;
	} else if (type == 0x86dd) {
		if (bytes < 40 || wire[0] >> 4 != 6) return 0;
		payload = (u32)wire[4] << 8 | wire[5];
		if (payload > bytes - 40) return 0;
		protocol = wire[6]; wire += 40;
	} else return 0;
	if (protocol == 17) return payload >= 8 && ((u32)wire[4] << 8 | wire[5]) == payload;
	if (protocol != 6 || payload < 20) return 0;
	u32 header = (wire[12] >> 4) * 4;
	return header >= 20 && header <= payload;
}

static u32 __attribute__((section(".rxq"), noinline)) rx_protocol(const u8 *llc, const u8 *wire, u32 bytes)
{
	if (((const struct packed_word *)llc)->value != 0x0003aaaa) return 0;
	u32 type = ((const struct packed_word *)(llc + 4))->value;
	if (type == 0x00080000) return llc[8] == 0x45 && (llc[17] == 6 || llc[17] == 17);
	if (type == 0xdd860000) return (llc[8] >> 4) == 6 && (llc[14] == 6 || llc[14] == 17);
	if (type != 0x64880000 && type != 0x00810000 && type != 0xa8880000) return 0;
	return rx_encap_protocol(wire + 8, bytes - 8, (u32)llc[6] << 8 | llc[7]);
}

/* RXBD shift and A-MSDU padding keep Ethernet headers halfword aligned.
 * Avoid split-word stores to uncached payload memory. Read all source words
 * first so the exact twelve-byte move also preserves overlapping headers. */
static inline void __attribute__((always_inline)) rx_ethernet_move(u8 *out, const u32 *in)
{
	u32 a = in[0], b = in[1], c = in[2];
	if (!((u32)out & 3)) {
		((u32 *)out)[0] = a; ((u32 *)out)[1] = b; ((u32 *)out)[2] = c;
	} else if (!((u32)out & 1)) {
		*(u16 *)out = a;
		*(u32 *)(out + 2) = (a >> 16) | (b << 16);
		*(u32 *)(out + 6) = (b >> 16) | (c << 16);
		*(u16 *)(out + 10) = c >> 16;
	} else {
		unaligned_word(out, a); unaligned_word(out + 4, b);
		unaligned_word(out + 8, c);
	}
}

static inline u32 __attribute__((always_inline)) rx_cpu_epp_peak(volatile u32 *ni)
{
	u32 peak = 0;
	/* Stock ca_ni_rx_poll uses STATUS0's CPU0 byte to skip empty COS queues. */
	u32 active = ni[0x659c / 4] & 255;
#pragma clang loop unroll(disable)
	for (u32 cos = 0; cos < 8; cos++) {
		if (!(active & BIT(cos))) continue;
		u32 wr = ni[0x7000 / 4 + cos];
		u32 rd = ni[0x7100 / 4 + cos];
		u32 used = ((wr - rd) & RTL_QM_EPP_RING_MASK) / RTL_QM_COMMAND_BYTES;
		if (used > peak) peak = used;
	}
	return peak;
}

static u32 __attribute__((section(".rxq"), noinline)) rx_epp_retry(
	volatile u32 *mailbox, volatile u32 *ni, u32 write, u32 frames)
{
	volatile u32 *vp = (void *)mailbox[88];
	u32 read = mailbox[91];
	u32 completed = (vp[0x1c / 4] - read) & RTL_AX_NI_TX_MASK;

	if (!completed) return 0;
	read += completed;
	mailbox[91] = read;
	/* Sample EPP after VP completion. The batch snapshot can count
	 * consumed descriptors both in flight and in the published EPPs. */
	return rx_cpu_epp_peak(ni) + ((write - read) & RTL_AX_NI_TX_MASK) + frames <= RTL_QM_EPP_GATE;
}

/* PE0 keeps the latest PN/SN for one TID locally until it publishes the
 * batch. ARM only sees complete records and their matching global count. */
struct rx_uplink_batch {
	volatile u32 *state;
	u32 next, pn_low, pn_high;
	u32 mpdus, msdus, rx_bytes, ni_bytes;
};

static void __attribute__((section(".rxq"), noinline)) rx_uplink_publish(
	volatile u32 *mailbox, struct rx_uplink_batch *batch)
{
	volatile u32 *state = batch->state;
	if (!state) return;

	u32 generation = state[6] + 1, previous = state[3];
	u32 accepted = previous + batch->mpdus;
	state[6] = generation; sync();
	state[1] = batch->pn_low; state[2] = batch->pn_high;
	state[0] = BIT(31) | batch->next;
	state[3] = accepted; state[4] += batch->rx_bytes; state[5] += batch->msdus;
	sync(); state[6] = generation + 1;
	mailbox[96] += batch->msdus; mailbox[97] += batch->ni_bytes;
	if ((previous ^ accepted) & ~1023U) pe_event(mailbox);
	batch->state = 0;
}

static u32 __attribute__((section(".rxq"), noinline)) rx_uplink(
	volatile u32 *mailbox, u8 *buffer, u32 buffer_dma, u32 *reorder,
	struct rx_uplink_batch *batch)
{
	if (!mailbox[88] || !mailbox[93]) return 0;
	/* With FE off, Linux owns TCP/UDP too; leave the original MPDU intact. */
	volatile u32 *ni = (void *)0xb0000000;
	if ((ni[0x2300 / 4] & (BIT(31) | BIT(13))) != (BIT(31) | BIT(13)) ||
	    !(ni[0x38c4 / 4] & BIT(31))) return 0;
	u32 prefix[10], sub_prefix[9];
	u8 *wire; u32 length, macid;
	u32 header = rx_frame(mailbox, buffer, &wire, &length, &macid, prefix);
	if (!header) { mailbox[107]++; return 0; }
	u8 *frame = (u8 *)prefix + ((u32)wire & 3);
	u32 client = !!(frame[1] & 2);
	u32 tid = frame[24] & 15, amsdu = frame[24] & 0x80;
	u32 sequence = (frame[22] | (u32)frame[23] << 8) >> 4;
	u8 *states = uncached(mailbox[106]);
	volatile u32 *state = (void *)(states + (macid * 16 + tid) * 32);
	u8 *iv = frame + header, *data = wire + header + 8;
	u32 pn_low = iv[0] | (u32)iv[1] << 8 | (u32)iv[4] << 16 | (u32)iv[5] << 24;
	u32 pn_high = iv[6] | (u32)iv[7] << 8;
	u32 pending = batch->state == state;
	u32 ba = pending ? BIT(31) | batch->next : state[0];
	if (!(ba & BIT(31))) { mailbox[108]++; return 0; }
	u32 expected = ba & 4095, out_of_order = expected != sequence;
	u32 last_high = pending ? batch->pn_high : state[2];
	u32 replay = pn_high < last_high ||
		(pn_high == last_high && pn_low <= (pending ? batch->pn_low : state[1]));
	if (out_of_order) {
		mailbox[109]++;
		/* A retried MPDU already behind the BA head and accepted PN is
		 * a duplicate. Recycle it without serializing fresh RX through ARM. */
		if ((frame[1] & 8) && ((sequence - expected) & 4095) >= 2048 && replay)
			return RX_ARM_DONE;
		if (((sequence - expected) & 4095) >= state[7]) return 0;
	}
	if (replay) { mailbox[110]++; return 0; }
	if (out_of_order) {
		u32 order = ((macid * 16 + tid) << 12) | expected;
		u32 key = BIT(23) | (mailbox[RTL_AX_RX_WORK_PROCESS] << 24) | order;
		u8 *memory = (u8 *)mailbox - MAILBOX_OFFSET;
		/* This untouched head passed the complete protocol walk before
		 * starting this scan. Retry the gap, not every A-MSDU subframe. */
		if (*(u32 *)(memory + RTL_AX_RX_REORDER_SEARCH) == key) {
			*reorder = order;
			return 0;
		}
	}
	struct { u32 addresses[3]; u32 range; } plan[63];
	/* Stock retains two completed descriptors and requires more than two
	 * free slots before each submission. The hardware read cursor alone
	 * does not release those prefetched descriptors. */
	u32 write = mailbox[90], read = mailbox[91], released = mailbox[118];
	if (read - released > 2) mailbox[118] = released = read - 2;
	u32 available = (released - write - 1) & RTL_AX_NI_TX_MASK;
	if (available <= 2) { mailbox[111]++; return RX_NI_BUSY; }
	available -= 2;
	if (available > 63) available = 63;
	u32 body = length - header - 20, offset = 0, frames = 1;
	if (!amsdu) {
		/* LLC + IPv4 + UDP is 36 bytes, producing a 42-byte NI frame. */
		const u8 *destination = frame + (client ? 4 : 16);
		if (body < 36 || body + 6 > 2048 || (destination[0] & 1) ||
		    !rx_protocol(rx_prefix(sub_prefix, data, 5), data, body)) return 0;
		u8 *addresses = (u8 *)plan[0].addresses;
		header_copy(addresses, destination, 6);
		header_copy(addresses + 6, frame + (client ? 16 : 10), 6);
		plan[0].range = (u32)(data - 6 - buffer) | (body + 6) << 16;
	} else {
		frames = 0;
		while (offset < body) {
			if (body - offset < 14 + 36) return 0;
			if (frames == available) {
				mailbox[111]++;
				return available == 63 ? 0 : RX_NI_BUSY;
			}
			u8 *sub = rx_prefix(sub_prefix, data + offset, 9);
			u32 bytes = (u32)sub[12] << 8 | sub[13];
			if (bytes < 36 || bytes + 6 > 2048 || bytes > body - offset - 14 || (sub[0] & 1) ||
			    !rx_protocol(sub + 14, data + offset + 14, bytes)) return 0;
			/* Three-address STA receives sources behind the AP, addressed to self. */
			if (client ? !mac_equal(sub, frame + 4) : !mac_equal(sub + 6, frame + 10)) return 0;
			plan[frames].addresses[0] = ((const struct packed_word *)sub)->value;
			plan[frames].addresses[1] = ((const struct packed_word *)(sub + 4))->value;
			plan[frames].addresses[2] = ((const struct packed_word *)(sub + 8))->value;
			plan[frames].range = (u32)(data + offset + 8 - buffer) | (bytes + 6) << 16;
			frames++;
			offset += bytes + 14;
			if (offset != body) offset = (offset + 3) & ~3U;
		}
		if (offset != body) return 0;
	}
	/* A protocol exception must reach ARM before later TIDs can run. */
	if (out_of_order) {
		*reorder = ((macid * 16 + tid) << 12) | expected;
		return 0;
	}
	if (rx_cpu_epp_peak(ni) + ((write - read) & RTL_AX_NI_TX_MASK) + frames > RTL_QM_EPP_GATE &&
	    !rx_epp_retry(mailbox, ni, write, frames)) {
		mailbox[111]++;
		return RX_NI_BUSY;
	}
	u32 config = *(u32 *)(states + RX_PEER_CONFIG + macid * 4);
	u32 descriptor_base = mailbox[89];
	u32 total_bytes = 0;
	/* Commit only after every subframe and the NI allowance are valid.
	 * The plan avoids a second traversal of uncached A-MSDU headers. */
	for (u32 n = 0; n < frames; n++) {
		u32 bytes = plan[n].range >> 16;
		u8 *ethernet = buffer + (plan[n].range & 65535);
		rx_ethernet_move(ethernet, plan[n].addresses);
		/* Stock Wi-Fi lookup maps the actual length (minimum 34), not
		 * ETH_ZLEN. Padding here would overwrite the next A-MSDU header. */
		u32 *descriptor = uncached(descriptor_base + ((write + n) & RTL_AX_NI_TX_MASK) * 8);
		descriptor[0] = buffer_dma + (u32)(ethernet - buffer);
		descriptor[1] = 0xa5000001U | bytes << 8 | ((config >> 8) & 63) << 1;
		total_bytes += bytes;
	}
	if (!pending) {
		rx_uplink_publish(mailbox, batch);
		batch->state = state;
		batch->mpdus = batch->msdus = batch->rx_bytes = batch->ni_bytes = 0;
	}
	batch->next = (sequence + 1) & 4095;
	batch->pn_low = pn_low; batch->pn_high = pn_high;
	batch->mpdus++; batch->msdus += frames;
	batch->rx_bytes += length - 4; batch->ni_bytes += total_bytes;
	(*(u32 *)((u8 *)mailbox - MAILBOX_OFFSET + RTL_AX_RX_PEER_BYTES + macid * 4)) += length - 4;
	if (amsdu) mailbox[113]++;
	/* The batch publishes PN/SN before ringing the NI doorbell. */
	mailbox[90] = write + frames;
	return RX_NI_PENDING | ((write + frames) & ~RX_NI_PENDING);
}

static u32 __attribute__((section(".rxq"), noinline, minsize)) rx_needs_arm_barrier(
	const u8 *buffer, u32 wd)
{
	u32 type = (wd >> 24) & 15;
	if (type) return !(BIT(type) & (BIT(1) | BIT(8) | BIT(10)));
	u32 offset = 4 + (wd & BIT(31) ? 32 : 16) + ((wd >> 14) & 3) * 2 +
		((wd >> 28) & 7) * 16 + (wd & BIT(23) ? 4 : 0);
	u32 fc = buffer[offset] & 0xfc;
	/* Complete, unprotected group Beacons neither enter QoS reorder nor
	 * change unicast peer PS. Leave fragments and other management fenced. */
	if (fc == 0x80 && (wd & 0x3fff) >= 40 &&
	    (buffer[offset + 4] & 1) && !(buffer[offset + 1] & 0x47) &&
	    !(buffer[offset + 22] & 15)) return 0;
	/* Stock control dispatch handles BAR/PS-Poll separately. These four
	 * control subtypes do not advance receive PN/SN or peer PS state. */
	return fc != 0xb4 && fc != 0xc4 && fc != 0xd4 && fc != 0x94;
}

static inline u32 __attribute__((always_inline)) rx_reorder(
	volatile u32 *mailbox, u8 *memory, u32 read, u32 order, struct rx_uplink_batch *batch,
	const u32 *addresses)
{
	u32 write = mailbox[RTL_AX_RX_WORK_WRITE];
	u32 *search = (void *)(memory + RTL_AX_RX_REORDER_SEARCH);
	/* Reuse a scan only for the same capture head and BA expectation. */
	u32 key = BIT(23) | (read << 24) | order;
	volatile u32 *bar = (void *)mailbox[2];
	/* Port0 TSF runs in microseconds. Allow a short RX retry to complete
	 * before transferring the entire TID to mac80211's reorder queue. */
	if (search[0] != key) search[2] = bar[0xc438 / 4];
	u32 scan = search[0] == key ? search[1] : (read + 1) & 255;
	search[0] = key;
	sync();
	/* Resume beyond this turn's budget; the original BA window is not16. */
	for (u32 budget = 0;
	     scan != write && budget < 16; scan = (scan + 1) & 255, budget++) {
		u32 *status = (void *)(memory + RX_STATUS + scan * 4);
		u32 hint = *status;
		if ((hint & RX_NI_PENDING) || hint == RX_ARM_DONE) continue;
		/* Hints apply only while this head owns the scan. Its ARM
		 * fallback may change PS/key state before a later head runs.
		 * A candidate always repeats full admission and PN checks. */
		if (hint && (hint >> 23) == read && !((hint ^ order) & 0x7ff000) &&
		    (hint & 4095) != (order & 4095)) continue;
		u32 item = *(u32 *)(memory + RTL_AX_RX_WORK_IDS + scan * 4);
		u32 dma = addresses[item & ~RTL_AX_RX_WORK_OLD];
		u8 *buffer = uncached(dma), *wire;
		u32 wd = *(u32 *)(buffer + 4);
		if (!rx_needs_arm_barrier(buffer, wd)) continue;
		u32 prefix[10], bytes, macid;
		if (!rx_frame(mailbox, buffer, &wire, &bytes, &macid, prefix)) return 0;
		u8 *frame = (u8 *)prefix + ((u32)wire & 3);
		u32 same_tid = macid == (order >> 16) &&
			(frame[24] & 15) == ((order >> 12) & 15);
		u32 sequence = (frame[22] | (u32)frame[23] << 8) >> 4;
		if (same_tid && sequence != (order & 4095)) {
			*status = read << 23 | (macid << 16) | (frame[24] & 15) << 12 | sequence;
			continue;
		}
		/* Each station/TID has independent reorder state. Commit an unrelated
		 * frame only through its complete NI/PN/SN validation. */
		u32 unused = 0, owner = rx_uplink(mailbox, buffer, dma, &unused, batch);
		if (owner == RX_NI_BUSY) {
			/* Retry this untouched slot, not the previous head's cursor. */
			search[1] = scan;
			return 1;
		}
		if (!owner) return 0;
		*status = owner;
		mailbox[191]++;
		if (same_tid) return 1;
		mailbox[RTL_AX_RX_CROSS_TID]++;
	}
	search[1] = scan;
	if (scan != write) return 1;
	/* Capture's cached producer may have been exhausted before another
	 * DMA batch arrived. Check that batch before handing the gap to ARM. */
	if (((write + 1) & 255) != mailbox[RTL_AX_RX_WORK_READ] &&
	    write == mailbox[RTL_AX_RX_WORK_WRITE] &&
	    mailbox[81] == mailbox[RTL_AX_RX_HW_PRODUCER]) {
		mailbox[RTL_AX_RX_HW_PRODUCER] = (bar[0x1218 / 4] >> 16) & 1023;
	}
	/* Finish PE0's known capture batch before giving an SN gap to ARM.
	 * A full work ring must fall back so ARM can release its head. */
	return ((write + 1) & 255) != mailbox[RTL_AX_RX_WORK_READ] &&
		(write != mailbox[RTL_AX_RX_WORK_WRITE] ||
		 mailbox[81] != mailbox[RTL_AX_RX_HW_PRODUCER] ||
		 (u32)(bar[0xc438 / 4] - search[2]) < 4000);
}

static void __attribute__((noinline)) rx_status_poll(volatile u32 *mailbox)
{
	volatile u32 *bar = (void *)mailbox[2];
	mailbox[RTL_AX_RX_HW_PRODUCER] = (bar[0x1218 / 4] >> 16) & 1023;
	u32 rdu = bar[0x10b4 / 4] & (BIT(19) | BIT(20));
	if (rdu) {
		mailbox[RTL_AX_RX_RDU] += !!(rdu & BIT(19));
		mailbox[RTL_AX_RPQ_RDU] += !!(rdu & BIT(20));
		bar[0x10b4 / 4] = rdu;
	}
}

static void __attribute__((noinline)) rx_completion_poll(volatile u32 *mailbox, const u32 *addresses)
{
	u8 *memory = (u8 *)mailbox - MAILBOX_OFFSET;
	if (mailbox[88]) {
		volatile u32 *vp = (void *)mailbox[88];
		mailbox[91] += ((vp[0x1c / 4] - mailbox[91]) & RTL_AX_NI_TX_MASK);
	}
	rx_buffer_recycle(mailbox, memory, addresses);
	rx_work_recycle(mailbox, memory, addresses);
}

void __attribute__((section(".rxq"), noinline)) pe_rxq(volatile u32 *mailbox, u32 budget, const u32 *addresses)
{
	if (!mailbox[80]) return;
	u8 *memory = (u8 *)mailbox - MAILBOX_OFFSET;
	u32 slot = mailbox[81], write = mailbox[RTL_AX_RX_WORK_WRITE];
	u32 read = mailbox[RTL_AX_RX_WORK_READ], count = mailbox[RTL_AX_RX_IDLE_COUNT];
	u32 tag = mailbox[82], captured = 0, descriptors = mailbox[134];
	u32 *map = (void *)(memory + RTL_AX_RX_SLOT_MAP);
	u32 *work = (void *)(memory + RTL_AX_RX_WORK_IDS);
	/* PE0 alone changes these cursors. Publish once after the capture batch;
	 * processing and ARM handoff cannot consume it before this call returns. */
	for (; captured < budget; captured++) {
		if (slot == mailbox[RTL_AX_RX_HW_PRODUCER]) rx_status_poll(mailbox);
		u32 next = (write + 1) & 255;
		if (next == read || mailbox[RTL_AX_RX_HW_PRODUCER] == slot) break;
		u32 id = map[slot];
		u32 info = *(volatile u32 *)uncached(addresses[id]);
		u32 next_tag = tag == 8191 ? 1 : tag + 1;
		if (((info >> 16) & 8191) != next_tag) {
			/* RDU remains observable even inside a cached producer batch. */
			rx_status_poll(mailbox);
			break;
		}
		sync();
		work[write] = id | (rtl_ax_rx_epoch_old(&mailbox[RTL_AX_PE_DFS_EPOCH], slot) ? RTL_AX_RX_WORK_OLD : 0);
		u32 replacement = *(u32 *)(memory + RTL_AX_RX_IDLE_IDS + --count * 4);
		map[slot] = replacement;
		volatile u32 *descriptor = uncached(descriptors + slot * 8);
		descriptor[1] = addresses[replacement];
		/* Drain the DDR address update before returning this RXBD to PCIe. */
		(void)descriptor[1];
		write = next;
		tag = next_tag;
		slot = (slot + 1) & 255;
	}
	if (!captured) return;
	sync();
	mailbox[RTL_AX_RX_IDLE_COUNT] = count;
	mailbox[RTL_AX_RX_WORK_WRITE] = write;
	mailbox[82] = tag;
	mailbox[86] += captured;
	mailbox[81] = slot;
}

static void __attribute__((noinline)) rx_notify_done(volatile u32 *mailbox)
{
	if (mailbox[83] == mailbox[81]) return;
	/* Stock _phl_refill_rxbd updates the batch before notify_rxdone.
	 * Publish on every exit, including a short/unready/full work batch. */
	sync();
	*(volatile u16 *)(mailbox[2] + 0x1218) = mailbox[81];
	mailbox[83] = mailbox[81];
}

static void __attribute__((section(".rxq"), noinline)) pe_rxq_batch(volatile u32 *mailbox, const u32 *addresses)
{
	/* Capture does not process work. One completion snapshot supplies the
	 * entire batch; newer NI/ARM releases are collected on the next turn. */
	rx_completion_poll(mailbox, addresses);
	pe_rxq(mailbox, RX_MPDU_BATCH, addresses);
	rx_notify_done(mailbox);
}

static u32 __attribute__((section(".rxq"), noinline, minsize)) pe_rx_work(
	volatile u32 *mailbox, struct rx_uplink_batch *batch, const u32 *addresses)
{
	u8 *memory = (u8 *)mailbox - MAILBOX_OFFSET;
	/* Only receive-state handlers serialize subsequent WLAN data. Factory
	 * paths separate reports; native PHY/DFS/C2H and ordinary control
	 * handlers do not update receive PN/SN or PS. */
	u32 software_only = 0;
	if (mailbox[RTL_AX_RX_ARM_BARRIER]) {
		if (mailbox[94] == mailbox[95]) {
			mailbox[RTL_AX_RX_ARM_BARRIER] = 0;
		} else {
			volatile u32 *ni = (void *)0xb0000000;
			/* With FE disabled, the ARM ring preserves the order. Keep
			 * the barrier set so re-enabling FE waits for its entire prefix. */
			if ((ni[0x2300 / 4] & (BIT(31) | BIT(13))) == (BIT(31) | BIT(13)) &&
			    (ni[0x38c4 / 4] & BIT(31))) return 0;
			software_only = 1;
		}
	}
	u32 read = mailbox[RTL_AX_RX_WORK_PROCESS];
	if (read == mailbox[RTL_AX_RX_WORK_WRITE]) return 0;
	/* Capture publishes the payload ID before the write cursor. */
	sync();
	/* Lookahead may forward a frame or finish discarding an old retry. */
	u32 completed = *(u32 *)(memory + RX_STATUS + read * 4);
	if ((completed & RX_NI_PENDING) || completed == RX_ARM_DONE) goto advance;
	u32 item = *(u32 *)(memory + RTL_AX_RX_WORK_IDS + read * 4), id = item & ~RTL_AX_RX_WORK_OLD;
	u32 buffer_dma = addresses[id];
	u8 *buffer = uncached(buffer_dma);
	u32 wd = *(u32 *)(buffer + 4), type = (wd >> 24) & 15;
	u32 physts_skip = 0;
	if (type == 1 && !software_only && mailbox[88] && mailbox[93]) {
		physts_skip = 1;
		if ((wd & BIT(23)) && ((mailbox[94] - mailbox[95]) & 255) < 192) {
			u32 bytes = wd & 0x3fff;
			u32 offset = 4 + (wd & BIT(31) ? 32 : 16) +
				((wd >> 14) & 3) * 2 + ((wd >> 28) & 7) * 16;
			if (bytes >= 12 && offset + bytes <= (*(u32 *)buffer & 0x3fff)) {
				u32 macid = (buffer[offset] & 15) && (buffer[offset + 8] & 1) &&
					buffer[offset + 9] < 128 ? buffer[offset + 9] : 0;
				u32 now = *(volatile u32 *)(mailbox[2] + 0xc438) | 1;
				u32 phy_offset = 0, user = 0;
				int ra = rtl_ax_ppdu_ra_layout(buffer + offset, bytes,
					*(u32 *)(buffer + 8) & 15,
					!!(*(u32 *)(buffer + 16) & BIT(0)), &phy_offset, &user) > 0;
				int cfo = ra && (buffer[offset + phy_offset + 8] & 31) == 1 &&
					(user & BIT(1)) && !(user & BIT(4));
				u32 *last = (void *)(memory + RTL_AX_RX_PHYSTS_QUALIFIED_TSF +
					macid * RTL_AX_RX_PHYSTS_CLOCKS * sizeof(u32));

				/* Occupancy <192 reserves room before any clock advances. */
				if (rtl_ax_physts_admit(last, now, ra, cfo))
					physts_skip = 0;
			}
		}
	}
	u32 reorder = 0, owner = ((item & RTL_AX_RX_WORK_OLD) && type == 8) || physts_skip ?
		RX_ARM_DONE : software_only ? 0 : rx_uplink(mailbox, buffer, buffer_dma, &reorder, batch);
	/* NI congestion retains the untouched head until the next completion
	 * poll, rather than feeding the same congested path through ARM. */
	if (owner == RX_NI_BUSY) return 0;
	if (reorder && rx_reorder(mailbox, memory, read, reorder, batch, addresses)) return 0;
	*(u32 *)(memory + RX_STATUS + read * 4) = owner;
	if (!owner) {
		u32 producer = mailbox[94];
		if (((producer + 1) & 255) == mailbox[95]) return 0;
		/* The ARM exception handler synchronizes PN/SN before dispatch. */
		rx_uplink_publish(mailbox, batch);
		u32 stateful = rx_needs_arm_barrier(buffer, wd);
		*(u32 *)(memory + RX_SLOW_RING + producer * 4) = read;
		sync();
		mailbox[94] = (producer + 1) & 255;
		if (stateful) mailbox[RTL_AX_RX_ARM_BARRIER] = 1;
		if (producer == mailbox[95]) pe_event(mailbox);
	}
	/* The next capture turn may recycle payloads behind this cursor. */
advance:
	*(u32 *)(memory + RTL_AX_RX_REORDER_SEARCH) = 0;
	sync();
	mailbox[RTL_AX_RX_WORK_PROCESS] = (read + 1) & 255;
	return 1;
}

/* A batch owns all newly prepared NI descriptors until this publication.
 * Its exit also publishes a short tail before waiting for ARM/NI/reorder. */
static void __attribute__((section(".rxq"), noinline)) rx_ni_publish(volatile u32 *mailbox)
{
	volatile u32 *vp = (void *)mailbox[88];
	sync();
	vp[0x18 / 4] = mailbox[90] & RTL_AX_NI_TX_MASK;
	vp[0x68 / 4] = 1;
}

static void __attribute__((section(".rxq"), noinline)) pe_rx_work_batch(volatile u32 *mailbox, const u32 *addresses)
{
	/* A queued packet checks the ARM acknowledgement before use. */
	if (mailbox[RTL_AX_RX_WORK_PROCESS] == mailbox[RTL_AX_RX_WORK_WRITE]) return;
	struct rx_uplink_batch batch;
	batch.state = 0;
	u32 submitted = mailbox[90];
#pragma clang loop unroll(disable)
	for (u32 budget = 0; budget < RX_MPDU_BATCH; budget++)
		if (!pe_rx_work(mailbox, &batch, addresses)) break;
	rx_uplink_publish(mailbox, &batch);
	if (submitted != mailbox[90]) rx_ni_publish(mailbox);
}
