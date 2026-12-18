"""Time a Home Screen tap and verify an in-app response on a dedicated test phone."""
import argparse
from contextlib import ExitStack, nullcontext
import json
from pathlib import Path
import socket
import statistics
import sys
import tempfile
import time

import measure
from topology import MODES, TAP_MODES, trial_placement

APPS = dict(zip(("settings", "calendar", "notes"), ({"bundle_id": b} for b in measure.BUNDLES)))
SETTINGS = APPS["settings"]


class Pattern:
    """Sample high-contrast detail. Uniform backgrounds must never count as app content."""
    def __init__(self, frame, bounds=None):
        self.size = w, h = frame[:2]
        self.channels = frame[2]
        stride, rows = (w + 7) // 8, (h + 7) // 8
        self.edges = []
        lo, hi = (rows // 6, rows * 4 // 5) if bounds is None else (int(v * rows) for v in bounds)
        if not 0 <= lo < hi <= rows:
            raise ValueError("Invalid reference bounds")
        for y in range(lo, hi):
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


def press(q, point):
    try:
        q.touch(*point, True)
        time.sleep(0.1)
    finally:
        q.touch(*point, False)


def button_pattern(before, after):
    """Keep only detail newly visible after tapping the app's control."""
    target = Pattern(after, (.06, .98))
    if before[:2] != target.size:
        raise ValueError("Screen dimensions changed")
    # Drop edges already present on the app screen. Merely dimming the
    # background of Calendar must not count as opening the search controls.
    target.edges = [(i, j, k) for i, j, k in target.edges
                    if before[2][k][j] - before[2][k][i] < 16]
    if len(target.edges) < 20:
        raise ValueError("Too little new detail after the control tap")
    return target


class MenuPattern:
    """A popover can settle a few pixels left or right of its tap anchor."""
    def __init__(self, target, path):
        self.target = target
        self.path = Path(path)
        self.shift = 0

    def score(self, frame):
        # The pinned screen_sample just validated this P6 dump. Read the
        # same capture at full horizontal resolution, without another QMP call.
        base = self.target.score(frame)
        self.shift = 0
        if base >= .90:
            return base
        w, h = frame[:2]
        data = self.path.read_bytes()
        stride = (w * 3 + 3) & ~3
        if len(data) < stride * h:
            stride = w * 3
        if len(data) < stride * h:
            raise ValueError("Incomplete screen capture")
        rgb = memoryview(data)[-stride * h:]
        cols = (w + 7) // 8
        channels = self.target.channels
        def offset(i):
            y, x = divmod(i, cols)
            return 8 * (y * stride + x * 3)
        # Two grid cells cover the offsets seen on the test phone. Never
        # allow a candidate displacement to wrap around the row boundary.
        limit = min(16, w // 50)
        points = [(offset(i), offset(j), k, tuple(c[i] for c in channels))
                  for i, j, k in self.target.edges
                  if all(limit <= (idx % cols) * 8 < w - limit for idx in (i, j))]
        if len(points) < 20:
            return base
        # Require the same shift for every edge, never independent best fits.
        for dx in (x for step in range(1, limit + 1) for x in (-step, step)):
            d = 3 * dx
            hits = sum(rgb[j+d+k] - rgb[i+d+k] >= 32 and
                       all(abs(rgb[i+d+n] - value) <= 24 for n, value in enumerate(color))
                       for i, j, k, color in points)
            score = hits / len(self.target.edges)
            if score > base:
                base, self.shift = score, dx
                if base >= .90:
                    break
        return base


def launch_reference(rpc, params):
    if rpc("apps.launch", params).get("frontmost_verified") is not True:
        raise RuntimeError("Cannot confirm the frontmost app for calibration")


def calibrate_control(rpc, q, sample, app, button):
    launch_reference(rpc, APPS[app])
    time.sleep(8)
    first = sample()
    # Calendar's date row stays fixed while the timeline can move with the clock.
    bounds = (.06, .23) if app == "calendar" else (.06, .91)
    content = Pattern(first, bounds)
    time.sleep(1)
    if content.score(sample()) < .95:
        raise RuntimeError("Unstable app reference")
    press(q, button)
    # The first Search view after boot can still be animating at four
    # seconds. Only preparation gets extra time. trial() keeps its deadline.
    time.sleep(8 if app == "calendar" else 4)
    after = sample()
    time.sleep(.5)
    check = sample()
    target = button_pattern(first, after)
    if app == "calendar":
        # The blinking cursor can contribute four of 39 new edges in
        # either state. Learn only stationary detail across both frames,
        # then check it against an independent capture.
        stable = {(i, j, k) for i, j, k in button_pattern(first, check).edges
                  if all(abs(a[i] - b[i]) <= 24 for a, b in zip(after[2], check[2]))}
        target.edges = [edge for edge in target.edges if edge in stable]
        if len(target.edges) < 20:
            raise RuntimeError("Too little stable Search detail")
        time.sleep(.25)
        check = sample()
    if target.score(first) >= .4 or target.score(check) < .90:
        raise RuntimeError("Unstable or indistinct control response")
    return content, target


def calibrate(rpc, q, sample):
    # Wait for a stable list before recording
    # its contrast pattern. The phone may still be indexing at this point.
    launch_reference(rpc, SETTINGS)
    time.sleep(7)
    measure.position_list(q, "top")
    first = sample()
    for attempt in range(4):
        content = Pattern(first)
        time.sleep(1)
        check = sample()
        if content.score(check) >= 0.95:
            return content, ScrolledList(content)
        # The first list can change as indexing completes. Only observe
        # during calibration. Never repeat a launch, touch or timed trial.
        if attempt == 0:
            print("Waiting for Settings to settle before calibration.", flush=True)
        first = check
    raise RuntimeError("Settings changed during calibration")


def reset(rpc, sample, app="settings"):
    rpc("input.button", {"name": "home"})
    time.sleep(3)
    rpc("apps.terminate", APPS[app])
    time.sleep(2)
    return sample()


def trial(q, sample, icon, content, moved, changed=None, probe=None, *, button=None):
    marks = {}
    if probe:
        marks["press"] = probe.snapshot()
    start = time.monotonic()
    press(q, icon)
    action = "scroll" if button is None else "button"
    response = action + "_confirmed_s"
    result = {"change_s": None, "content_s": None, response: None}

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
    if button is None:
        swipe(q)
    else:
        press(q, button)
    confirmed = wait_match(sample, moved, 0.50 if button is None else 0.80, 4)
    if confirmed is not None:
        result[response] = round(confirmed - start, 3)
        if isinstance(moved, MenuPattern):
            result["menu_shift_px"] = moved.shift
        if probe:
            marks[action] = probe.snapshot()
    if probe:
        result["phases"] = {}
        for left, right in (("press", "change"), ("change", "content"), ("content", action)):
            if left in marks and right in marks and marks[left] is not marks[right]:
                result["phases"][right] = probe.interval(marks[left], marks[right])
    return result


def summary(rows, response="scroll_confirmed_s"):
    out = {}
    for mode in sorted({row["mode"] for row in rows}):
        series = [row for row in rows if row["mode"] == mode]
        stats = dict(attempts=len(series))
        for key in ("change_s", "content_s", response):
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
    p.add_argument("--app", choices=APPS, default="settings")
    p.add_argument("--button", nargs=2, type=float, metavar=("X", "Y"),
                   help="Center of Calendar Search or Notes More on a dedicated test phone")
    p.add_argument("--translations", action="store_true",
                   help="Measure JIT work in a developer build. Requires --phases.")
    p.add_argument("--icon", nargs=2, type=float, required=True, metavar=("X", "Y"),
                   help="Normalized app icon center on the first Home Screen")
    p.add_argument("--order", default="00000",
                   help="0 original, 1 large L3, 4 large L3 for application CPUs only, "
                        "5 one logical processor per core for vCPUs on an existing 96 MiB launch mask")
    p.add_argument("--settle", type=int, default=130)
    p.add_argument("--phases", action="store_true",
                   help="Measure Windows CPU time and Vulkan calls. Requires the test layer.")
    p.add_argument("--traffic", action="store_true",
                   help="Profile translated instructions in a separate Lite run. Requires --phases.")
    profiling = p.add_mutually_exclusive_group()
    profiling.add_argument("--census", action="store_true",
                           help="Count user-mode block visits on a dedicated census build.")
    profiling.add_argument("--short-guards", action="store_const", dest="census", const="short",
                           help="Count one-instruction arithmetic skips on a developer build.")
    profiling.add_argument("--edges", action="store_true",
                   help="Profile full relaunch cycles. Briefly pauses a dedicated developer phone.")
    args = p.parse_args()
    record_paths = args.edges or args.census
    if record_paths and (args.traffic or args.translations or len(args.order) < 2 or set(args.order) != {"0"}):
        p.error("Path profiling requires at least two original-placement runs without other profilers")
    if args.traffic and set(args.order) != {"0"}:
        p.error("--traffic requires original placement (--order 000...)")
    if args.traffic and (not args.phases or args.translations):
        p.error("--traffic requires --phases on the packaged Lite engine without --translations")
    if args.translations and not args.phases:
        p.error("--translations requires --phases")
    if ((args.app == "settings") != (args.button is None)
            or (args.button and not all(0 < x < 1 for x in args.button))):
        p.error("Use --button X Y for Calendar and Notes only")
    if (not args.order or set(args.order).difference(TAP_MODES) or args.settle < 0 or args.out.exists()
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
            probe = resources.enter_context(Probe(int(state["Pid"]), q, translations=args.translations))
        if args.traffic:
            import traffic
            probe = resources.enter_context(traffic.profile(args.vm, state, q, args.checkout, probe))
        path = (Path(folder).resolve() / "screen.ppm").as_posix()

        def sample():
            return bench.screen_sample(q, path)

        measure.confirm_wake(rpc)
        rpc("input.button", {"name": "home"})
        time.sleep(3)
        if args.button:
            content, moved = calibrate_control(rpc, q, sample, args.app, args.button)
            if args.app == "notes":
                moved = MenuPattern(moved, path)
        else:
            content, moved = calibrate(rpc, q, sample)
        reference = reset(rpc, sample, args.app)
        if content.score(reference) >= 0.4 or moved.score(reference) >= 0.4:
            raise RuntimeError("Indistinct Home Screen")

        def attempt(home):
            with probe.during_trial() if args.traffic else nullcontext():
                return trial(q, sample, args.icon, content, moved,
                             lambda frame: bench.changed_fraction(home, frame), probe, button=args.button)

        warmup = attempt(reference)
        print("Warm-up", warmup, flush=True)
        response = "button_confirmed_s" if args.button else "scroll_confirmed_s"
        if warmup[response] is None:
            raise RuntimeError("Calibration failed. Check icon location and app state.")
        if record_paths:
            import edges
            # Each interval covers a full cycle including resetting Home,
            # terminating the app, opening it and checking the first action.
            edge_start = edges.session_mark(args.vm, state, q, census=args.census)
        for arm in args.order:
            with trial_placement(int(state["Pid"]), arm, q):
                home = reset(rpc, sample, args.app)
                if (not same_icon(reference, home, args.icon)
                        or bench.changed_fraction(reference, home) > 0.04):
                    raise RuntimeError("Home Screen changed before icon tap")
                result = attempt(home)
            if record_paths:
                result["edge_end"] = edges.session_mark(args.vm, state, q, census=args.census)
            rows.append(dict(mode=MODES[arm], **result))
            print({k: v for k, v in rows[-1].items() if k not in ("phases", "edge_end")}, flush=True)
            doc = dict(app=args.app, order=args.order, settle=args.settle, translations=args.translations,
                       warmup=warmup, rows=rows, summary=summary(rows, response))
            if record_paths:
                doc["edge_start"] = edge_start
                doc["census"] = args.census
            if args.traffic:
                doc["traffic_hz"] = traffic.HZ
            args.out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
            if result["content_s"] is None:
                raise RuntimeError("App content unconfirmed. Check the phone before more taps.")
    print(doc["summary"])


if __name__ == "__main__":
    main()
