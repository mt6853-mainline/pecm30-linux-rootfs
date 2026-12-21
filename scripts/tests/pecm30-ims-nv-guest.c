#include <errno.h>
#include <fcntl.h>
#include <linux/fs.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <unistd.h>

static void check(bool result, int line)
{
	if (!result) {
		printf("NV-GUEST failed at %d errno=%d\n", line, errno);
		reboot(RB_POWER_OFF);
		_exit(1);
	}
}

#define CHECK(expr) check((expr), __LINE__)

static void read_text(const char *path, char *buffer, size_t capacity)
{
	int descriptor = open(path, O_RDONLY | O_CLOEXEC);
	ssize_t count;

	CHECK(descriptor >= 0);
	count = read(descriptor, buffer, capacity - 1);
	CHECK(count > 0 && (size_t)count < capacity - 1);
	buffer[count] = 0;
	CHECK(!close(descriptor));
}

static void verify(bool floor)
{
	static const char *const labels[] = { "nvram", "nvdata", "nvcfg", "protect1", "protect2", "linux", "nvram2", "NVRAM" };
	char path[100], text[1024], token[64];
	unsigned int count;

	for (count = 0; count < sizeof(labels) / sizeof(labels[0]); count++) {
		int expected = floor && count < 5;
		int descriptor, result, value = -1, clear = 0;

		snprintf(path, sizeof(path), "/sys/class/block/vda%u/uevent", count + 1);
		read_text(path, text, sizeof(text));
		snprintf(token, sizeof(token), "\nPARTNAME=%s\n", labels[count]);
		CHECK(strstr(text, token) != NULL);
		snprintf(path, sizeof(path), "/dev/vda%u", count + 1);
		descriptor = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
		CHECK(descriptor >= 0);
		CHECK(!ioctl(descriptor, BLKROGET, &value) && value == expected);
		result = ioctl(descriptor, BLKROSET, &clear);
		CHECK(expected ? (result == -1 && errno == EROFS) : result == 0);
		CHECK(!ioctl(descriptor, BLKROGET, &value) && value == expected);
		CHECK(!close(descriptor));
		snprintf(path, sizeof(path), "/sys/class/block/vda%u/ro", count + 1);
		read_text(path, text, sizeof(text));
		CHECK(!strcmp(text, expected ? "1\n" : "0\n"));
	}
	printf("NV-GUEST floor=%d labels=%u\n", floor, count);
}

int main(void)
{
	char text[1024];
	int disk;
	bool floor;

	if (getpid() != 1 || geteuid())
		return 2;
	setbuf(stdout, NULL);
	CHECK(!mount("devtmpfs", "/dev", "devtmpfs", 0, NULL));
	CHECK(!mount("sysfs", "/sys", "sysfs", 0, NULL));
	CHECK(!mount("proc", "/proc", "proc", 0, NULL));
	read_text("/sys/firmware/devicetree/base/model", text, sizeof(text));
	CHECK(!strcmp(text, "linux,dummy-virt"));
	read_text("/proc/cmdline", text, sizeof(text));
	CHECK(strstr(text, "nv_guest=1") || strstr(text, "nv_guest=0"));
	floor = strstr(text, "nv_guest=1") != NULL;
	for (int wait = 0; wait < 200 && access("/dev/vda8", F_OK); wait++)
		usleep(25000);
	read_text("/sys/block/vda/serial", text, sizeof(text));
	CHECK(!strcmp(text, "ims-nv-mock"));
	verify(floor);
	disk = open("/dev/vda", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
	CHECK(disk >= 0 && !ioctl(disk, BLKRRPART));
	CHECK(!close(disk));
	verify(floor);
	puts("NV-GUEST pass");
	reboot(RB_POWER_OFF);
	return 1;
}
