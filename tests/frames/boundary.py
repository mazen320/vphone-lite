"""Separate the first change of swipe direction from reaching a list boundary."""
import argparse
from bisect import bisect_right
from contextlib import nullcontext
import csv
from pathlib import Path
import socket
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "phone"))
import activity
import measure
import presents
import stages
from phases import Probe
from tap import Pattern

# The return peaks are on the 75 Hz grid. The first leg is fixed for TURNS.
TURNS = (69, 75, 81)
DISTANCES = (51, 63, 75)
DELAYS = ((51, 0), (51, 12), (63, 0))
HZ = 75


def height(t, turn, leg=.5):
    if t < leg:
        return .75 - t
    return .75 + turn - 2 * leg - abs(t - turn)


def motion(q, slot, sample=None, now=time.perf_counter, sleep=time.sleep, leg=.5, delay=0):
    """Follow the same trajectory until the chosen return. Optional separate hold."""
    turn = slot / HZ
    end = turn if sample else 2 * leg + .44
    y, sent, target = .75, 0, 0
    peak = None
    start = now() + delay
    try:
        q.touch(.5, y, True)
        while True:
            t = now()
            due = start + target / HZ
            if t < due:
                sleep(due - t)
                continue
            if t >= start + end:
                break
            elapsed = t - start
            target = max(target, int(elapsed * HZ)) + 1
            if start + target / HZ <= t:
                target += 1
            y = height(elapsed, turn, leg)
            if elapsed > leg and (peak is None or y > peak[0]):
                peak = (y, elapsed)
            q.touch(.5, y)
            sent += 1
        if sample:
            y = height(turn, turn, leg)
            q.touch(.5, y)
            sleep(.35)
            return sample()
        if not peak:
            raise ValueError("No return moves")
        return dict(target_us=round((delay + turn) * 1e6), peak_us=round((delay + peak[1]) * 1e6),
                    peak_y=round(peak[0], 5), sent=sent, skipped=round(end * HZ) - sent)
    finally:
        q.touch(.5, y, False)


def crossing(times, at):
    i = bisect_right(times, at)
    if not (0 < i < len(times)):
        raise ValueError("No observations bracketing the target")
    return times[i-1], times[i] - times[i-1]


def window_activity(moves, begin, reference):
    """Compare [-200,-80] ms and [-80,+40] ms at the nominal return."""
    # Use the pair classifier with fixed boundaries independent of actual frames.
    bounds = [reference - 200000, reference - 80000, reference + 40000]
    report = moves.report(begin, dict(queue_us=bounds, gaps=[dict(start_us=bounds[1])]))
    row = dict(reference_us=reference, app_threads=report["threads"])
    for prefix, group in (("control", "outside"), ("reference", "inside")):
        stats = report[group]
        row[prefix + "_pairs"] = stats["pairs"]
        row[prefix + "_covered_us"] = stats.get("covered_us", 0)
        for key in ("cycles_per_us", "max_thread_cycles_per_us", "median_ack_us", "p95_ack_us"):
            row[f"{prefix}_{key}"] = stats.get(key)
    return row


