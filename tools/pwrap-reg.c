// SPDX-License-Identifier: GPL-2.0-only
/*
 * Minimal MTK PMIC wrapper register access tool.
 *
 * Reads and writes 16-bit PMIC registers through the pwrap WACS2
 * interface. This is useful on bring-up images where the PMIC regmap is
 * not exposed through debugfs.
 */

#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#define PWRAP_BASE_DEFAULT 0x10026000UL
#define PWRAP_WACS2_CMD 0x0c80
#define PWRAP_SWINF_2_WDATA_31_0 0x0c84
#define PWRAP_SWINF_2_RDATA_31_0 0x0c94
#define PWRAP_WACS2_VLDCLR 0x0ca4
#define PWRAP_WACS2_RDATA 0x0ca8

static volatile uint32_t *pwrap;

static uint32_t rd(uint32_t off)
{
	return pwrap[off / 4];
}

static void wr(uint32_t off, uint32_t val)
{
	pwrap[off / 4] = val;
}

static int fsm_idle(void)
{
	return ((rd(PWRAP_WACS2_RDATA) >> 1) & 7) == 0;
}

static int fsm_vldclr(void)
{
	return ((rd(PWRAP_WACS2_RDATA) >> 1) & 7) == 6;
}

static int poll_idle(void)
{
	for (int i = 0; i < 10000; i++) {
		if (fsm_idle())
			return 0;
		usleep(10);
	}
	return -ETIMEDOUT;
}

static int read16(uint32_t adr, uint16_t *val)
{
	int ret = poll_idle();
	if (ret)
		return ret;

	wr(PWRAP_WACS2_CMD, adr & 0xffff);
	for (int i = 0; i < 10000; i++) {
		if (fsm_vldclr()) {
			*val = rd(PWRAP_SWINF_2_RDATA_31_0) & 0xffff;
			wr(PWRAP_WACS2_VLDCLR, 1);
			return 0;
		}
		usleep(10);
	}
	return -ETIMEDOUT;
}

static int write16(uint32_t adr, uint16_t val)
{
	int ret = poll_idle();
	if (ret)
		return ret;

	wr(PWRAP_SWINF_2_WDATA_31_0, val);
	wr(PWRAP_WACS2_CMD, (1U << 29) | (adr & 0xffff));
	return 0;
}

static uint32_t parse_u32(const char *s)
{
	char *end;
	unsigned long v = strtoul(s, &end, 0);
	if (*end) {
		fprintf(stderr, "invalid number: %s\n", s);
		exit(2);
	}
	return (uint32_t)v;
}

int main(int argc, char **argv)
{
	uint32_t base = PWRAP_BASE_DEFAULT;
	uint32_t adr;
	uint16_t val;
	int fd;
	void *map;

	if (argc < 3) {
		fprintf(stderr, "usage: %s r|w <reg> [value] [base]\n", argv[0]);
		return 2;
	}

	adr = parse_u32(argv[2]);
	if (argc > 4)
		base = parse_u32(argv[4]);

	fd = open("/dev/mem", O_RDWR | O_SYNC);
	if (fd < 0) {
		perror("open /dev/mem");
		return 1;
	}

	map = mmap(NULL, 0x1000, PROT_READ | PROT_WRITE, MAP_SHARED, fd, base);
	if (map == MAP_FAILED) {
		perror("mmap");
		close(fd);
		return 1;
	}
	pwrap = map;

	if (!strcmp(argv[1], "r")) {
		if (read16(adr, &val)) {
			fprintf(stderr, "read timed out\n");
			return 1;
		}
		printf("0x%04x = 0x%04x\n", adr, val);
	} else if (!strcmp(argv[1], "w")) {
		if (argc < 4) {
			fprintf(stderr, "write needs a value\n");
			return 2;
		}
		val = parse_u32(argv[3]) & 0xffff;
		if (write16(adr, val)) {
			fprintf(stderr, "write timed out\n");
			return 1;
		}
		printf("0x%04x <- 0x%04x\n", adr, val);
	} else {
		fprintf(stderr, "unknown command: %s\n", argv[1]);
		return 2;
	}

	munmap(map, 0x1000);
	close(fd);
	return 0;
}
