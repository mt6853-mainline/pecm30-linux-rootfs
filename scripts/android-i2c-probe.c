#include <errno.h>
#include <fcntl.h>
#include <linux/i2c-dev.h>
#include <linux/i2c.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

static int bus_fd(int bus)
{
	char path[32];
	int fd;

	snprintf(path, sizeof(path), "/dev/i2c-%d", bus);
	fd = open(path, O_RDWR);
	if (fd < 0) {
		fprintf(stderr, "open %s: %s\n", path, strerror(errno));
		return -1;
	}
	return fd;
}

static int read_reg(int fd, int addr, int reg, unsigned char *val)
{
	unsigned char w = reg, r = 0;
	struct i2c_msg msgs[2] = {
		{ .addr = addr, .flags = 0, .len = 1, .buf = &w },
		{ .addr = addr, .flags = I2C_M_RD, .len = 1, .buf = &r },
	};
	struct i2c_rdwr_ioctl_data xfer = { .msgs = msgs, .nmsgs = 2 };

	if (ioctl(fd, I2C_RDWR, &xfer) < 0)
		return -errno;
	*val = r;
	return 0;
}

int main(int argc, char **argv)
{
	int bus, addr, reg = 0x0f, fd, i, ret;
	unsigned char v;

	if (argc < 3) {
		fprintf(stderr, "usage: %s <bus> <addr|scan> [reg]\n", argv[0]);
		return 1;
	}
	bus = strtol(argv[1], NULL, 0);
	fd = bus_fd(bus);
	if (fd < 0)
		return 1;

	if (!strcmp(argv[2], "scan")) {
		printf("scanning i2c-%d\n", bus);
		for (i = 0x08; i < 0x78; i++) {
			ret = read_reg(fd, i, reg, &v);
			if (ret == 0)
				printf("  0x%02x: reg[0x%02x]=0x%02x\n", i, reg, v);
		}
	} else {
		addr = strtol(argv[2], NULL, 0);
		if (argc > 3)
			reg = strtol(argv[3], NULL, 0);
		ret = read_reg(fd, addr, reg, &v);
		if (ret < 0) {
			printf("i2c-%d 0x%02x reg 0x%02x: %s\n", bus, addr, reg, strerror(-ret));
			return 2;
		}
		printf("i2c-%d 0x%02x reg 0x%02x = 0x%02x\n", bus, addr, reg, v);
	}
	close(fd);
	return 0;
}
