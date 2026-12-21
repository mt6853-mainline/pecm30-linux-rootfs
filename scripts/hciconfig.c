#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/socket.h>
#include <sys/ioctl.h>

#ifndef AF_BLUETOOTH
#define AF_BLUETOOTH 31
#endif
#define BTPROTO_HCI 1
#define HCIDEVUP _IOW('H', 201, int)
#define HCIDEVDOWN _IOW('H', 202, int)
#define HCIDEVRESET _IOW('H', 203, int)
#define HCIGETDEVINFO _IOR('H', 211, struct hci_dev_info)

struct hci_dev_stats {
	unsigned int err_rx;
	unsigned int err_tx;
	unsigned int cmd_tx;
	unsigned int evt_rx;
	unsigned int acl_tx;
	unsigned int acl_rx;
	unsigned int sco_tx;
	unsigned int sco_rx;
	unsigned int byte_rx;
	unsigned int byte_tx;
};

struct hci_dev_info {
	unsigned short dev_id;
	char name[8];
	unsigned char bdaddr[6];
	unsigned int flags;
	unsigned char type;
	unsigned char features[8];
	unsigned int pkt_type;
	unsigned int link_policy;
	unsigned int link_mode;
	unsigned short acl_mtu;
	unsigned short acl_pkts;
	unsigned short sco_mtu;
	unsigned short sco_pkts;
	struct hci_dev_stats stat;
};

int main(int argc, char **argv) {
	int s = socket(AF_BLUETOOTH, SOCK_RAW, BTPROTO_HCI);
	if (s < 0) {
		perror("socket(AF_BLUETOOTH)");
		return 1;
	}
	int dev_id = 0;
	if (argc >= 2 && strcmp(argv[1], "hci0") == 0 && argc >= 3 && strcmp(argv[2], "up") == 0) {
		printf("Bringing hci0 up...\n");
		if (ioctl(s, HCIDEVUP, dev_id) < 0) {
			perror("ioctl(HCIDEVUP)");
		} else {
			printf("hci0: UP SUCCESS!\n");
		}
	} else if (argc >= 2 && strcmp(argv[1], "hci0") == 0 && argc >= 3 && strcmp(argv[2], "down") == 0) {
		printf("Bringing hci0 down...\n");
		if (ioctl(s, HCIDEVDOWN, dev_id) < 0) {
			perror("ioctl(HCIDEVDOWN)");
		} else {
			printf("hci0: DOWN SUCCESS!\n");
		}
	}
	struct hci_dev_info di;
	memset(&di, 0, sizeof(di));
	di.dev_id = dev_id;
	if (ioctl(s, HCIGETDEVINFO, (void *)&di) >= 0) {
		printf("%s: Type: %d Flags: 0x%08x\n", di.name, di.type, di.flags);
		printf("      BD Address: %02X:%02X:%02X:%02X:%02X:%02X\n",
			di.bdaddr[5], di.bdaddr[4], di.bdaddr[3],
			di.bdaddr[2], di.bdaddr[1], di.bdaddr[0]);
		printf("      ACL MTU:%d:%d SCO MTU:%d:%d\n",
			di.acl_mtu, di.acl_pkts, di.sco_mtu, di.sco_pkts);
		printf("      RX bytes:%u TX bytes:%u\n", di.stat.byte_rx, di.stat.byte_tx);
	} else {
		perror("ioctl(HCIGETDEVINFO)");
	}
	close(s);
	return 0;
}
