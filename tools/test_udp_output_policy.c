// SPDX-License-Identifier: GPL-2.0-only
/* Connected UDP policy regression; optional isolated cgroup egress DROP. */
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <time.h>
#include <linux/bpf.h>
#include <linux/errqueue.h>
#include <linux/net_tstamp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <unistd.h>

int main(int argc, char **argv)
{
	struct sockaddr_in peer = { .sin_family = AF_INET, .sin_port = htons(55009) };
	unsigned int sent = 0, rejected = 0;
	int timestamp = argc == 3 && !strcmp(argv[2], "--timestamp");
	int fd, program = -1, group = -1;

	if (argc < 2 || inet_pton(AF_INET, argv[1], &peer.sin_addr) != 1)
		return 2;
	if (argc == 3 && !timestamp) {
		struct bpf_insn insns[] = {
			{ .code = BPF_ALU64 | BPF_MOV | BPF_K, .dst_reg = BPF_REG_0, .imm = 0 },
			{ .code = BPF_JMP | BPF_EXIT },
		};
		char license[] = "GPL", path[512], pid[32];
		union bpf_attr attr = {
			.prog_type = BPF_PROG_TYPE_CGROUP_SKB,
			.insn_cnt = 2,
			.insns = (unsigned long)insns,
			.license = (unsigned long)license,
			.expected_attach_type = BPF_CGROUP_INET_EGRESS,
		};
		program = syscall(__NR_bpf, BPF_PROG_LOAD, &attr, sizeof(attr));
		if (program < 0) { perror("BPF_PROG_LOAD"); return 3; }
		group = open(argv[2], O_RDONLY | O_DIRECTORY);
		if (group < 0) { perror("cgroup"); return 3; }
		memset(&attr, 0, sizeof(attr));
		attr.target_fd = group;
		attr.attach_bpf_fd = program;
		attr.attach_type = BPF_CGROUP_INET_EGRESS;
		if (syscall(__NR_bpf, BPF_PROG_ATTACH, &attr, sizeof(attr))) {
			perror("BPF_PROG_ATTACH"); return 3;
		}
		snprintf(path, sizeof(path), "%s/cgroup.procs", argv[2]);
		fd = open(path, O_WRONLY);
		int n = snprintf(pid, sizeof(pid), "%d", getpid());
		if (fd < 0 || write(fd, pid, n) != n) { perror("cgroup.procs"); return 3; }
		close(fd);
	}
	fd = socket(AF_INET, SOCK_DGRAM, 0);
	if (fd < 0 || connect(fd, (void *)&peer, sizeof(peer))) { perror("connect"); return 4; }
	if (timestamp) {
		int flags = SOF_TIMESTAMPING_TX_SOFTWARE | SOF_TIMESTAMPING_SOFTWARE |
			SOF_TIMESTAMPING_OPT_ID | SOF_TIMESTAMPING_OPT_TSONLY;
		if (setsockopt(fd, SOL_SOCKET, SO_TIMESTAMPING, &flags, sizeof(flags))) {
			perror("SO_TIMESTAMPING"); return 6;
		}
	}
	for (unsigned int i = 0; i < 64; i++) {
		unsigned int data = htonl(i);
		if (send(fd, &data, sizeof(data), 0) == sizeof(data))
			sent++;
		else
			rejected++;
		usleep(1000);
	}
	if (timestamp) {
		unsigned int stamps = 0;
		unsigned long long ids = 0;
		for (unsigned int attempt = 0; stamps < sent && attempt < 2000; attempt++) {
			char control[512], payload[64];
			struct iovec iov = {payload, sizeof(payload)};
			struct msghdr msg = {.msg_iov = &iov, .msg_iovlen = 1,
				.msg_control = control, .msg_controllen = sizeof(control)};
			int valid = 0, id = -1;
			if (recvmsg(fd, &msg, MSG_ERRQUEUE | MSG_DONTWAIT) < 0) {
				if (errno == EAGAIN) { usleep(1000); continue; }
				perror("timestamp recvmsg"); return 6;
			}
			for (struct cmsghdr *c = CMSG_FIRSTHDR(&msg); c; c = CMSG_NXTHDR(&msg, c)) {
				if (c->cmsg_level == SOL_SOCKET && c->cmsg_type == SCM_TIMESTAMPING) {
					struct scm_timestamping *ts = (void *)CMSG_DATA(c);
					valid = ts->ts[0].tv_sec || ts->ts[0].tv_nsec;
				}
				if (c->cmsg_level == SOL_IP && c->cmsg_type == IP_RECVERR) {
					struct sock_extended_err *e = (void *)CMSG_DATA(c);
					if (e->ee_origin == SO_EE_ORIGIN_TIMESTAMPING) id = e->ee_data;
				}
			}
			if (!valid || id < 0 || id >= 64 || (ids & (1ULL << id))) return 6;
			ids |= 1ULL << id; stamps++;
		}
		printf("{\"tx_timestamps\":%u,\"unique_ids\":%u}\n", stamps, __builtin_popcountll(ids));
		if (stamps != sent) return 6;
	}
	close(fd);
	if (group >= 0) {
		/* Keep the policy attached until an asynchronous TX batch has drained. */
		usleep(200000);
		union bpf_attr attr = { .target_fd = group, .attach_bpf_fd = program,
					.attach_type = BPF_CGROUP_INET_EGRESS };
		if (syscall(__NR_bpf, BPF_PROG_DETACH, &attr, sizeof(attr))) {
			perror("BPF_PROG_DETACH"); return 5;
		}
		close(group); close(program);
	}
	printf("{\"sent\":%u,\"rejected\":%u}\n", sent, rejected);
	return 0;
}

