"""Count observed changes in a single verified emulator window during an Orbit round."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import ctypes as c
from pathlib import Path
import subprocess

SECOND = 10_000_000  # Windows.Graphics.Capture timestamps are in 100 ns units.


def summarize(text, begin, end, frequency):
    """Use [begin, end) on the same performance counter as the presentation layer."""
    if frequency <= 0 or not 0 < begin < end:
        raise ValueError("Invalid capture clock")
    first = (begin * SECOND + frequency - 1) // frequency
    stop = (end * SECOND + frequency - 1) // frequency
    if stop <= first:
        raise ValueError("Empty capture interval")
    size, previous = None, 0
    changes, faint, strong, samples = [], 0, 0, 0
    longest_sample = 0
    for line in text.splitlines():
        tag, timestamp, delta, total = line.split()
        stamp, changed, points = int(timestamp), int(delta), int(total)
        if tag != "sample" or stamp <= previous or points < 16:
            raise ValueError("Invalid capture sample")
        if size is None:
            if changed != -1 or stamp >= first:
                raise ValueError("No image baseline before the round")
            size = points
        elif points != size or not 0 <= changed <= points:
            raise ValueError("Invalid pixel counts or window changed size")
        if first <= stamp < stop:
            if samples:
                longest_sample = max(longest_sample, stamp - previous)
            samples += 1
            faint += changed >= 1
            strong += changed >= 16
            if changed >= 4:
                changes.append(stamp)
        previous = stamp
    if not samples:
        raise ValueError("No capture samples inside the round. Check display power and window visibility.")
    gaps = sorted(b - a for a, b in zip(changes, changes[1:]))

    def ms(ticks):
        return round(ticks / 10000, 3)

    def percentile(p):
        return ms(gaps[(len(gaps) * p + 99) // 100 - 1]) if gaps else None

    long = [[ms(a - first), ms(b - a)] for a, b in zip(changes, changes[1:]) if b - a >= SECOND // 20]
    return dict(samples=samples, sample_max_ms=ms(longest_sample) if samples > 1 else None,
                points=size, changed_1=faint, changed_4=len(changes),
                changed_16=strong, changes_per_s=round(len(changes) * SECOND / (stop - first), 3),
                first_ms=ms(changes[0] - first) if changes else None,
                tail_ms=ms(stop - changes[-1]) if changes else None,
                p50_ms=percentile(50), p95_ms=percentile(95), p99_ms=percentile(99),
                longest_ms=ms(gaps[-1]) if gaps else None, gaps_50=len(long), gaps_ms=long)


def phone_window(pid):
    api = c.WinDLL("user32", use_last_error=True)
    callback = c.WINFUNCTYPE(c.c_int, c.c_void_p, c.c_ssize_t)
    api.EnumWindows.argtypes = [callback, c.c_ssize_t]
    api.GetWindowThreadProcessId.argtypes = [c.c_void_p, c.POINTER(c.c_uint32)]
    api.GetClassNameW.argtypes = [c.c_void_p, c.c_wchar_p, c.c_int]
    api.IsWindowVisible.argtypes = [c.c_void_p]
    found = []

    @callback
    def visit(hwnd, _):
        owner = c.c_uint32()
        api.GetWindowThreadProcessId(hwnd, c.byref(owner))
        if owner.value == pid and api.IsWindowVisible(hwnd):
            name = c.create_unicode_buffer(128)
            if api.GetClassNameW(hwnd, name, len(name)) and name.value == "SDL_app":
                found.append(hwnd)
        return True

    if not api.EnumWindows(visit, 0) or len(found) != 1:
        raise RuntimeError("Expected one visible phone window on the verified emulator")
    return found[0]


@contextmanager
def record(pid, frequency, seconds, fast=False):
    """Run the built helper only during a verified, dedicated phone session."""
    exe = Path(__file__).resolve().parents[2] / ".build" / "frames" / "window-capture.exe"
    if not exe.is_file():
        raise RuntimeError("Build the optional window probe with tests/frames/build-window.ps1 first")
    args = [str(exe), str(pid), str(phone_window(pid)), str(seconds + 3)]
    if fast:
        args.append("--1ms")
    with subprocess.Popen(args, stdout=subprocess.PIPE, text=True, encoding="ascii",
                          creationflags=subprocess.CREATE_NO_WINDOW) as child, ThreadPoolExecutor(1) as io:
        try:
            line = io.submit(child.stdout.readline).result(timeout=12).split()
            if len(line) != 4 or line[0] != "ready" or int(line[1]) != frequency:
                raise RuntimeError("Window probe did not start with a matching clock")
            width, height = map(int, line[2:])
            if min(width, height) <= 0:
                raise ValueError("Invalid capture size")
            # Drain throughout the trial. A full pipe would stall acquisition.
            pending = io.submit(child.stdout.read)

            def finish(begin, end):
                if child.wait(timeout=seconds + 10):
                    raise RuntimeError("Window capture failed. Check window visibility and size.")
                result = summarize(pending.result(), begin, end, frequency)
                return dict(width=width, height=height, requested_ms=1 if fast else None, **result)

            yield finish
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
