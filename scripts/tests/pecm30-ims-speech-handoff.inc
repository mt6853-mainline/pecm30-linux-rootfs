static void test_sealed_handoff (void)
{
    const Pecm30SpeechBackendOps *ops = pecm30_speech_backend_get_ops ();
    g_autoptr(GError) error = NULL;
    int endpoint = open (g_getenv ("REPLAY_PTY"), O_RDWR | O_NONBLOCK | O_CLOEXEC | O_NOCTTY);

    g_assert_cmpint (endpoint, >=, 0);
    fixture_begin (15000);
    printf ("ROOT %s\n", fixture.directory);
    g_assert_true (pecm30_speech_backend_begin_idle_claim (fixture.backend, &error));
    wait_idle_claim (FALSE);
    g_assert_cmpint (fixture.backend->mode, ==, BACKEND_IDLE);
    const gchar *failure = g_getenv ("REPLAY_FAILURE");
    if (failure && *failure) {
        if (g_str_equal (failure, "fault")) {
            error = g_error_new_literal (G_IO_ERROR, G_IO_ERROR_CLOSED, "synthetic fault");
            backend_fault (fixture.backend, error);
            g_assert_cmpint (fixture.backend->ownership_receipt, ==, -1);
        } else if (g_str_equal (failure, "unlock")) {
            g_assert_cmpint (flock (fixture.backend->journal_lock, LOCK_UN), ==, 0);
        } else if (g_str_equal (failure, "duplicate")) {
            g_assert_cmpint (dup (fixture.backend->ownership_receipt), >=, 0);
        } else if (g_str_equal (failure, "unsealed")) {
            char bytes[512];
            ssize_t length = pread (fixture.backend->ownership_receipt, bytes, sizeof (bytes), 0);
            g_assert_cmpint (length, >, 0);
            journal_revoke (fixture.backend);
            int replacement = memfd_create ("pecm30-speech-v1", MFD_CLOEXEC | MFD_ALLOW_SEALING);
            g_assert_cmpint (replacement, >=, 0);
            g_assert_cmpint (fchmod (replacement, 0400), ==, 0);
            g_assert_cmpint (write (replacement, bytes, length), ==, length);
        } else
            g_assert_not_reached ();
        printf ("FAULT\n");
        fflush (stdout);
        g_assert_cmpint (getchar (), ==, 'y');
        close (endpoint);
        fixture_end ();
        return;
    }
    for (guint cycle = 0; cycle < 2; cycle++) {
        BackendReply start = {0}, stop = {0};

        ops->start (fixture.backend, &fixture.backend->config.scope, start_done, &start);
        wait_reply (&start);
        g_assert_no_error (start.error);
        g_assert_true (start.success);
        ops->stop (fixture.backend, &fixture.backend->config.scope, &start.proof, stop_done, &stop);
        wait_reply (&stop);
        g_assert_no_error (stop.error);
        g_assert_true (stop.success);
    }
    g_assert_true (pecm30_speech_backend_retire (fixture.backend, &error));
    g_assert_no_error (error);
    g_assert_cmpint (fixture.backend->ownership_receipt, ==, -1);
    printf ("REVOKED\n");
    fflush (stdout);
    g_assert_cmpint (getchar (), ==, 'y');
    close (endpoint);
    fixture_end ();
}
