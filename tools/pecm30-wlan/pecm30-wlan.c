// SPDX-License-Identifier: GPL-2.0
/*
 * pecm30-wlan - tiny nl80211 client for the PECM30 mainline bring-up.
 *
 * The phone runs a busybox-only initramfs and has no 'iw', but verifying the
 * Wi-Fi port needs nl80211 requests. Rather than cross-building libnl and iw,
 * this speaks generic netlink to nl80211 directly and links against nothing
 * but libc.
 *
 *   pecm30-wlan list              dump NL80211_CMD_GET_INTERFACE
 *   pecm30-wlan info              dump NL80211_CMD_GET_WIPHY
 *   pecm30-wlan scan [ifname]     trigger a scan, then dump the BSS list
 *   pecm30-wlan up [ifname]       bring the interface administratively up
 *   pecm30-wlan link [ifname]     show the current BSS (GET_STATION)
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <net/if.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#include <linux/genetlink.h>
#include <linux/netlink.h>
#include <linux/nl80211.h>

#define BUF_SZ 16384

static int nl_fd = -1;
static uint32_t nl_seq = 1;
static uint16_t nl80211_id;

/* ------------------------------------------------------------------------- */
/* message helpers                                                           */
/* ------------------------------------------------------------------------- */

struct msg {
	char buf[BUF_SZ];
	struct nlmsghdr *nlh;
};

static void msg_init(struct msg *m, uint8_t cmd, uint16_t flags)
{
	memset(m, 0, sizeof(*m));
	m->nlh = (struct nlmsghdr *)m->buf;
	m->nlh->nlmsg_len = NLMSG_LENGTH(GENL_HDRLEN);
	m->nlh->nlmsg_type = nl80211_id;
	m->nlh->nlmsg_flags = NLM_F_REQUEST | flags;
	m->nlh->nlmsg_seq = nl_seq++;
	((struct genlmsghdr *)NLMSG_DATA(m->nlh))->cmd = cmd;
	((struct genlmsghdr *)NLMSG_DATA(m->nlh))->version = 1;
}

static struct nlattr *attr_put(struct msg *m, uint16_t type,
			       const void *data, uint16_t len)
{
	struct nlattr *a;
	int total = NLA_HDRLEN + len;

	if (m->nlh->nlmsg_len + NLA_ALIGN(total) > sizeof(m->buf)) {
		fprintf(stderr, "attribute buffer overflow\n");
		exit(1);
	}

	a = (struct nlattr *)(m->buf + m->nlh->nlmsg_len);
	a->nla_type = type;
	a->nla_len = total;
	if (len)
		memcpy((char *)a + NLA_HDRLEN, data, len);
	memset((char *)a + total, 0, NLA_ALIGN(total) - total);
	m->nlh->nlmsg_len += NLA_ALIGN(total);
	return a;
}

static void attr_put_u32(struct msg *m, uint16_t type, uint32_t v)
{
	attr_put(m, type, &v, sizeof(v));
}


static void attr_put_str(struct msg *m, uint16_t type, const char *s)
{
	attr_put(m, type, s, strlen(s) + 1);
}




static int nl_send(struct msg *m)
{
	struct sockaddr_nl dst = { .nl_family = AF_NETLINK };
	struct iovec iov = { .iov_base = m->buf, .iov_len = m->nlh->nlmsg_len };
	struct msghdr mh = { .msg_name = &dst, .msg_namelen = sizeof(dst),
			     .msg_iov = &iov, .msg_iovlen = 1 };

	return sendmsg(nl_fd, &mh, 0) < 0 ? -errno : 0;
}

/* Returns 0 or a negative errno. */
static int nl_recv(uint32_t seq, void (*cb)(struct nlmsghdr *, void *),
		   void *ctx, bool dump)
{
	char buf[BUF_SZ];

	for (;;) {
		struct sockaddr_nl src;
		struct iovec iov = { .iov_base = buf, .iov_len = sizeof(buf) };
		struct msghdr mh = { .msg_name = &src, .msg_namelen = sizeof(src),
				     .msg_iov = &iov, .msg_iovlen = 1 };
		ssize_t n = recvmsg(nl_fd, &mh, 0);
		struct nlmsghdr *h;

		if (n < 0)
			return -errno;

		for (h = (struct nlmsghdr *)buf; NLMSG_OK(h, (unsigned int)n);
		     h = NLMSG_NEXT(h, n)) {
			if (h->nlmsg_seq != seq)
				continue;

			switch (h->nlmsg_type) {
			case NLMSG_ERROR: {
				struct nlmsgerr *e = NLMSG_DATA(h);

				if (e->error)
					return e->error;
				return dump ? 0 : 0;
			}
			case NLMSG_DONE:
				return 0;
			case NLMSG_NOOP:
				continue;
			default:
				if (cb)
					cb(h, ctx);
				/*
				 * A non-dump request gets exactly one reply and
				 * no NLMSG_DONE, so stop here or we block on the
				 * next recvmsg().
				 */
				if (!(h->nlmsg_flags & NLM_F_MULTI))
					return 0;
				break;
			}
		}
	}
}

