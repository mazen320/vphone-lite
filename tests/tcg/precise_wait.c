/* Exercise the exact header compiled into the Windows x64 QEMU main loop. */
#include <windows.h>
#include <glib.h>
#include <stdint.h>
#include <stdio.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>

static enum { NORMAL, BOTH, FAIL, ARM_FAIL, CAPACITY } mode;
static guint polled, calls;
static int64_t requested;
static LONGLONG armed;
static BOOL test_arm(HANDLE h, const LARGE_INTEGER *due, LONG p,
                     PTIMERAPCROUTINE fn, LPVOID arg, BOOL wake)
{
    assert(h && p == 0 && !fn && !arg && !wake);
    armed = due->QuadPart;
    if (mode == ARM_FAIL) {
        return FALSE;
    }
    return SetWaitableTimer(h, due, p, fn, arg, wake);
}

static int qemu_poll_ns(GPollFD *fds, guint n, int64_t ns)
{
    calls++;
    polled = n;
    requested = ns;
    if (mode == BOTH) {
        fds[0].revents = G_IO_IN;
        fds[n-1].revents = G_IO_IN;
        return 2;
    }
    if (mode == FAIL) {
        errno = EINVAL;
        return -1;
    }
    if (mode == CAPACITY) {
        return 0;
    }
    /* Win32 non-ppoll branch of util/qemu-timer.c for these short waits. */
    return g_poll(fds, n, ns < 0 ? -1 : (int)((ns + 999999) / 1000000));
}

#define SetWaitableTimer test_arm
#include "lite-precise-wait.h"
#undef SetWaitableTimer

static int run(GPollFD *fds, guint n, guint capacity, int64_t ns, int extra)
{
    calls = 0;
    armed = 0;
    int rv = lite_poll_ns(fds, n, capacity, ns);
    assert(calls == 1 && requested == ns && polled == n + extra);
    if (extra) {
        assert(armed == -((ns + 99) / 100));
        assert(!fds[n].fd && !fds[n].events && !fds[n].revents);
    }
    return rv;
}

int main(int argc, char **argv)
{
    GPollFD fds[MAXIMUM_WAIT_OBJECTS] = {0};
    HANDLE e = CreateEventW(NULL, FALSE, FALSE, NULL);
    assert(e != NULL);
    fds[0].fd = (DWORD_PTR)e;
    fds[0].events = G_IO_IN;
    assert(argc == 2);
    int on = !strcmp(argv[1], "on");
    assert(on || !strcmp(argv[1], "off"));

    /* Use a real GLib wait and a real auto-reset event. */
    assert(SetEvent(e));
    assert(run(fds, 1, 2, -1, 0) == 1 && fds[0].revents == G_IO_IN);
    assert(WaitForSingleObject(e, 0) == WAIT_TIMEOUT);
    assert(run(fds, 1, 2, 0, 0) == 0 && !fds[0].revents);
    assert(run(fds, 1, 2, 1000000, 0) == 0);
    assert(run(fds, 1, 2, 700013, on) == 0 && !fds[0].revents);
    for (int i = 0; i < 12; i++) {
        assert(SetEvent(e));
        assert(run(fds, 1, 2, 13100101, on) == 1 && fds[0].revents == G_IO_IN);
        assert(WaitForSingleObject(e, 0) == WAIT_TIMEOUT);
    }
    mode = CAPACITY;
    assert(run(fds, 1, 1, 12000, 0) == 0 && !armed);
    assert(run(fds, 63, 64, 333333, 0) == 0 && !armed);
    assert(run(fds, 62, 64, 333333, on) == 0);
    assert(run(fds, 1, 2, 20000001, 0) == 0 && !armed);

    mode = FAIL;
    assert(run(fds, 1, 2, 100101, on) == -1 && errno == EINVAL);
    if (on) {
        mode = BOTH;
        assert(run(fds, 1, 2, 900001, 1) == 1 && fds[0].revents == G_IO_IN);
        mode = ARM_FAIL;
        assert(run(fds, 1, 2, 100101, 0) == 0 && armed == -1002);
        assert(run(fds, 1, 2, 100101, 0) == 0 && !armed);
    }
    assert(CloseHandle(e));
    printf("Precise wait %s passed\n", argv[1]);
    return 0;
}
