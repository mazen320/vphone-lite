"""Run a timed Orbit round on a dedicated, unlocked test phone. Verify the final HUD visually."""
import argparse
from contextlib import nullcontext
import json
from pathlib import Path
import socket
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "phone"))
try:
    import edges
    import measure
    import presents
finally:
    sys.path.pop(0)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "frames"))
try:
    import window_changes
finally:
    sys.path.pop(0)

BUNDLE = "app.vphonelite.orbit"
LANES = (0, 1, 1, 0, 1, 0, 0, 1, 0, 1, 1, 1, 0, 0, 1, 0, 1, 0, 0, 1)
DURATION = 24


def tap(q, y, sleep):
    q.touch(.5, y, True)
    try:
        sleep(.09)
    finally:
        q.touch(.5, y, False)


def play(q, active, now=time.perf_counter, sleep=time.sleep):
    # Deadlines are relative to the first press. Never chain sleeps from a late input.
    start = now()
    delays = []
    tap(q, .765, sleep)
    if active:
        for i in range(1, len(LANES)):
            if LANES[i] == LANES[i-1]:
                continue
            target = start + i * 1.2 + .51
            sleep(max(0, target - now()))
            late = now() - target
            if late >= .69:
                raise RuntimeError("Missed an entire input window. Inspect the test phone.")
            delays.append(max(0, late))
            tap(q, .765, sleep)
    sleep(max(0, start + DURATION - now()))
    return dict(switches=len(delays), max_late_ms=round(1000 * max(delays, default=0), 3),
                elapsed_s=round(now() - start, 3))


def prepare(q, rpc, toggle):
    status = rpc("setup.status")
    if not status.get("data_migration_done") or (status.get("pending") and not status.get("setup_done")):
        raise RuntimeError("Finish phone setup first")
    if rpc("apps.launch", {"bundle_id": BUNDLE}).get("frontmost_verified") is not True:
        raise RuntimeError("Cannot confirm Orbit is in front. Check the app installation and unlock the phone.")
    time.sleep(6)
    if toggle:
        tap(q, 219 / 1864, time.sleep)
        time.sleep(1.2)


def run(opts):
    state = measure.session(opts.vm)
    for file, pin in measure.PINS.items():
        measure.module(Path(file).stem, opts.checkout / file, pin)
    bench = sys.modules["bench"]
    socket.setdefaulttimeout(30)
    q = measure.checked_qmp(bench.Qmp, int(state["Qmp"]))
    try:
        pid = int(state["Pid"])
        if opts.frames:
            presents.header(presents.snapshot(pid))
        if measure.session(opts.vm) != state:
            raise RuntimeError("Phone session changed")
        prepare(q, bench.vphoned.rpc, opts.toggle_rate)
        if opts.census:
            before = edges.mark(q, census=True)
        capture = nullcontext()
        if opts.window:
            frequency, _ = presents.header(presents.snapshot(pid))
            capture = window_changes.record(pid, frequency, DURATION, opts.window == "fast")
        with capture as finish:
            if opts.window and measure.session(opts.vm) != state:
                raise RuntimeError("Phone changed before capture")
            if opts.frames:
                initial = presents.header(presents.snapshot(pid))[1]
                begin = presents.ticks()
            result = play(q, not opts.hands_off)
            if opts.frames:
                end = presents.ticks()
            if finish is not None:
                result["window"] = finish(begin, end)
        if opts.census:
            after = edges.mark(q, census=True)
            if after["mark"] != before["mark"] + 1:
                raise RuntimeError("Concurrent census activity")
            if after["state"] == "flushed":
                result["census"] = dict(excluded="cache flush")
            elif after["state"] == "count" and after["flushes"] == before["flushes"]:
                result["census"] = {k: after[k] for k in ("entries", *edges.CENSUS_PATHS)}
            else:
                raise RuntimeError("Inconsistent census result")
        if opts.frames:
            stats = presents.summarize(presents.snapshot(pid), initial, begin, end, False)
            result["presentation"] = {k: stats[k] for k in
                                      ("calls", "interval_ms", "at_least_50ms", "first_ms", "tail_ms",
                                       "long_inside_ms", "long_outside_ms", "gaps_ms")}
    finally:
        q.f.close()
    if measure.session(opts.vm) != state:
        raise RuntimeError("Phone session changed")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vm", required=True, type=Path)
    parser.add_argument("--checkout", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--hands-off", action="store_true", help="Only press Start")
    parser.add_argument("--toggle-rate", action="store_true", help="Tap the rate control before starting")
    parser.add_argument("--frames", action="store_true", help="Read the developer Vulkan layer")
    parser.add_argument("--window", nargs="?", const="default", choices=("default", "fast"),
                        help="Count window changes with --frames. Use fast for a 1 ms capture request.")
    parser.add_argument("--census", action="store_true", help="Briefly pause on both sides of the round")
    opts = parser.parse_args()
    if opts.window and (not opts.frames or opts.census):
        parser.error("Use --window with --frames on a separate round without --census")
    if opts.out.exists() or opts.out.suffix.lower() != ".json" or not opts.out.parent.is_dir():
        parser.error("Choose a new JSON path in an existing folder")
    data = run(opts)
    with opts.out.open("x", encoding="ascii") as file:
        json.dump(data, file, indent=2)
        file.write("\n")
    print(json.dumps(data))
    print("Check the score and requested rate on the phone. Expected",
          "10/20" if opts.hands_off else "20/20", "for a completed round.")


if __name__ == "__main__":
    main()
