// SPDX-License-Identifier: GPL-2.0-or-later
/* mac80211 Ethernet ingress and the shared NI/FE Wi-Fi identity lifetime. */
#include <linux/etherdevice.h>
#include <linux/if_vlan.h>
#include <linux/ip.h>
#include <linux/ipv6.h>
#include <linux/list.h>
#include <linux/module.h>
#include <linux/netfilter.h>
#include <linux/netfilter_netdev.h>
#include <linux/ppp_defs.h>
#include <linux/rtnetlink.h>
#include <linux/slab.h>
#include <linux/unaligned.h>
#include <net/cfg80211.h>
#include <net/netdev_rx_queue.h>
#include <net/rps.h>
#include "rtl9617c-ni.h"
#include <linux/rtl9617c-wifi.h>
#include <linux/rtl9617c-bridge.h>

#define RTL_WIFI_RPS_LOG 10

struct rtl_wifi_port {
	struct list_head list;
	struct rtl9617c_ni_wifi_endpoint endpoint;
	struct nf_hook_ops hook;
	unsigned int id;
	bool hooked;
#ifdef CONFIG_RFS_ACCEL
	struct rps_dev_flow_table rps;
#endif
};
static LIST_HEAD(wifi_ports);
static struct device *wifi_ni;

static unsigned int wifi_ingress(void *private, struct sk_buff *skb,
				const struct nf_hook_state *state)
{
	struct rtl_wifi_port *port = private;
	struct sk_buff *copy;
	__be16 protocol = skb->protocol;
	unsigned int offset = 0;
	int ret;

	/* A QM miss starts the same Linux ingress again with its original VIF.
	 * Clear only our provenance bit; all subsequent policy hooks still run. */
	if (skb->rtl9617c_wifi_miss) {
		skb->rtl9617c_wifi_miss = 0;
		return NF_ACCEPT;
	}
	if (!rtl9617c_ni_wifi_enabled(wifi_ni) || skb_is_gso(skb) ||
	    skb->ip_summed == CHECKSUM_PARTIAL || skb_mac_header_len(skb) != ETH_HLEN ||
	    is_multicast_ether_addr(eth_hdr(skb)->h_dest)) return NF_ACCEPT;
	if (protocol == htons(ETH_P_PPP_SES)) {
		u8 header[8], *pppoe = skb_header_pointer(skb, 0, sizeof(header), header);
		unsigned int ppp;

		if (!pppoe || pppoe[0] != 0x11 || pppoe[1]) return NF_ACCEPT;
		ppp = get_unaligned_be16(pppoe + 6);
		if (ppp != PPP_IP && ppp != PPP_IPV6) return NF_ACCEPT;
		protocol = htons(ppp == PPP_IP ? ETH_P_IP : ETH_P_IPV6);
		offset = sizeof(header);
	}
	if (protocol == htons(ETH_P_IP)) {
		struct iphdr header, *ip = skb_header_pointer(skb, offset, sizeof(header), &header);
		if (!ip || (ip->protocol != IPPROTO_TCP && ip->protocol != IPPROTO_UDP)) return NF_ACCEPT;
	} else if (protocol == htons(ETH_P_IPV6)) {
		struct ipv6hdr header, *ip = skb_header_pointer(skb, offset, sizeof(header), &header);
		if (!ip || (ip->nexthdr != IPPROTO_TCP && ip->nexthdr != IPPROTO_UDP)) return NF_ACCEPT;
	} else return NF_ACCEPT;
	/* eth_type_trans() already retained this header in the skb. Restore the
	 * data pointer for NI's copy without cloning an ordinary untagged frame. */
	if (!skb_vlan_tag_present(skb)) {
		skb_push(skb, ETH_HLEN);
		ret = rtl9617c_ni_wifi_lookup(wifi_ni, skb, port->id);
		if (!ret) return NF_STOLEN;
		skb_pull(skb, ETH_HLEN);
		return NF_ACCEPT;
	}
	copy = skb_copy_expand(skb, ETH_HLEN + VLAN_HLEN, 0, GFP_ATOMIC);
	if (!copy) return NF_ACCEPT;
	skb_push(copy, ETH_HLEN);
	memcpy(copy->data, skb_mac_header(skb), ETH_HLEN);
	skb_reset_mac_header(copy);
	if (skb_vlan_tag_present(copy)) {
		copy = __vlan_hwaccel_push_inside(copy);
		if (!copy) return NF_ACCEPT;
	}
	ret = rtl9617c_ni_wifi_lookup(wifi_ni, copy, port->id);
	if (ret) { kfree_skb(copy); return NF_ACCEPT; }
	consume_skb(skb);
	return NF_STOLEN;
}

