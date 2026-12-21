// SPDX-License-Identifier: GPL-2.0-only
// Copyright (c) 2026 Osilvfe <osilvfe@gmail.com>
/*
 * pecm30-i2c-scan - enumerate and poke I2C buses from the bring-up initramfs.
 *
 * The handset has no shell besides the USB console, so board inventory has to
 * work over that single link. Two modes:
 *
 *   pecm30-i2c-scan [bus ...]              probe 0x03..0x77 on each bus
 *   pecm30-i2c-scan reg BUS ADDR REG [N]   dump N bytes starting at REG
 *
 * Everything goes through I2C_RDWR, which every adapter implements; the SMBus
 * ioctl path needs SMBus emulation that the MediaTek controller does not
 * advertise, and then every probe fails without touching the bus.
 *
 * Probes only ever read (1-byte read at register 0, falling back to a plain
 * 1-byte read), so they cannot reprogram a PMIC or a sensor.
 */
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

#include <linux/i2c-dev.h>
#include <linux/i2c.h>

static int open_bus(int bus)
{
	char path[32];
	int fd;

	snprintf(path, sizeof(path), "/dev/i2c-%d", bus);
	fd = open(path, O_RDWR);
	if (fd < 0)
		return -1;
	return fd;
}

static unsigned long bus_funcs(int fd)
{
	unsigned long funcs = 0;

	if (ioctl(fd, I2C_FUNCS, &funcs) < 0)
		return 0;
	return funcs;
}

/* Returns the byte read, or -1 when nothing answers. */
static int probe(int fd, uint8_t addr, int *last_err)
{
	uint8_t reg = 0x00;
	uint8_t value = 0;
	struct i2c_msg msgs[2];
	struct i2c_rdwr_ioctl_data xfer;

	msgs[0].addr = addr;
	msgs[0].flags = 0;
	msgs[0].len = 1;
	msgs[0].buf = &reg;
	msgs[1].addr = addr;
	msgs[1].flags = I2C_M_RD;
	msgs[1].len = 1;
	msgs[1].buf = &value;

	xfer.msgs = msgs;
	xfer.nmsgs = 2;
	if (ioctl(fd, I2C_RDWR, &xfer) == 2)
		return value;
	if (last_err)
		*last_err = errno;

	/* Some devices dislike the register write; a bare read still answers. */
	xfer.msgs = &msgs[1];
	xfer.nmsgs = 1;
	if (ioctl(fd, I2C_RDWR, &xfer) == 1)
		return value;
	if (last_err)
		*last_err = errno;

	return -1;
}

static int scan_bus(int bus)
{
	int fd, addr, found = 0, last_err = 0;

	fd = open_bus(bus);
	if (fd < 0) {
		printf("i2c%d: not available (%s)\n", bus, strerror(errno));
		return 0;
	}

	printf("i2c%d (funcs=0x%08lx):", bus, bus_funcs(fd));
	for (addr = 0x03; addr < 0x78; addr++) {
		if (probe(fd, addr, &last_err) < 0)
			continue;
		printf(" 0x%02x", addr);
		found++;
	}
	if (!found)
		printf(" nothing (last errno %d)", last_err);
	printf("\n");
	close(fd);
	return found;
}

static int dump_regs(int bus, uint8_t addr, uint8_t reg, int count, int split)
{
	int fd, i;
	uint8_t buf[256];

	if (count > (int)sizeof(buf))
		count = sizeof(buf);

	fd = open_bus(bus);
	if (fd < 0) {
		fprintf(stderr, "i2c%d: %s\n", bus, strerror(errno));
		return 2;
	}

	/*
	 * Do not use I2C_SLAVE here: it refuses addresses that have a DT child
	 * node (returns EBUSY even when no driver is bound, and ENXIO for some
	 * paths). Every message below carries its own address, which is enough
	 * for I2C_RDWR and lets us poke any chip that is not driver-owned.
	 */
	{
		struct i2c_msg msgs[2];
		struct i2c_rdwr_ioctl_data xfer;

		msgs[0].addr = addr;
		msgs[0].flags = 0;
		msgs[0].len = 1;
		msgs[0].buf = &reg;
		msgs[1].addr = addr;
		msgs[1].flags = I2C_M_RD;
		msgs[1].len = count;
		msgs[1].buf = buf;
		xfer.msgs = msgs;
		xfer.nmsgs = split ? 1 : 2;
		if (ioctl(fd, I2C_RDWR, &xfer) != (int)xfer.nmsgs) {
			fprintf(stderr, "i2c%d 0x%02x: reg write failed: %s\n", bus,
				addr, strerror(errno));
			close(fd);
			return 1;
		}
		if (split) {
			/* Some parts need a STOP between the reg write and the read. */
			xfer.msgs = &msgs[1];
			xfer.nmsgs = 1;
			if (ioctl(fd, I2C_RDWR, &xfer) != 1) {
				fprintf(stderr, "i2c%d 0x%02x: read failed: %s\n",
					bus, addr, strerror(errno));
				close(fd);
				return 1;
			}
		}
	}

	printf("i2c%d 0x%02x reg 0x%02x:", bus, addr, reg);
	for (i = 0; i < count; i++)
		printf(" %02x", buf[i]);
	printf("\n");
	close(fd);
	return 0;
}