/* ------------------------------------------------------------------------- */
/* attribute walking                                                         */
/* ------------------------------------------------------------------------- */

/* glibc's <linux/netlink.h> stopped shipping the NLA_* helpers. */
#ifndef NLA_ALIGN
#define NLA_ALIGNTO 4
#define NLA_ALIGN(len) (((len) + NLA_ALIGNTO - 1) & ~(NLA_ALIGNTO - 1))
#endif
#ifndef NLA_HDRLEN
#define NLA_HDRLEN ((int)NLA_ALIGN(sizeof(struct nlattr)))
#endif
#ifndef NLA_TYPE_MASK
#define NLA_TYPE_MASK ~(NLA_F_NESTED | NLA_F_NET_BYTEORDER)
#endif
#define NLA_OK_LOCAL(nla, len)\
	((len) >= (int)sizeof(struct nlattr) &&\
	 (nla)->nla_len >= sizeof(struct nlattr) &&\
	 (nla)->nla_len <= (len))
#define NLA_NEXT_LOCAL(nla, attrlen)\
	((attrlen) -= NLA_ALIGN((nla)->nla_len),\
	 (struct nlattr *)((char *)(nla) + NLA_ALIGN((nla)->nla_len)))

#define nla_for_each(h, len, a)\
	for (a = (struct nlattr *)(h); NLA_OK_LOCAL(a, len);\
	     a = NLA_NEXT_LOCAL(a, len))

static void *nla_data(const struct nlattr *a) { return (char *)a + NLA_HDRLEN; }
static int nla_len(const struct nlattr *a) { return a->nla_len - NLA_HDRLEN; }

static const struct nlattr *nla_find(const struct nlattr *head, int len, int type)
{
	const struct nlattr *a;

	nla_for_each(head, len, a) {
		if ((a->nla_type & NLA_TYPE_MASK) == type)
			return a;
	}
	return NULL;
}

static uint32_t nla_get_u32(const struct nlattr *a)
{
	uint32_t v = 0;

	memcpy(&v, nla_data(a), sizeof(v));
	return v;
}

static uint16_t nla_get_u16(const struct nlattr *a)
{
	uint16_t v = 0;

	memcpy(&v, nla_data(a), sizeof(v));
	return v;
}

static const char *nla_get_str(const struct nlattr *a)
{
	return (const char *)nla_data(a);
}

/* ------------------------------------------------------------------------- */
/* family lookup                                                             */
/* ------------------------------------------------------------------------- */

static void ctrl_cb(struct nlmsghdr *h, void *ctx)
{
	int len = h->nlmsg_len - NLMSG_LENGTH(GENL_HDRLEN);
	struct nlattr *a;
	uint16_t *out = ctx;

	nla_for_each((const char *)NLMSG_DATA(h) + GENL_HDRLEN, len, a) {
		if ((a->nla_type & NLA_TYPE_MASK) == CTRL_ATTR_FAMILY_ID)
			*out = nla_get_u16(a);
	}
}

