#define main transport_fixture_main
#include "pecm30-speech-transport-runtime.c"
#undef main

void
fixture_idle_begin (void (*released) (void))
{
    guint8 packet[58] = {0};

    memset (&fixture, 0, sizeof (fixture));
    fixture.valid = TRUE;
    fixture.descriptor = -1;
    fixture.memory_flags = 1;
    fixture.enforce_prepare = TRUE;
    fixture.publish_release = released;
    g_assert_cmpint (socketpair (AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0, fixture.sockets), ==, 0);
    packet[4] = 58;
    packet[8] = 4;
    packet[14] = 0xa0;
    packet[15] = 0xaf;
    packet[16] = 0x34;
    packet[17] = 0x12;
    packet[18] = 26;
    packet[20] = 32;
    packet[22] = packet[24] = 1;
    packet[26] = 0x55;
    packet[27] = 0xaa;
    packet[29] = 0x30;
    g_assert_cmpint (write (fixture.sockets[1], packet, sizeof (packet)), ==, sizeof (packet));
}

void
fixture_idle_end (void)
{
    drain_context (NULL);
    g_assert_cmpint (fixture.descriptor, ==, -1);
    g_assert_cmpuint (fixture.opens, ==, 1);
    g_assert_cmpuint (fixture.writes, ==, 1);
    g_assert_cmpuint (fixture.mutations, ==, 4);
    g_assert_cmpuint (fixture.cursor, ==, 0);
    close (fixture.sockets[0]);
    close (fixture.sockets[1]);
}