def timing(q, pid, slot, leg, with_stages, delay=0, probe=None):
    moves = activity.Moves(q, probe) if probe is not None else None
    if with_stages:
        _, si = stages.header(stages.snapshot(pid))
    frequency, pi = presents.header(presents.snapshot(pid))
    if moves is not None and moves.frequency != frequency:
        raise ValueError("Unexpected activity clock")
    begin = presents.ticks()
    row = motion(moves or q, slot, leg=leg, delay=delay)
    end = presents.ticks()
    data = presents.snapshot(pid)
    if with_stages:
        trace = stages.summarize(stages.snapshot(pid), si, begin, end, data, pi, 500)
        if trace["version"] != 3:
            raise ValueError("Use version 3 stage instrumentation")
        streams = {"queue": trace["queue_us"], "encode": trace["stages_us"]["first_encode"]}
    else:
        freq, _, calls = presents.checked_calls(data, pi, begin, end)
        streams = {"queue": [((a - begin) * 1000000 + freq // 2) // freq for a, _, _ in calls]}
    nominal = round(1e6 * (delay + 2 * leg))
    for prefix, stamps in streams.items():
        row[prefix + "_count"] = len(stamps)
        for label, at in (("peak", row["peak_us"]), ("nominal", nominal)):
            a, dt = crossing(stamps, at)
            row[f"{prefix}_{label}_start_us"] = a
            row[f"{prefix}_{label}_gap_us"] = dt
        gaps = [(b-a, a) for a, b in zip(stamps, stamps[1:]) if nominal - 200000 <= a <= nominal + 160000]
        if not gaps:
            raise ValueError("Trace missing the return")
        row[prefix + "_worst_us"], row[prefix + "_start_us"] = max(gaps)
    if moves is not None:
        if len(moves.samples) != row["sent"]:
            raise ValueError("Incomplete move samples")
        row.update(window_activity(moves, begin, nominal))
    return row


def shift(reference, sample):
    """Estimate signed displacement of lower-list edges on an eight-pixel grid."""
    w, h = reference.size
    if sample[:2] != (w, h):
        raise ValueError("Phone dimensions changed")
    cols, rows = (w + 7) // 8, (h + 7) // 8
    points = [(i, j, k) for i, j, k in reference.edges
              if rows * .42 <= i // cols < rows * .74]
    if len(points) < 50:
        raise ValueError("Insufficient central list detail")
    channels = sample[2]
    pairs = tuple(zip(reference.channels, channels))
    def score(delta):
        offset = delta * cols
        return sum(channels[k][j+offset] - channels[k][i+offset] >= 32 and
                   all(abs(a[i] - b[i+offset]) <= 36 for a, b in pairs)
                   for i, j, k in points)
    hits, dy = max((score(dy), dy) for dy in range(-rows//5, rows//5 + 1))
    return dict(shift_px=dy * 8, match=round(hits / len(points), 4))


def order(repeats, turns=TURNS):
    for i in range(repeats):
        # Rotate trials and reverse each pair to balance warm-up and elapsed time.
        k = i // 2 % len(turns)
        sequence = turns[k:] + turns[:k]
        block = [(pos, t) for pos in ("top", "inset") for t in sequence]
        for pos, t in (reversed(block) if i % 2 else block):
            yield i + 1, pos, t


def run(args):
    state = measure.session(args.vm)
    pid = int(state["Pid"])
    for file, digest in measure.PINS.items():
        measure.module(Path(file).stem, args.checkout / file, digest)
    bench = sys.modules["bench"]
    rpc = bench.vphoned.rpc
    socket.setdefaulttimeout(60)
    q = measure.checked_qmp(bench.Qmp, int(state["Qmp"]))
    try:
        ready = rpc("setup.status")
        if not ready.get("data_migration_done") or (ready.get("pending") and not ready.get("setup_done")):
            raise RuntimeError("Finish phone setup first")
        if not args.hold:
            if args.stages:
                stages.header(stages.snapshot(pid))
            presents.header(presents.snapshot(pid))
        if measure.session(args.vm) != state:
            raise RuntimeError("Test phone changed")
        rpc("screen.unlock", {})
        time.sleep(2)
        if not rpc("apps.launch", {"bundle_id": measure.BUNDLES[0]}).get("frontmost_verified"):
            raise RuntimeError("Cannot confirm Settings")
        time.sleep(6)
        measure.position_list(q, "top")
        motion(q, HZ)
        time.sleep(1)
        if args.activity and measure.session(args.vm) != state:
            raise RuntimeError("Test phone changed")
        with (Probe(pid, q) if args.activity else nullcontext()) as probe, \
                tempfile.TemporaryDirectory(dir=args.out.parent) as folder, \
                args.out.open("x", newline="", encoding="ascii") as stream:
            name = (Path(folder).resolve() / "sample.ppm").as_posix()
            def sample():
                return bench.screen_sample(q, name)
            writer = None
            sweeps = DELAYS if args.delay else [(slot, 0) for slot in (DISTANCES if args.distance else TURNS)]
            for i, pos, (slot, lead) in order(args.repeats, sweeps):
                leg = slot / (2 * HZ) if args.distance or args.delay else .5
                delay = lead / HZ
                measure.position_list(q, pos)
                if args.hold:
                    reference = Pattern(sample())
                    row = shift(reference, motion(q, slot, sample, leg=leg, delay=delay))
                else:
                    row = timing(q, pid, slot, leg, args.stages, delay, probe)
                if args.delay:
                    row = dict(lead_ms=round(1000 * delay), **row)
                values = dict(trial=i, position=pos, turn_ms=round(1000 * (slot + lead) / HZ), **row)
                if writer is None:
                    writer = csv.DictWriter(stream, fieldnames=list(values))
                    writer.writeheader()
                writer.writerow(values)
                stream.flush()
                print(i, pos, slot, lead, row.get("queue_worst_us", row.get("shift_px")), flush=True)
                time.sleep(.65)
        if measure.session(args.vm) != state:
            raise RuntimeError("Test phone changed")
    finally:
        q.f.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vm", type=Path, required=True)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--stages", action="store_true", help="Add developer version 3 first encodes")
    parser.add_argument("--activity", action="store_true", help="Measure app CPU cycles and move acknowledgements around the nominal return")
    sweep = parser.add_mutually_exclusive_group()
    sweep.add_argument("--delay", action="store_true", help="Delay a short sweep to match a longer return time")
    sweep.add_argument("--distance", action="store_true", help="Change first leg distance, keep endpoint")
    parser.add_argument("--hold", action="store_true", help="Measure positions instead of timing")
    parser.add_argument("--repeats", type=int, default=4, choices=range(1, 13))
    args = parser.parse_args()
    if args.activity and args.hold:
        parser.error("--activity requires a timed sweep without --hold")
    if args.out.exists() or args.out.suffix.lower() != ".csv":
        parser.error("Choose a new CSV path")
    run(args)