static int nl_init(void)
{
	struct sockaddr_nl local = { .nl_family = AF_NETLINK };
	struct msg m;
	struct nlmsghdr *nlh;
	struct genlmsghdr *gh;
	int err;

	nl_fd = socket(AF_NETLINK, SOCK_RAW, NETLINK_GENERIC);
	if (nl_fd < 0)
		return -errno;
	if (bind(nl_fd, (struct sockaddr *)&local, sizeof(local)) < 0)
		return -errno;

	/*
	 * A driver op that blocks in the kernel (e.g. a scan waiting for an MCU
	 * event that never arrives) delays the netlink ACK indefinitely.  Without
	 * this timeout the caller just hangs and looks like a tool bug; with it
	 * we get -EAGAIN and can say *which* request went unanswered.
	 */
	{
		struct timeval tv = { .tv_sec = 45, .tv_usec = 0 };

		setsockopt(nl_fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
	}

	memset(&m, 0, sizeof(m));
	nlh = (struct nlmsghdr *)m.buf;
	nlh->nlmsg_len = NLMSG_LENGTH(GENL_HDRLEN);
	nlh->nlmsg_type = GENL_ID_CTRL;
	nlh->nlmsg_flags = NLM_F_REQUEST;
	nlh->nlmsg_seq = nl_seq++;
	gh = NLMSG_DATA(nlh);
	gh->cmd = CTRL_CMD_GETFAMILY;
	gh->version = 1;
	nl80211_id = 0;
	m.nlh = nlh;
	attr_put_str(&m, CTRL_ATTR_FAMILY_NAME, "nl80211");

	err = nl_send(&m);
	if (err)
		return err;

	err = nl_recv(nlh->nlmsg_seq, ctrl_cb, &nl80211_id, false);
	if (err)
		return err;

	return nl80211_id ? 0 : -ENOENT;
}

/* ------------------------------------------------------------------------- */
/* command implementations                                                   */
/* ------------------------------------------------------------------------- */

static void print_mac(const unsigned char *mac)
{
	printf("%02x:%02x:%02x:%02x:%02x:%02x", mac[0], mac[1], mac[2],
	       mac[3], mac[4], mac[5]);
}

static const char *iftype_name(uint32_t t)
{
	static char unknown[24];
	const char *names[] = {
		[NL80211_IFTYPE_ADHOC] = "IBSS",
		[NL80211_IFTYPE_STATION] = "STATION",
		[NL80211_IFTYPE_AP] = "AP",
		[NL80211_IFTYPE_AP_VLAN] = "AP_VLAN",
		[NL80211_IFTYPE_WDS] = "WDS",
		[NL80211_IFTYPE_MONITOR] = "MONITOR",
		[NL80211_IFTYPE_MESH_POINT] = "MESH",
		[NL80211_IFTYPE_P2P_CLIENT] = "P2P_CLIENT",
		[NL80211_IFTYPE_P2P_GO] = "P2P_GO",
		[NL80211_IFTYPE_P2P_DEVICE] = "P2P_DEVICE",
		[NL80211_IFTYPE_OCB] = "OCB",
		[NL80211_IFTYPE_NAN] = "NAN",
	};

	if (t < sizeof(names) / sizeof(names[0]) && names[t])
		return names[t];
	snprintf(unknown, sizeof(unknown), "TYPE(%u)", t);
	return unknown;
}

static void iface_cb(struct nlmsghdr *h, void *ctx)
{
	int len = h->nlmsg_len - NLMSG_LENGTH(GENL_HDRLEN);
	const struct nlattr *a, *ifindex, *ifname, *wiphy, *mac, *type;

	(void)ctx;
	a = (const struct nlattr *)((const char *)NLMSG_DATA(h) + GENL_HDRLEN);
	ifindex = nla_find(a, len, NL80211_ATTR_IFINDEX);
	ifname = nla_find(a, len, NL80211_ATTR_IFNAME);
	wiphy = nla_find(a, len, NL80211_ATTR_WIPHY);
	mac = nla_find(a, len, NL80211_ATTR_MAC);
	type = nla_find(a, len, NL80211_ATTR_IFTYPE);

	if (!ifname)
		return;

	printf("ifindex %-3u %-12s wiphy %-3u type %-10s mac ",
	       ifindex ? nla_get_u32(ifindex) : 0, nla_get_str(ifname),
	       wiphy ? nla_get_u32(wiphy) : 0,
	       type ? iftype_name(nla_get_u32(type)) : "?");
	if (mac && nla_len(mac) == 6)
		print_mac(nla_data(mac));
	else
		printf("-");
	printf("\n");
}

static void print_ies(const unsigned char *ies, int len)
{
	int i = 0;
	bool printed = false;

	while (i + 2 <= len) {
		int id = ies[i];
		int elen = ies[i + 1];

		if (i + 2 + elen > len)
			break;
		if (id == 0) {	/* SSID */
			if (!printed) {
				printf("\"%.*s\"", elen, (const char *)&ies[i + 2]);
				printed = true;
			}
		}
		i += 2 + elen;
	}
	if (!printed)
		printf("<hidden>");
}

static void scan_cb(struct nlmsghdr *h, void *ctx)
{
	int len = h->nlmsg_len - NLMSG_LENGTH(GENL_HDRLEN);
	const struct nlattr *a, *bss;
	int *count = ctx;
	uint32_t freq = 0;
	int32_t sig = 0;
	const unsigned char *bssid = NULL;
	const struct nlattr *ies = NULL;
	int blen;

	a = (const struct nlattr *)((const char *)NLMSG_DATA(h) + GENL_HDRLEN);
	bss = nla_find(a, len, NL80211_ATTR_BSS);
	if (!bss)
		return;

	blen = nla_len(bss);
	nla_for_each(nla_data(bss), blen, a) {
		switch (a->nla_type & NLA_TYPE_MASK) {
		case NL80211_BSS_BSSID:
			bssid = nla_data(a);
			break;
		case NL80211_BSS_FREQUENCY:
			freq = nla_get_u32(a);
			break;
		case NL80211_BSS_SIGNAL_MBM:
			memcpy(&sig, nla_data(a), sizeof(sig));
			break;
		case NL80211_BSS_INFORMATION_ELEMENTS:
			ies = a;
			break;
		default:
			break;
		}
	}

	(*count)++;
	printf("  BSS ");
	if (bssid)
		print_mac(bssid);
	else
		printf("??");
	printf("  %5u MHz  %4d dBm  ", freq, sig / 100);
	if (ies)
		print_ies(nla_data(ies), nla_len(ies));
	else
		printf("<no IE>");
	printf("\n");
}

static int cmd_list(void)
{
	struct msg m;
	int err;

	msg_init(&m, NL80211_CMD_GET_INTERFACE, NLM_F_DUMP);
	err = nl_send(&m);
	if (err)
		return err;
	return nl_recv(m.nlh->nlmsg_seq, iface_cb, NULL, true);
}

static void wiphy_cb(struct nlmsghdr *h, void *ctx)
{
	int len = h->nlmsg_len - NLMSG_LENGTH(GENL_HDRLEN);
	const struct nlattr *a, *idx, *name;
	int *n = ctx;

	a = (const struct nlattr *)((const char *)NLMSG_DATA(h) + GENL_HDRLEN);
	idx = nla_find(a, len, NL80211_ATTR_WIPHY);
	name = nla_find(a, len, NL80211_ATTR_WIPHY_NAME);

	(*n)++;
	printf("wiphy %-3u %s\n", idx ? nla_get_u32(idx) : 0,
	       name ? nla_get_str(name) : "?");
}

static int cmd_info(void)
{
	struct msg m;
	int err, n = 0;

	msg_init(&m, NL80211_CMD_GET_WIPHY, NLM_F_DUMP);
	err = nl_send(&m);
	if (err)
		return err;
	return nl_recv(m.nlh->nlmsg_seq, wiphy_cb, &n, true);
}

static int cmd_scan(const char *ifname)
{
	struct msg m;
	unsigned int ifindex = if_nametoindex(ifname);
	int err, count = 0, tries;

	if (!ifindex) {
		fprintf(stderr, "%s: %s\n", ifname, strerror(errno));
		return 1;
	}

	/*
	 * NLM_F_ACK matters: nl80211/ genetlink only answers a plain command
	 * when an ACK was asked for (errors are reported either way).  Without
	 * it TRIGGER_SCAN looks like a driver that never returns, which cost a
	 * lot of time chasing a phantom "blocked scan op".
	 */
	msg_init(&m, NL80211_CMD_TRIGGER_SCAN, NLM_F_ACK);
	attr_put_u32(&m, NL80211_ATTR_IFINDEX, ifindex);
	err = nl_send(&m);
	if (err) {
		fprintf(stderr, "TRIGGER_SCAN: %s\n", strerror(-err));
		return 1;
	}
	err = nl_recv(m.nlh->nlmsg_seq, NULL, NULL, false);
	if (err) {
		if (err == -EAGAIN) {
			/* No ACK: keep going and collect whatever the driver
			 * reports -- the scan may well have run.
			 */
			fprintf(stderr,
				"TRIGGER_SCAN: no ack, polling for results anyway\n");
		} else {
			fprintf(stderr, "TRIGGER_SCAN: %s\n", strerror(-err));
			return 1;
		}
	} else {
		printf("scan started on %s (ifindex %u)\n", ifname, ifindex);
		fflush(stdout);
	}

	/* Poll GET_SCAN until cfg80211 has results, like 'iw' does. */
	for (tries = 0; tries < 60; tries++) {
		struct timespec ts = { .tv_sec = 0, .tv_nsec = 500000000 };

		nanosleep(&ts, NULL);
		msg_init(&m, NL80211_CMD_GET_SCAN, NLM_F_DUMP);
		attr_put_u32(&m, NL80211_ATTR_IFINDEX, ifindex);
		err = nl_send(&m);
		if (err) {
			fprintf(stderr, "GET_SCAN: %s\n", strerror(-err));
			return 1;
		}
		count = 0;
		err = nl_recv(m.nlh->nlmsg_seq, scan_cb, &count, true);
		if (!err && count)
			break;
		if (err && err != -ENOENT && err != -EBUSY) {
			fprintf(stderr, "GET_SCAN: %s\n", strerror(-err));
			return 1;
		}
	}

	printf("%d BSS after %d poll rounds\n", count, tries);
	fflush(stdout);
	return count ? 0 : 1;
}

static void station_cb(struct nlmsghdr *h, void *ctx)
{
	int len = h->nlmsg_len - NLMSG_LENGTH(GENL_HDRLEN);
	const struct nlattr *a, *mac;
	int *n = ctx;

	a = (const struct nlattr *)((const char *)NLMSG_DATA(h) + GENL_HDRLEN);
	mac = nla_find(a, len, NL80211_ATTR_MAC);
	if (!mac || nla_len(mac) != 6)
		return;

	(*n)++;
	printf("station ");
	print_mac(nla_data(mac));
	printf("\n");
}

static int cmd_link(const char *ifname)
{
	struct msg m;
	unsigned int ifindex = if_nametoindex(ifname);
	int err;

	if (!ifindex) {
		fprintf(stderr, "%s: %s\n", ifname, strerror(errno));
		return 1;
	}

	/* GET_STATION without a MAC dumps every station of the BSS. */
	int n = 0;

	msg_init(&m, NL80211_CMD_GET_STATION, NLM_F_DUMP);
	attr_put_u32(&m, NL80211_ATTR_IFINDEX, ifindex);
	err = nl_send(&m);
	if (err)
		return err;

	err = nl_recv(m.nlh->nlmsg_seq, station_cb, &n, true);
	if (err)
		return err;
	if (!n)
		printf("%s: not associated\n", ifname);
	return 0;
}

static int cmd_up(const char *ifname)
{
	struct ifreq ifr;
	int fd, err;
	unsigned int ifindex = if_nametoindex(ifname);

	if (!ifindex) {
		fprintf(stderr, "%s: %s\n", ifname, strerror(errno));
		return 1;
	}

	fd = socket(AF_INET, SOCK_DGRAM, 0);
	if (fd < 0)
		return 1;

	memset(&ifr, 0, sizeof(ifr));
	strncpy(ifr.ifr_name, ifname, IFNAMSIZ - 1);
	if (ioctl(fd, SIOCGIFFLAGS, &ifr) < 0) {
		err = errno;
		close(fd);
		fprintf(stderr, "%s: %s\n", ifname, strerror(err));
		return 1;
	}
	ifr.ifr_flags |= IFF_UP;
	if (ioctl(fd, SIOCSIFFLAGS, &ifr) < 0) {
		err = errno;
		close(fd);
		fprintf(stderr, "%s: %s\n", ifname, strerror(err));
		return 1;
	}
	close(fd);
	printf("%s is up\n", ifname);
	return 0;
}

static void usage(void)
{
	fprintf(stderr,
		"usage: pecm30-wlan <list|info|scan [ifname]|up [ifname]|link [ifname]>\n");
}

int main(int argc, char **argv)
{
	const char *cmd = argc > 1 ? argv[1] : "";
	const char *ifname = argc > 2 ? argv[2] : "wlan0";
	int err, ret;

	if (!strcmp(cmd, "-h") || !strcmp(cmd, "--help") || !*cmd) {
		usage();
		return 2;
	}

	err = nl_init();
	if (err) {
		fprintf(stderr, "nl80211 unavailable: %s\n", strerror(-err));
		return 2;
	}

	if (!strcmp(cmd, "list"))
		ret = cmd_list();
	else if (!strcmp(cmd, "info"))
		ret = cmd_info();
	else if (!strcmp(cmd, "scan"))
		ret = cmd_scan(ifname);
	else if (!strcmp(cmd, "up"))
		ret = cmd_up(ifname);
	else if (!strcmp(cmd, "link"))
		ret = cmd_link(ifname);
	else {
		usage();
		ret = 2;
	}

	if (ret < 0)
		fprintf(stderr, "error: %s\n", strerror(-ret));
	return ret ? 1 : 0;
}
