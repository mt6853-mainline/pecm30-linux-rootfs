// SPDX-License-Identifier: GPL-2.0-only
/*
 * pecm30-spi-read - read registers from an SPI device via spidev.
 *
 *   pecm30-spi-read /dev/spidev0.0 REG [COUNT] [MODE] [SPEED_HZ]
 *
 * Uses the standard "bit 7 set = read" convention of ST parts and prints one
 * hex byte per register, mirroring pecm30-i2c-scan's output style.  MODE and
 * SPEED_HZ let the same binary retry a device with SPI mode 3 or a slower
 * clock without rebuilding the initramfs.
 */
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

#include <linux/spi/spidev.h>

int main(int argc, char **argv)
{
	uint8_t tx[32] = { 0 }, rx[32] = { 0 };
	struct spi_ioc_transfer xfer = { 0 };
	uint32_t mode = 0, speed = 1000000;
	uint8_t bits = 8;
	int fd, i, count, ret;
	long reg;

	if (argc < 3) {
		fprintf(stderr, "usage: %s DEV REG [COUNT] [MODE] [SPEED_HZ]\n",
			argv[0]);
		return 1;
	}
	reg = strtol(argv[2], NULL, 0);
	count = (argc > 3) ? atoi(argv[3]) : 1;
	mode = (argc > 4) ? strtoul(argv[4], NULL, 0) : 0;
	speed = (argc > 5) ? strtoul(argv[5], NULL, 0) : 1000000;
	if (count < 1 || count > (int)sizeof(tx) - 1)
		count = 1;
	if (!speed)
		speed = 1000000;

	fd = open(argv[1], O_RDWR);
	if (fd < 0) {
		perror(argv[1]);
		return 1;
	}

	if (ioctl(fd, SPI_IOC_WR_MODE32, &mode) < 0 ||
	    ioctl(fd, SPI_IOC_WR_BITS_PER_WORD, &bits) < 0 ||
	    ioctl(fd, SPI_IOC_WR_MAX_SPEED_HZ, &speed) < 0) {
		perror("ioctl setup");
		return 1;
	}

	tx[0] = (uint8_t)(reg | 0x80);
	xfer.tx_buf = (unsigned long)tx;
	xfer.rx_buf = (unsigned long)rx;
	xfer.len = count + 1;
	xfer.speed_hz = speed;
	xfer.bits_per_word = 8;
	xfer.cs_change = 0;

	ret = ioctl(fd, SPI_IOC_MESSAGE(1), &xfer);
	if (ret < 0) {
		perror("spi transfer");
		return 1;
	}

	printf("%s reg 0x%02lx mode %u speed %u:", argv[1], reg & 0xff,
	       mode, speed);
	for (i = 1; i <= count; i++)
		printf(" %02x", rx[i]);
	printf("\n");
	return 0;
}
