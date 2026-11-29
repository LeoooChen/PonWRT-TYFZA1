// SPDX-License-Identifier: GPL-2.0-only
/* Real skb checksum/layout regression. No packet is sent to a device. */
#include <linux/module.h>
#include <linux/skbuff.h>
#include <linux/udp.h>
#include <net/ip.h>

#define DATA_BYTES 512
#define OWN_BYTES (sizeof(struct udphdr) + DATA_BYTES)

static unsigned int calls, fail_at;

static int checksum_help(struct sk_buff *skb)
{
	if (++calls == fail_at)
		return -ENOMEM;
	return skb_checksum_help(skb);
}

#define skb_checksum_help checksum_help
#include "tx-checksum-under-test.h"
#undef skb_checksum_help

static u8 payload(unsigned int part, unsigned int offset)
{
	return part * 31 + offset * 17 + (offset >> 3);
}

static struct sk_buff *packet(unsigned int part, bool paged, bool shared)
{
	struct sk_buff *skb = alloc_skb(128 + (paged ? 0 : DATA_BYTES), GFP_KERNEL);
	struct udphdr *udp;
	u8 *data;
	unsigned int i;

	if (!skb)
		return NULL;
	skb_reserve(skb, 64);
	skb_reset_transport_header(skb);
	udp = skb_put_zero(skb, sizeof(*udp));
	udp->source = htons(10000 + part);
	udp->dest = htons(5209);
	udp->len = htons(OWN_BYTES);
	udp->check = ~csum_tcpudp_magic(htonl(0xc0000201), htonl(0xc0000202),
				       OWN_BYTES, IPPROTO_UDP, 0);
	if (paged) {
		struct page *page = alloc_page(GFP_KERNEL);

		if (!page) {
			kfree_skb(skb);
			return NULL;
		}
		data = page_address(page);
		skb_add_rx_frag(skb, 0, page, 0, DATA_BYTES, PAGE_SIZE);
		if (shared)
			skb_shinfo(skb)->flags |= SKBFL_SHARED_FRAG;
	} else {
		data = skb_put(skb, DATA_BYTES);
	}
	for (i = 0; i < DATA_BYTES; i++)
		data[i] = payload(part, i);
	skb->ip_summed = CHECKSUM_PARTIAL;
	skb->csum_start = skb_transport_header(skb) - skb->head;
	skb->csum_offset = offsetof(struct udphdr, check);
	return skb;
}

static int verify_part(struct sk_buff *skb, unsigned int part,
		       unsigned int children, bool paged, bool shared)
{
	u8 data[DATA_BYTES];
	unsigned int i, pages = paged && !shared ? DATA_BYTES : 0;

	if (skb->len != OWN_BYTES + children * OWN_BYTES ||
	    skb->data_len != pages + children * OWN_BYTES ||
	    skb_headlen(skb) != OWN_BYTES - pages ||
	    skb_shinfo(skb)->nr_frags != !!pages ||
	    skb->ip_summed != CHECKSUM_NONE)
		return -EINVAL;
	if (csum_tcpudp_magic(htonl(0xc0000201), htonl(0xc0000202), OWN_BYTES,
			     IPPROTO_UDP, skb_checksum(skb, 0, OWN_BYTES, 0)) ||
	    skb_copy_bits(skb, sizeof(struct udphdr), data, sizeof(data)))
		return -EBADMSG;
	for (i = 0; i < DATA_BYTES; i++)
		if (data[i] != payload(part, i))
			return -EBADMSG;
	return 0;
}

static int run_case(bool paged, unsigned int shared, unsigned int children,
		    unsigned int failure)
{
	struct sk_buff *head, *parts[3] = {};
	unsigned int i, count = children + 1;
	int ret = -ENOMEM;

	for (i = 0; i < count; i++) {
		parts[i] = packet(i, paged, shared & BIT(i));
		if (!parts[i])
			goto free_unlinked;
	}
	head = parts[0];
	if (children) {
		skb_shinfo(head)->frag_list = parts[1];
		if (children == 2)
			parts[1]->next = parts[2];
		for (i = 1; i < count; i++) {
			head->len += parts[i]->len;
			head->data_len += parts[i]->len;
			head->truesize += parts[i]->truesize;
		}
	}
	calls = 0;
	fail_at = failure;
	ret = rtl_ax_tx_checksum_finish(head);
	if (skb_shinfo(head)->frag_list != (children ? parts[1] : NULL) ||
	    (children == 2 && parts[1]->next != parts[2])) {
		ret = -EFAULT;
		goto free_linked;
	}
	if (failure) {
		if (ret != -ENOMEM || calls != failure)
			ret = -EIO;
		else {
			/* Failed processing must also leave an internally valid skb. */
			unsigned int remaining = paged &&
				(!(shared & BIT(0)) || failure == 1) ? DATA_BYTES : 0;

			ret = head->len == count * OWN_BYTES &&
			      head->data_len == children * OWN_BYTES + remaining &&
			      skb_headlen(head) == OWN_BYTES - remaining ? 0 : -EINVAL;
		}
		goto free_linked;
	}
	if (ret)
		goto free_linked;
	for (i = 0; i < count; i++) {
		ret = verify_part(parts[i], i, i ? 0 : children, paged, shared & BIT(i));
		if (ret)
			break;
	}
free_linked:
	kfree_skb(head);
	return ret;
free_unlinked:
	for (i = 0; i < count; i++)
		kfree_skb(parts[i]);
	return ret;
}

static int __init run_test(void)
{
	unsigned int paged, shared, children, failure, cases = 0;
	int ret;

	for (paged = 0; paged <= 1; paged++)
		for (children = 0; children <= 2; children++)
			for (shared = 0; shared < (1U << (children + 1)); shared++)
				for (failure = 0; failure <= children + 1; failure++) {
					ret = run_case(paged, shared, children, failure);
					if (ret) {
						pr_err("wifi_tx_checksum_test: result=%d paged=%u shared=%u children=%u failure=%u cases=%u\n",
						       ret, paged, shared, children, failure, cases);
						return ret;
					}
					cases++;
				}
	pr_info("wifi_tx_checksum_test: PASS %u real-skb layout/payload/checksum/failure cases\n", cases);
	return 0;
}

static void __exit finish_test(void) {}
module_init(run_test);
module_exit(finish_test);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Wi-Fi checksum layout and shared-page regression");