static int bare_read(int bus, uint8_t addr, int count)
{
	int fd, i;
	uint8_t buf[256];
	struct i2c_msg msg = { .addr = addr, .flags = I2C_M_RD, .len = count,
			       .buf = buf };
	struct i2c_rdwr_ioctl_data xfer = { .msgs = &msg, .nmsgs = 1 };

	if (count > (int)sizeof(buf))
		count = sizeof(buf);
	fd = open_bus(bus);
	if (fd < 0) {
		fprintf(stderr, "i2c%d: %s\n", bus, strerror(errno));
		return 2;
	}
	if (ioctl(fd, I2C_RDWR, &xfer) != 1) {
		fprintf(stderr, "i2c%d 0x%02x: bare read failed: %s\n", bus, addr,
			strerror(errno));
		close(fd);
		return 1;
	}
	printf("i2c%d 0x%02x raw:", bus, addr);
	for (i = 0; i < count; i++)
		printf(" %02x", buf[i]);
	printf("\n");
	close(fd);
	return 0;
}

static int write_bytes(int bus, uint8_t addr, int argc, char **argv)
{
	uint8_t buf[32];
	int fd, i, len = argc;
	struct i2c_msg msg;
	struct i2c_rdwr_ioctl_data xfer;

	if (len > (int)sizeof(buf))
		len = sizeof(buf);
	for (i = 0; i < len; i++)
		buf[i] = strtoul(argv[i], NULL, 0);

	fd = open_bus(bus);
	if (fd < 0) {
		fprintf(stderr, "i2c%d: %s\n", bus, strerror(errno));
		return 2;
	}
	msg.addr = addr;
	msg.flags = 0;
	msg.len = len;
	msg.buf = buf;
	xfer.msgs = &msg;
	xfer.nmsgs = 1;
	if (ioctl(fd, I2C_RDWR, &xfer) != 1) {
		fprintf(stderr, "i2c%d 0x%02x: write failed: %s\n", bus, addr,
			strerror(errno));
		close(fd);
		return 1;
	}
	printf("i2c%d 0x%02x wrote %d byte(s)\n", bus, addr, len);
	close(fd);
	return 0;
}

int main(int argc, char **argv)
{
	int i, total = 0;

	if (argc >= 5 && (!strcmp(argv[1], "reg") || !strcmp(argv[1], "reg2"))) {
		int count = (argc >= 6) ? atoi(argv[5]) : 1;

		return dump_regs(atoi(argv[2]), strtoul(argv[3], NULL, 0),
				 strtoul(argv[4], NULL, 0), count ? count : 1,
				 !strcmp(argv[1], "reg2"));
	}

	if (argc >= 5 && !strcmp(argv[1], "rd"))
		return bare_read(atoi(argv[2]), strtoul(argv[3], NULL, 0),
				 atoi(argv[4]));

	if (argc >= 5 && !strcmp(argv[1], "wr"))
		return write_bytes(atoi(argv[2]), strtoul(argv[3], NULL, 0),
				   argc - 4, argv + 4);

	if (argc > 1) {
		for (i = 1; i < argc; i++)
			total += scan_bus(atoi(argv[i]));
		return total ? 0 : 1;
	}

	for (i = 0; i < 10; i++)
		total += scan_bus(i);
	return total ? 0 : 1;
}