bool rtl_wifi_owns_ingress(const struct nf_hook_ops *ops)
{
	return ops->hook == wifi_ingress;
}

static void wifi_receive(struct rtl9617c_ni_wifi_endpoint *endpoint,
			 struct napi_struct *napi, struct sk_buff *skb, bool forwarded)
{
	skb_reset_mac_header(skb);
	if (forwarded) {
		int depth = ETH_HLEN;
		skb->protocol = eth_hdr(skb)->h_proto;
		__vlan_get_protocol(skb, skb->protocol, &depth);
		skb_set_network_header(skb, depth);
		dev_queue_xmit(skb);
	} else {
		skb->protocol = eth_type_trans(skb, endpoint->netdev);
		skb->rtl9617c_wifi_miss = 1;
		/* NI already owns a NAPI poll. Keep its batching on FE misses too;
		 * the original VIF and provenance survive GRO and ingress policy. */
		napi_gro_receive(napi, skb);
	}
}

static struct rtl_wifi_port *wifi_port(struct net_device *netdev)
{
	struct rtl_wifi_port *port;
	list_for_each_entry(port, &wifi_ports, list)
		if (port->endpoint.netdev == netdev) return port;
	return NULL;
}

static int wifi_hook(struct rtl_wifi_port *port)
{
	struct net_device *netdev = port->endpoint.netdev;
	int ret = nf_register_net_hook(dev_net(netdev), &port->hook);

	if (ret)
		return ret;
	port->hooked = true;
#ifdef CONFIG_RFS_ACCEL
	rcu_assign_pointer(netdev->_rx->rtl9617c_wifi_rps, &port->rps);
#endif
	return 0;
}

static int wifi_add(struct net_device *netdev)
{
	struct rtl_wifi_port *port;
	size_t size = sizeof(*port);
	int ret;

	port = wifi_port(netdev);
	if (port)
		return port->hooked ? 0 : wifi_hook(port);
#ifdef CONFIG_RFS_ACCEL
	size = struct_size(port, rps.flows, BIT(RTL_WIFI_RPS_LOG));
#endif
	port = kvzalloc(size, GFP_KERNEL);
	if (!port) return -ENOMEM;
#ifdef CONFIG_RFS_ACCEL
	port->rps.log = RTL_WIFI_RPS_LOG;
	for (unsigned int i = 0; i < BIT(RTL_WIFI_RPS_LOG); i++)
		port->rps.flows[i].cpu = RPS_NO_CPU;
#endif
	port->endpoint.netdev = netdev;
	port->endpoint.receive = wifi_receive;
	ret = rtl9617c_ni_wifi_attach(wifi_ni, &port->endpoint);
	if (ret < 0) { kvfree(port); return ret; }
	port->id = ret;
	port->hook = (struct nf_hook_ops){.hook = wifi_ingress, .priv = port,
		.dev = netdev, .pf = NFPROTO_NETDEV, .hooknum = NF_NETDEV_INGRESS, .priority = INT_MIN};
	ret = wifi_hook(port);
	if (ret) {
		if (rtl9617c_ni_wifi_detach(wifi_ni, port->id)) {
			list_add_tail(&port->list, &wifi_ports);
			return ret;
		}
		rtl9617c_ni_fe_remove_port(wifi_ni, netdev);
		kvfree(port);
		return ret;
	}
	list_add_tail(&port->list, &wifi_ports);
	netdev_info(netdev, "native NE Wi-Fi interface ID%u registered\n", port->id);
	return 0;
}

