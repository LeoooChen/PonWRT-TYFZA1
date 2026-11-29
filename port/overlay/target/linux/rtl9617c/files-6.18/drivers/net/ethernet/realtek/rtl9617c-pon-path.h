/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef RTL9617C_PON_PATH_H
#define RTL9617C_PON_PATH_H
#include "rtl9617c-pon-vlan.h"

#define RTL_ITU_VLAN_TAGGED 65533U
#define RTL_ITU_VLAN_UNTAGGED 65534U
#define RTL_ITU_VLAN_ANY 65535U

struct rtl_itu_path {
	unsigned short alloc_id, gem_id, vlan, tcont;
	unsigned char pbits, multicast, queue, encrypted, index, downstream_pbits;
	unsigned short vlan_profile[RTL_EVTO_STAGES];
	unsigned char vlan_exclude, unmarked_mode, default_priority, mapper_dscp[24];
	/* Trailing fields affect only software admission on a multicast GEM. */
	unsigned int group_first, group_last;
	unsigned char group_primary;
};

struct rtl_itu_paths {
	unsigned int count, profile_count;
	unsigned long long generation;
	struct rtl_itu_path path[RTL_ITU_PATH_MAX];
	unsigned char weights[32][8];
	struct rtl_evto_profile profile[];
};

static inline unsigned long rtl_itu_paths_bytes(const struct rtl_itu_paths *paths)
{
	return sizeof(*paths) + paths->profile_count * sizeof(paths->profile[0]);
}

/* Only software consumes IPv4 ranges. Adjacent ranges can share one GEM/VLAN
 * mapping; changing them does not require withdrawing GEMs or Linux carrier. */
static inline int rtl_itu_same_program(const struct rtl_itu_paths *a, const struct rtl_itu_paths *b)
{
	unsigned int i = 0, j = 0;
	const unsigned long config = __builtin_offsetof(struct rtl_itu_path, group_first);

	if (a->profile_count != b->profile_count || memcmp(a->weights, b->weights, sizeof(a->weights)) ||
	    memcmp(a->profile, b->profile, a->profile_count * sizeof(*a->profile))) return 0;
	while (i < a->count && j < b->count) {
		const struct rtl_itu_path *pa = &a->path[i++], *pb = &b->path[j++];

		if (memcmp(pa, pb, config)) return 0;
		if (!pa->multicast) continue;
		while (i < a->count && !memcmp(pa, &a->path[i], config)) i++;
		while (j < b->count && !memcmp(pb, &b->path[j], config)) j++;
	}
	return i == a->count && j == b->count;
}

static inline int rtl_itu_path_vlan(const struct rtl_itu_paths *paths, const struct rtl_itu_path *path,
	struct rtl_evto_packet *packet, unsigned int begin, unsigned int end, int downstream)
{
	for (unsigned int n = begin; n < end; n++) {
		unsigned int i = downstream ? end - 1 - (n - begin) : n;
		unsigned int id = path->vlan_profile[i];
		if (id != RTL_EVTO_NONE && !rtl_evto_apply(&paths->profile[id], packet, downstream)) return 0;
	}
	return 1;
}

static inline int rtl_itu_path_matches(const struct rtl_itu_path *path,
		unsigned int vlan)
{
	if (path->vlan == RTL_ITU_VLAN_UNTAGGED)
		return vlan == RTL_ITU_VLAN_ANY;
	if (path->vlan == RTL_ITU_VLAN_TAGGED && vlan == RTL_ITU_VLAN_ANY)
		return 0;
	if (path->vlan < RTL_ITU_VLAN_TAGGED && path->vlan != vlan)
		return 0;
	return 1;
}

static inline const struct rtl_itu_path *rtl_itu_path_transmit_vlan(const struct rtl_itu_paths *paths,
	const struct rtl_evto_packet *input, struct rtl_evto_packet *output)
{
	const struct rtl_itu_path *selected = 0;
	unsigned int best = 0;
	int conflict = 0;
	for (unsigned int i = 0; i < paths->count; i++) {
		const struct rtl_itu_path *path = &paths->path[i];
		struct rtl_evto_packet packet = *input;
		unsigned int rank = path->vlan < RTL_ITU_VLAN_TAGGED ? 4 : path->vlan == RTL_ITU_VLAN_ANY ? 0 : 2;
		if (path->multicast || !rtl_itu_path_vlan(paths, path, &packet, input->service_entry ? 2 : 0, 2, 0) ||
		    (path->vlan_exclude & (1U << packet.priority)) ||
		    !rtl_itu_path_matches(path, packet.count ? packet.tag[0].tci & 4095 : RTL_ITU_VLAN_ANY)) continue;
		if (!rtl_itu_path_vlan(paths, path, &packet, 2, 3, 0)) continue;
		if (!packet.count && path->unmarked_mode)
			packet.priority = path->unmarked_mode == 1 ? rtl_itu_dscp_priority(path->mapper_dscp, packet.dscp) : path->default_priority;
		if (!(path->pbits & (1U << packet.priority))) continue;
		if (rank < best) continue;
		if (rank > best) { selected = 0; best = rank; conflict = 0; }
		/* Mapper/IWTP rules can reject a candidate or change its wire tags. */
		if (!rtl_itu_path_vlan(paths, path, &packet, 3, RTL_EVTO_STAGES, 0)) continue;
		if (!selected) { selected = path; *output = packet; }
		else if (selected->index != path->index || packet.count != output->count ||
			packet.priority != output->priority || memcmp(packet.tag, output->tag,
				packet.count * sizeof(packet.tag[0]))) conflict = 1;
	}
	return conflict ? 0 : selected;
}

