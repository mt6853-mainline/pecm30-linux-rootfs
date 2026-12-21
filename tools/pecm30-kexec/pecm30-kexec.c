/*
 * pecm30-kexec - kexec_file_load front end for the MT6853 mainline bring-up.
 *
 * Reaching the bootloader means physically power-cycling the handset into
 * fastboot, and on this port a plain reboot() wedges the SoC instead of
 * resetting it, so nothing that lives in an earlier boot image can be
 * replaced without human help.  kexec sidesteps both problems: it copies the
 * freshly built Image and initramfs into RAM and soft-restarts into them,
 * which is pure CPU code and never asks PSCI for a reset.
 *
 * Usage:
 *   pecm30-kexec <kernel-image> <initramfs.cpio.gz> <cmdline>   # load + jump
 *   pecm30-kexec -n <kernel-image> <initramfs.cpio.gz> <cmdline>
 *   pecm30-kexec --exec                                        # jump only
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <linux/reboot.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/syscall.h>

#ifndef __NR_kexec_file_load
#define __NR_kexec_file_load 294
#endif

#define ARM64_IMAGE_MAGIC_OFFSET 56
#define ARM64_IMAGE_MAGIC "ARM\x64"

static void die(const char *what)
{
	fprintf(stderr, "pecm30-kexec: %s: %s\n", what, strerror(errno));
	exit(1);
}

static int load_file(const char *path)
{
	int fd = open(path, O_RDONLY);

	if (fd < 0)
		die(path);
	return fd;
}

static void assume_kernel(int fd, const char *path)
{
	unsigned char header[64];
	uint64_t text_offset, image_size, flags;

	if (pread(fd, header, sizeof(header), 0) != (ssize_t)sizeof(header))
		die("short read on kernel image");

	if (memcmp(header + ARM64_IMAGE_MAGIC_OFFSET, ARM64_IMAGE_MAGIC, 4)) {
		fprintf(stderr,
			"pecm30-kexec: %s is not an uncompressed arm64 Image\n",
			path);
		exit(1);
	}

	memcpy(&text_offset, header + 8, 8);
	memcpy(&image_size, header + 16, 8);
	memcpy(&flags, header + 24, 8);

	if (!image_size) {
		fprintf(stderr, "pecm30-kexec: %s has a zero image_size\n", path);
		exit(1);
	}

	printf("kernel  : %s (text_offset=0x%llx image_size=0x%llx flags=0x%llx)\n",
	       path, (unsigned long long)text_offset,
	       (unsigned long long)image_size, (unsigned long long)flags);
}

static void execute(int argc, char **argv)
{
	(void)argc;
	(void)argv;

	printf("pecm30-kexec: sync + kexec reboot\n");
	fflush(stdout);
	sync();
	fflush(stdout);

	/* glibc's reboot() wrapper is not consistent about the kexec command,
	 * so go straight to the syscall.  It either soft-restarts into the new
	 * kernel or returns -1; there is no "returned successfully" case. */
	if (syscall(SYS_reboot, LINUX_REBOOT_MAGIC1, LINUX_REBOOT_MAGIC2,
		    LINUX_REBOOT_CMD_KEXEC, NULL))
		die("kexec reboot");
	fprintf(stderr, "pecm30-kexec: reboot returned unexpectedly\n");
	exit(1);
}

int main(int argc, char **argv)
{
	const char *kernel = NULL, *initrd = NULL, *cmdline = NULL;
	int execute_only = 0, no_exec = 0, i;
	int kfd, ifd = -1;
	long ret;

	for (i = 1; i < argc; i++) {
		if (!strcmp(argv[i], "--exec")) {
			execute_only = 1;
		} else if (!strcmp(argv[i], "-n") || !strcmp(argv[i], "--no-exec")) {
			no_exec = 1;
		} else if (!strcmp(argv[i], "-h") || !strcmp(argv[i], "--help")) {
			printf("usage: %s [-n] <kernel> <initramfs> <cmdline>\n"
			       "       %s --exec\n", argv[0], argv[0]);
			return 0;
		} else if (!kernel) {
			kernel = argv[i];
		} else if (!initrd) {
			initrd = argv[i];
		} else if (!cmdline) {
			cmdline = argv[i];
		} else {
			fprintf(stderr, "pecm30-kexec: too many arguments\n");
			return 1;
		}
	}

	if (execute_only) {
		execute(argc, argv);
		return 1;
	}

	if (!kernel || !initrd || !cmdline) {
		fprintf(stderr, "usage: %s [-n] <kernel> <initramfs> <cmdline>\n",
			argv[0]);
		return 1;
	}

	kfd = load_file(kernel);
	ifd = load_file(initrd);
	assume_kernel(kfd, kernel);
	printf("initrd  : %s (%ld bytes)\n", initrd, (long)lseek(ifd, 0, SEEK_END));
	printf("cmdline : %s\n", cmdline);
	fflush(stdout);

	ret = syscall(__NR_kexec_file_load, kfd, ifd, strlen(cmdline) + 1,
		      cmdline, 0UL);
	if (ret) {
		errno = ret < 0 ? -ret : ret;
		die("kexec_file_load");
	}

	close(kfd);
	close(ifd);
	printf("pecm30-kexec: image loaded, %s\n",
	       no_exec ? "not jumping (-n)" : "jumping now");

	if (no_exec) {
		fflush(stdout);
		return 0;
	}

	execute(argc, argv);
	return 0;
}
