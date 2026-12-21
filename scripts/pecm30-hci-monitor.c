#include <errno.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#include "lib/bluetooth.h"
#include "lib/hci.h"

int main(int argc, char **argv)
{
	struct sockaddr_hci address = {
		.hci_family = AF_BLUETOOTH,
		.hci_dev = HCI_DEV_NONE,
		.hci_channel = HCI_CHANNEL_MONITOR,
	};
	unsigned char buffer[65542];
	long duration = argc > 1 ? strtol(argv[1], NULL, 10) : 10;
	struct timespec start, now;
	int descriptor;

	if (duration < 1 || duration > 300)
		return 2;
	descriptor = socket(AF_BLUETOOTH, SOCK_RAW | SOCK_CLOEXEC, BTPROTO_HCI);
	if (descriptor < 0) {
		perror("socket");
		return 1;
	}
	if (bind(descriptor, (struct sockaddr *)&address, sizeof(address))) {
		perror("bind");
		close(descriptor);
		return 1;
	}
	setvbuf(stdout, NULL, _IOLBF, 0);
	clock_gettime(CLOCK_MONOTONIC, &start);
	for (;;) {
		struct pollfd event = {.fd = descriptor, .events = POLLIN};
		ssize_t count;
		int ready;

		clock_gettime(CLOCK_MONOTONIC, &now);
		if (now.tv_sec - start.tv_sec >= duration)
			break;
		ready = poll(&event, 1, 100);
		if (ready < 0 && errno == EINTR)
			continue;
		if (ready < 0 || (event.revents & (POLLERR | POLLHUP | POLLNVAL))) {
			fprintf(stderr, "monitor poll failed\n");
			close(descriptor);
			return 1;
		}
		if (!ready)
			continue;
		count = recv(descriptor, buffer, sizeof(buffer), 0);
		if (count < 0) {
			perror("recv");
			close(descriptor);
			return 1;
		}
		for (ssize_t index = 0; index < count; index++)
			printf("%02x%s", buffer[index], index + 1 == count ? "\n" : " ");
	}
	close(descriptor);
	return 0;
}