static void wifi_del(struct rtl_wifi_port *port)
{
	int ret;
	if (port->hooked) {
		nf_unregister_net_hook(dev_net(port->endpoint.netdev), &port->hook);
		port->hooked = false;
	}
	ret = rtl9617c_ni_wifi_detach(wifi_ni, port->id);
	if (ret) {
		netdev_err(port->endpoint.netdev, "NI queue drain failed: %d; interface ID%u retained\n", ret, port->id);
		return;
	}
#ifdef CONFIG_RFS_ACCEL
	rcu_assign_pointer(port->endpoint.netdev->_rx->rtl9617c_wifi_rps, NULL);
#endif
	list_del(&port->list);
	kvfree_rcu_mightsleep(port);
}

static int wifi_event(struct notifier_block *notifier, unsigned long event, void *ptr)
{
	struct net_device *netdev = netdev_notifier_info_to_dev(ptr);
	struct rtl_wifi_port *port;
	bool supported;
	int ret;

	if (!netdev->ieee80211_ptr)
		return NOTIFY_DONE;
	supported = netdev->ieee80211_ptr->iftype == NL80211_IFTYPE_AP ||
		netdev->ieee80211_ptr->iftype == NL80211_IFTYPE_STATION;
	/* A down vif can change type without unregistering. Retire its old NI
	 * ownership on removal, and before a mesh/monitor vif starts receiving. */
	if (event == NETDEV_DOWN || event == NETDEV_UNREGISTER ||
	    (event == NETDEV_UP && !supported)) {
		port = wifi_port(netdev);
		if (port) wifi_del(port);
		/* A retained NI endpoint needs its FE port if AP/STA is reopened. */
		if (event == NETDEV_UNREGISTER ||
		    (event == NETDEV_UP && !wifi_port(netdev)))
			rtl9617c_ni_fe_remove_port(wifi_ni, netdev);
	} else if (supported && (event == NETDEV_REGISTER || event == NETDEV_UP)) {
		ret = wifi_add(netdev);
		if (ret) netdev_err(netdev, "native NE Wi-Fi registration failed: %d\n", ret);
	}
	return NOTIFY_DONE;
}
/* Publish the FE identity before nftables binds a recreated AP. */
static struct notifier_block wifi_notifier = {.notifier_call = wifi_event, .priority = 1};

int rtl_wifi_start(struct device *ni)
{
	int ret;
	wifi_ni = ni;
	ret = register_netdevice_notifier(&wifi_notifier);
	if (ret) wifi_ni = NULL;
	return ret;
}

void rtl_wifi_stop(void)
{
	struct rtl_wifi_port *port, *next;
	unregister_netdevice_notifier(&wifi_notifier);
	rtnl_lock();
	list_for_each_entry_safe(port, next, &wifi_ports, list) wifi_del(port);
	wifi_ni = NULL;
	rtnl_unlock();
}

int rtl9617c_wifi_setup_tc(struct net_device *netdev, enum tc_setup_type type, void *data)
{
	if (!wifi_ni) return -ENODEV;
	return rtl9617c_ni_fe_setup_tc(wifi_ni, netdev, type, data);
}
EXPORT_SYMBOL_GPL(rtl9617c_wifi_setup_tc);

int rtl9617c_wifi_peer_route(struct net_device *netdev, const u8 *address, unsigned int destination)
{
	if (!wifi_ni) return -ENODEV;
	return rtl9617c_ni_wifi_peer_route(wifi_ni, netdev, address, destination);
}
EXPORT_SYMBOL_GPL(rtl9617c_wifi_peer_route);

int rtl9617c_wifi_id(struct net_device *netdev)
{
	if (!wifi_ni) return -ENODEV;
	return rtl9617c_ni_wifi_id(wifi_ni, netdev);
}
EXPORT_SYMBOL_GPL(rtl9617c_wifi_id);

