#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <linux/capability.h>
#include <stdio.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <unistd.h>

#define SPEECH_CAPABILITIES 0x002210c0U

int
main (int count, char **arguments)
{
    struct __user_cap_header_struct header = {.version = _LINUX_CAPABILITY_VERSION_3};
    struct __user_cap_data_struct capabilities[2] = {{0}};

    assert (count == 2 && getuid () == 0 && geteuid () == 0);
    if (!strcmp (arguments[1], "--prepare")) {
        char *child_arguments[] = {arguments[0], "--check", NULL};

        assert (prctl (PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL, 0, 0, 0) == 0);
        for (unsigned int capability = 0; capability < 64; capability++) {
            int result;

            if (capability < 32 && (SPEECH_CAPABILITIES & (1U << capability)))
                continue;
            result = prctl (PR_CAPBSET_DROP, capability, 0, 0, 0);
            assert (result == 0 || errno == EINVAL);
        }
        capabilities[0].permitted = SPEECH_CAPABILITIES;
        capabilities[0].effective = SPEECH_CAPABILITIES;
        assert (syscall (SYS_capset, &header, capabilities) == 0);
        assert (prctl (PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) == 0);
        execv (arguments[0], child_arguments);
        return 127;
    }
    assert (!strcmp (arguments[1], "--check"));
    assert (prctl (PR_GET_NO_NEW_PRIVS, 0, 0, 0, 0) == 1);
    assert (syscall (SYS_capget, &header, capabilities) == 0);
    assert (capabilities[0].effective == SPEECH_CAPABILITIES);
    assert (capabilities[0].permitted == SPEECH_CAPABILITIES);
    assert (!capabilities[0].inheritable && !capabilities[1].inheritable);
    assert (!capabilities[1].effective && !capabilities[1].permitted);
    for (unsigned int capability = 0; capability < 64; capability++) {
        int expected = capability < 32 && (SPEECH_CAPABILITIES & (1U << capability));
        int bounded = prctl (PR_CAPBSET_READ, capability, 0, 0, 0);
        int ambient;

        assert (bounded == !!expected || (bounded < 0 && errno == EINVAL && !expected));
        ambient = prctl (PR_CAP_AMBIENT, PR_CAP_AMBIENT_IS_SET, capability, 0, 0);
        assert (ambient == 0 || (ambient < 0 && errno == EINVAL && !expected));
    }
    assert (prctl (PR_SET_DUMPABLE, 1, 0, 0, 0) == 0);
    puts ("root exec: E/P/B=0x2210c0 I/A=0 NNP=1");
    return 0;
}