static inline const struct rtl_itu_path *rtl_itu_path_receive_vlan(const struct rtl_itu_paths *paths,
	unsigned int index, const struct rtl_evto_packet *input, struct rtl_evto_packet *output)
{
	const struct rtl_itu_path *selected = 0;
	for (unsigned int i = 0; i < paths->count; i++) {
		const struct rtl_itu_path *path = &paths->path[i];
		struct rtl_evto_packet packet = *input;
		if ((index != RTL_EVTO_NONE && path->index != index) ||
		    ((path->group_first || path->group_primary) && !(path->group_primary && input->ipv6) &&
		     (!path->group_first || input->ipv4_dst < path->group_first || input->ipv4_dst > path->group_last)) ||
		    !rtl_itu_path_vlan(paths, path, &packet, 2, RTL_EVTO_STAGES, 1) ||
		    !(path->downstream_pbits & (1U << packet.priority)) ||
		    !rtl_itu_path_matches(path, packet.count ? packet.tag[0].tci & 4095 : RTL_ITU_VLAN_ANY) ||
		    !rtl_itu_path_vlan(paths, path, &packet, input->service_entry ? 2 : 0, 2, 1)) continue;
		if (selected && (selected->index != path->index || packet.count != output->count)) return 0;
		if (selected) for (unsigned int n = 0; n < packet.count; n++)
			if (packet.tag[n].tci != output->tag[n].tci || packet.tag[n].tpid != output->tag[n].tpid) return 0;
		selected = path; *output = packet;
	}
	return selected;
}

static inline const struct rtl_itu_path *rtl_itu_path_select(const struct rtl_itu_paths *paths,
		unsigned int vlan, unsigned int priority)
{
	const struct rtl_itu_path *selected = 0;
	unsigned int i, best = 0;
	int conflict = 0;

	for (i = 0; i < paths->count; i++) {
		const struct rtl_itu_path *path = &paths->path[i];
		unsigned int rank = (path->vlan < RTL_ITU_VLAN_TAGGED ? 4 :
			path->vlan == RTL_ITU_VLAN_ANY ? 0 : 2);

		if (path->multicast || !(path->pbits & (1U << priority)) ||
		    (path->vlan_exclude & (1U << priority)) || !rtl_itu_path_matches(path, vlan))
			continue;
		if (!selected || rank > best) {
			selected = path;
			best = rank;
			conflict = 0;
		} else if (rank == best && selected->index != path->index) conflict = 1;
	}
	return conflict ? 0 : selected;
}

/* A Linux flowtable rule matches VID but carries no Ethernet PCP match. */
static inline const struct rtl_itu_path *rtl_itu_path_flow(const struct rtl_itu_paths *paths,
		unsigned int vlan)
{
	const struct rtl_itu_path *first = rtl_itu_path_select(paths, vlan, 0), *path;
	unsigned int priority;

	if (!first)
		return 0;
	for (priority = 1; priority < 8; priority++) {
		path = rtl_itu_path_select(paths, vlan, priority);
		if (!path || path->index != first->index || path->queue != first->queue)
			return 0;
	}
	return first;
}

/* Without receive GEM metadata, an offloaded ingress must resolve uniquely. */
static inline const struct rtl_itu_path *rtl_itu_path_downstream(const struct rtl_itu_paths *paths,
		unsigned int vlan, unsigned int pbits)
{
	const struct rtl_itu_path *first = 0;
	unsigned int i, covered = 0;

	for (i = 0; i < paths->count; i++) {
		const struct rtl_itu_path *path = &paths->path[i];

		if (path->multicast || !(path->downstream_pbits & pbits) || !rtl_itu_path_matches(path, vlan))
			continue;
		if (first && first->index != path->index)
			return 0;
		first = path;
		covered |= path->downstream_pbits;
	}
	return (covered & pbits) == pbits ? first : 0;
}
#endif
