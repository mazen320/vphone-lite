"""Time a Settings Home Screen tap and verify the response to one drag on a test phone."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import socket
import statistics
import sys
import tempfile
import time

import measure
from topology import MODES, trial_placement

SETTINGS = {"bundle_id": "com.apple.Preferences"}


class Pattern:
    """Sample high-contrast detail. Uniform backgrounds must never count as app content."""
    def __init__(self, frame):
        self.size = w, h = frame[:2]
        self.channels = frame[2]
        stride, rows = (w + 7) // 8, (h + 7) // 8
        self.edges = []
        for y in range(rows // 6, rows * 4 // 5):
            for x in range(1, stride - 1):
                i = y * stride + x
                diff, side, channel = max((c[i+step] - c[i], step, k)
                                          for k, c in enumerate(self.channels) for step in (-1, 1))
                if diff >= 56:
                    self.edges.append((i, i+side, channel))
        if len(self.edges) < 100:
            raise ValueError("Too little screen detail for a reliable reference")

    def score(self, frame):
        if frame[:2] != self.size:
            raise ValueError("Screen dimensions changed")
        pairs = tuple(zip(self.channels, frame[2]))
        return sum(frame[2][k][j] - frame[2][k][i] >= 32 and
                   all(abs(a[i] - b[i]) <= 24 for a, b in pairs)
                   for i, j, k in self.edges) / len(self.edges)


class ScrolledList:
    """Look for the lower portion of the same list translated upward after a drag."""
    def __init__(self, content):
        self.content = content
        w, h = content.size
        self.cols, self.rows = (w + 7) // 8, (h + 7) // 8
        self.points = [(i, j, k) for i, j, k in content.edges
                       if i // self.cols >= self.rows // 2]
        if len(self.points) < 50:
            raise ValueError("Too little detail in the lower Settings list")

    def score(self, frame):
        if self.content.score(frame) >= 0.40:
            return 0
        # Match the same color and edge direction with one grid row of
        # vertical tolerance. Inertia changes how far a list travels.
        stride = self.cols
        channels = frame[2]
        pairs = tuple(zip(self.content.channels, channels))
        hist = [0] * (self.rows // 2)
        minimum = self.rows // 12
        for i, j, k in self.points:
            c = channels[k]
            last = -1
            for dy in range(minimum, min(len(hist)-1, i//stride - self.rows//7)):
                t = i - stride * dy
                if (c[t+j-i] - c[t] >= 32 and
                        all(abs(a[i] - b[t]) <= 36 for a, b in pairs)):
                    for shift in range(max(last+1, dy-1), dy+2):
                        hist[shift] += 1
                    last = dy+1
        return max(hist[minimum:]) / len(self.points)


def same_icon(reference, screen, icon):
    if screen[:2] != reference[:2]:
        return False
    w, h = screen[:2]
    cols = (w + 7) // 8
    x, y = (round(pos * length / 8) for pos, length in zip(icon, (w, h)))
    radius = max(2, w // 192)
    if x < radius or x+radius >= cols or y < radius or y+radius >= (h+7)//8:
        return False
    pairs = tuple(zip(reference[2], screen[2]))
    offsets = range(-radius, radius+1)
    pixels = [(y+dy)*cols + x+dx for dx in offsets for dy in offsets]
    return sum(any(abs(a[i] - b[i]) > 16 for a, b in pairs) for i in pixels) <= len(pixels) * 0.08


def wait_match(sample, target, threshold, timeout, *, observe=None, now=time.monotonic, sleep=time.sleep):
    deadline = now() + timeout
    while now() < deadline:
        start = now()
        screen = sample()
        captured = now()
        if captured > deadline:
            return None
        if observe is not None:
            observe(screen, captured)
        if target.score(screen) >= threshold:
            return captured
        sleep(max(0, 0.075 - (now() - start)))
    return None


def swipe(q, sleep=time.sleep):
    y = 0.75
    try:
        q.touch(0.5, y, True)
        for step in range(1, 21):
            sleep(0.02)
            y = 0.75 - step / 100
            q.touch(0.5, y)
        sleep(0.35)
    finally:
        q.touch(0.5, y, False)


def calibrate(rpc, q, sample):
    # Wait for a stable list before recording
    # its contrast pattern. The phone may still be indexing at this point.
    rpc("apps.launch", SETTINGS)
    time.sleep(7)
    measure.position_list(q, "top")
    first = sample()
    content = Pattern(first)
    time.sleep(1)
    if content.score(sample()) < 0.95:
        raise RuntimeError("Settings changed during calibration")
    return content, ScrolledList(content)


def reset(rpc, sample):
    rpc("input.button", {"name": "home"})
    time.sleep(3)
    rpc("apps.terminate", SETTINGS)
    time.sleep(2)
    return sample()


def trial(q, sample, icon, content, moved, changed=None, probe=None):
    marks = {}
    if probe:
        marks["press"] = probe.snapshot()
    start = time.monotonic()
    try:
        q.touch(*icon, True)
        time.sleep(0.1)
    finally:
        q.touch(*icon, False)
    result = dict(change_s=None, content_s=None, scroll_confirmed_s=None)

    def screen_change(screen, captured):
        if changed and result["change_s"] is None and changed(screen) > 0.30:
            result["change_s"] = round(captured - start, 3)
            if probe:
                marks["change"] = probe.snapshot()

    seen = wait_match(sample, content, 0.80, 20, observe=screen_change)
    if seen is None:
        return result
    result["content_s"] = round(seen - start, 3)
    if probe:
        # A single image may satisfy both thresholds. No distinct interval
        # exists between them in that case.
        same = "change" in marks and result["change_s"] == result["content_s"]
        marks["content"] = marks["change"] if same else probe.snapshot()
    swipe(q)
    scrolled = wait_match(sample, moved, 0.50, 4)
    if scrolled is not None:
        result["scroll_confirmed_s"] = round(scrolled - start, 3)
        if probe:
            marks["scroll"] = probe.snapshot()
    if probe:
        result["phases"] = {}
        for left, right in (("press", "change"), ("change", "content"), ("content", "scroll")):
            if left in marks and right in marks and marks[left] is not marks[right]:
                result["phases"][right] = probe.interval(marks[left], marks[right])
    return result


def summary(rows):
    out = {}
    for mode in sorted({row["mode"] for row in rows}):
        series = [row for row in rows if row["mode"] == mode]
        stats = dict(attempts=len(series))
        for key in ("change_s", "content_s", "scroll_confirmed_s"):
            times = [r[key] for r in series if r[key] is not None]
            stats[key] = round(statistics.median(times), 3) if times else None
            stats[key + "_missing"] = len(series) - len(times)
        out[mode] = stats
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--vm", required=True, type=Path)
    p.add_argument("--checkout", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--icon", nargs=2, type=float, required=True, metavar=("X", "Y"),
                   help="Normalized Settings icon center on the first Home Screen")
    p.add_argument("--order", default="00000",
                   help="0 original, 1 large L3, 4 large L3 for application CPUs only")
    p.add_argument("--settle", type=int, default=130)
    p.add_argument("--phases", action="store_true",
                   help="Measure Windows CPU time and Vulkan calls. Requires the test layer.")
    args = p.parse_args()
    if (not args.order or set(args.order) - {"0", "1", "4"} or args.settle < 0 or args.out.exists()
            or args.out.suffix.lower() != ".json" or not all(0 < x < 1 for x in args.icon)):
        p.error("Check icon fractions, order, settle and a new output JSON path")
    state = measure.session(args.vm)
    for file, digest in measure.PINS.items():
        measure.module(Path(file).stem, args.checkout / file, digest)
    bench = sys.modules["bench"]
    rpc = bench.vphoned.rpc
    socket.setdefaulttimeout(60)
    q = measure.checked_qmp(bench.Qmp, int(state["Qmp"]))
    ready = rpc("setup.status")
    if not ready.get("data_migration_done") or (ready.get("pending") and not ready.get("setup_done")):
        raise RuntimeError("Finish device setup before testing")
    time.sleep(args.settle)
    if measure.session(args.vm) != state:
        raise RuntimeError("Phone session changed")
    rows = []
    with ExitStack() as resources, tempfile.TemporaryDirectory(dir=args.out.parent) as folder:
        probe = None
        if args.phases:
            from phases import Probe
            probe = resources.enter_context(Probe(int(state["Pid"]), q))
        path = (Path(folder).resolve() / "screen.ppm").as_posix()

        def sample():
            return bench.screen_sample(q, path)

        rpc("screen.unlock")
        rpc("input.button", {"name": "home"})
        time.sleep(3)
        content, moved = calibrate(rpc, q, sample)
        reference = reset(rpc, sample)
        if content.score(reference) >= 0.4 or moved.score(reference) >= 0.4:
            raise RuntimeError("Indistinct Home Screen")
        warmup = trial(q, sample, args.icon, content, moved,
                       lambda frame: bench.changed_fraction(reference, frame), probe)
        print("Warm-up", warmup, flush=True)
        if warmup["scroll_confirmed_s"] is None:
            raise RuntimeError("Calibration failed. Check icon location and app state.")
        for arm in args.order:
            with trial_placement(int(state["Pid"]), arm, q):
                home = reset(rpc, sample)
                if (not same_icon(reference, home, args.icon)
                        or bench.changed_fraction(reference, home) > 0.04):
                    raise RuntimeError("Home Screen changed before icon tap")
                result = trial(q, sample, args.icon, content, moved,
                               lambda frame: bench.changed_fraction(home, frame), probe)
            rows.append(dict(mode=MODES[arm], **result))
            print({k: v for k, v in rows[-1].items() if k != "phases"}, flush=True)
            doc = dict(order=args.order, settle=args.settle, warmup=warmup, rows=rows, summary=summary(rows))
            args.out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
            if result["content_s"] is None:
                raise RuntimeError("Settings content unconfirmed. Check the phone before more taps.")
    print(doc["summary"])


if __name__ == "__main__":
    main()
