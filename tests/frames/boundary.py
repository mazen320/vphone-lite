"""Separate the first change of swipe direction from reaching a list boundary."""
import argparse
from bisect import bisect_right
from contextlib import nullcontext
import csv
import json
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
import translation
import traffic
import wakes
from phases import Probe
from tap import Pattern

# The return peaks are on the 75 Hz grid. The first leg is fixed for TURNS.
TURNS = (69, 75, 81)
DISTANCES = (51, 63, 75)
DELAYS = ((51, 0), (51, 12), (63, 0))
HZ = 75
# Same 36-slot outward leg. Return from .27 to .75 in 18, 36 or 72 slots.
SPEEDS = (54, 72, 108)


def height(t, turn, leg=.5, speed=False):
    if t < leg:
        return .75 - t
    if speed:
        if t < turn:
            return .75 - leg * (turn - t) / (turn - leg)
        return .75 - (t - turn)
    return .75 + turn - 2 * leg - abs(t - turn)


def motion(q, slot, sample=None, now=time.perf_counter, sleep=time.sleep, leg=.5, delay=0, speed=False):
    """Follow the same trajectory until the chosen return. Optional separate hold."""
    turn = slot / HZ
    end = turn if sample else (turn if speed else 2 * leg) + .44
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
            y = height(elapsed, turn, leg, speed)
            if elapsed > leg and (peak is None or y > peak[0]):
                peak = (y, elapsed)
            q.touch(.5, y)
            sent += 1
        if sample:
            y = height(turn, turn, leg, speed)
            q.touch(.5, y)
            sleep(.35)
            return sample()
        if not peak:
            raise ValueError("No return moves")
        result = dict(target_us=round((delay + turn) * 1e6), peak_us=round((delay + peak[1]) * 1e6),
                    peak_y=round(peak[0], 5), sent=sent, skipped=round(end * HZ) - sent)
        if speed:
            result["return_screens_per_s"] = round(leg / (turn - leg), 3)
        return result
    finally:
        q.touch(.5, y, False)


class TranslationMoves:
    """Read the developer counters after each move, outside the input acknowledgement."""

    def __init__(self, q, probe):
        self.q = q
        self.view = probe.translator
        self.cpus = len(probe.threads)
        self.samples = []
        # Earlier VLT1 builds never populated barrier counters. Require at
        # least one real barrier on an application CPU since the phone booted.
        if not any(r[2] for r in translation.snapshot(self.view, self.cpus)[:-1]):
            raise ValueError("No TLB barriers recorded since boot. Check the developer build and barrier mode.")

    def touch(self, x, y, *button):
        result = self.q.touch(x, y, *button)
        if not button:
            start = presents.ticks()
            values = translation.snapshot(self.view, self.cpus)
            self.samples.append((start, presents.ticks(), values))
        return result


def translation_windows(samples, begin, frequency, reference, gap, length):
    """Bracket fixed windows and the actual worst queue interval with complete reads."""
    def us(t):
        return ((t - begin) * 1000000 + frequency // 2) // frequency

    last = begin
    for a, b, _ in samples:
        if not last <= a <= b:
            raise ValueError("Nonmonotonic translation snapshot")
        last = b
    row = {}
    for name, start, stop in (("prior", reference - 200000, reference - 80000),
                              ("return", reference - 80000, reference + 40000),
                              ("worst", gap, gap + length)):
        # The presentation timestamps are rounded to microseconds. Keep even
        # the last counter before and the first counter after strictly outside.
        left = next((s for s in reversed(samples) if us(s[1]) < start), None)
        right = next((s for s in samples if us(s[0]) > stop), None)
        if left is None or right is None:
            raise ValueError("Translation snapshots do not bracket the window")
        stats = translation.interval(left[2], right[2], frequency)
        row[name + "_read_start_us"] = us(left[0])
        row[name + "_read_end_us"] = us(right[1])
        row.update({name + "_" + k: v for k, v in stats.items()})
    row["max_snapshot_us"] = max(us(b) - us(a) for a, b, _ in samples)
    return row


def wake_windows(events, begin, frequency, n, reference, gap, length):
    """Measure completed waits in two fixed windows and the observed presentation gap."""
    def ticks(us):
        return begin + (us * frequency + 999999) // 1000000

    row = {}
    for name, start, stop in (("prior", reference - 200000, reference - 80000),
                              ("return", reference - 80000, reference + 40000),
                              ("worst", gap, gap + length)):
        stats = wakes.summarize(events, ticks(start), ticks(stop), frequency, n)
        row.update({name + "_wake_" + k: v for k, v in stats.items()})
    return row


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


def timing(q, pid, slot, leg, with_stages, delay=0, probe=None, capture=None, speed=False,
           stores=False, irq=False, translations=False, execution=None, wake_probe=None):
    moves = activity.Moves(q, probe) if probe is not None else None
    counters = TranslationMoves(moves, probe) if translations else None
    if with_stages:
        _, si = stages.header(stages.snapshot(pid))
    if stores:
        _, mi = stages.header(stages.snapshot(pid, stores=True))
    if irq:
        _, ii = stages.header(stages.snapshot(pid, irq=True))
    frequency, pi = presents.header(presents.snapshot(pid))
    if moves is not None and moves.frequency != frequency:
        raise ValueError("Unexpected activity clock")
    if wake_probe is not None:
        # The SEP is last. Read the application CPUs only.
        first = wakes.snapshot(wake_probe, len(probe.threads) - 1)
    with execution.during_trial() if execution is not None else nullcontext():
        begin = presents.ticks()
        row = motion(counters or moves or q, slot, leg=leg, delay=delay, speed=speed)
        end = presents.ticks()
    data = presents.snapshot(pid)
    if wake_probe is not None:
        events = wakes.read(wake_probe, first)
    if with_stages:
        trace = stages.summarize(stages.snapshot(pid, si), si, begin, end, data, pi, 500)
        if capture is not None:
            if trace["version"] != 4:
                raise ValueError("Use version 4 to measure FIFO activity")
            # The regular 500 ms turn grid in stages.summarize doesn't describe
            # these custom gestures. Use the actual scheduled return in the trial.
            capture.update({k: trace[k] for k in ("version", "queue_us", "stages_us", "fifo_us")})
            if stores:
                from stores import decode
                capture["stores_us"] = decode(stages.snapshot(pid, mi, stores=True), mi,
                                              frequency, begin, end)
            if irq:
                from irq import decode as decode_irq
                capture["irq_us"] = decode_irq(stages.snapshot(pid, ii, irq=True), ii,
                                                frequency, begin, end)
        elif trace["version"] not in (3, 4):
            raise ValueError("Use version 3 or 4 stage instrumentation")
        streams = {"queue": trace["queue_us"], "encode": trace["stages_us"]["first_encode"]}
    else:
        freq, _, calls = presents.checked_calls(data, pi, begin, end)
        streams = {"queue": [((a - begin) * 1000000 + freq // 2) // freq for a, _, _ in calls]}
    nominal = round(1e6 * (delay + (slot / HZ if speed else 2 * leg)))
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
    if execution is not None:
        row.update(execution.windows(begin, frequency, nominal,
                                     row["queue_start_us"], row["queue_worst_us"]))
    if wake_probe is not None:
        row.update(wake_windows(events, begin, frequency, len(first), nominal,
                                row["queue_start_us"], row["queue_worst_us"]))
    if counters is not None:
        if len(counters.samples) != row["sent"]:
            raise ValueError("Incomplete translation samples")
        row.update(translation_windows(counters.samples, begin, frequency, nominal,
                                       row["queue_start_us"], row["queue_worst_us"]))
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


def wake(rpc):
    """After a lock screen transition, require a second stable observation."""
    measure.confirm_wake(rpc, time.sleep, settle=2)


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
                head = stages.snapshot(pid)
                freq, _ = stages.header(head)
                if args.fifo and stages.HEADER.unpack_from(head)[1] != 4:
                    raise RuntimeError("Use version 4 to measure FIFO activity")
                if args.stores:
                    header = stages.snapshot(pid, stores=True)
                    if stages.header(header)[0] != freq or stages.HEADER.unpack_from(header)[1] != 1:
                        raise RuntimeError("Expected matching graphics store and FIFO clocks")
                if args.irq:
                    header = stages.snapshot(pid, irq=True)
                    if stages.header(header)[0] != freq or stages.HEADER.unpack_from(header)[1] != 1:
                        raise RuntimeError("Expected matching interrupt and FIFO clocks")
            presents.header(presents.snapshot(pid))
        if measure.session(args.vm) != state:
            raise RuntimeError("Test phone changed")
        wake(rpc)
        if not rpc("apps.launch", {"bundle_id": measure.BUNDLES[0]}).get("frontmost_verified"):
            raise RuntimeError("Cannot confirm Settings")
        time.sleep(6)
        measure.position_list(q, "top")
        motion(q, HZ)
        time.sleep(1)
        if args.activity and measure.session(args.vm) != state:
            raise RuntimeError("Test phone changed")
        with (Probe(pid, q, translations=args.translations) if args.activity else nullcontext()) as probe, \
                (traffic.profile(args.vm, state, q, args.checkout, probe, execution=True)
                 if args.execution else nullcontext()) as execution, \
                tempfile.TemporaryDirectory(dir=args.out.parent) as folder, \
                (args.fifo.open("x", encoding="ascii") if args.fifo else nullcontext()) as log, \
                args.out.open("x", newline="", encoding="ascii") as stream:
            name = (Path(folder).resolve() / "sample.ppm").as_posix()
            def sample():
                return bench.screen_sample(q, name)
            wake_probe = None
            if args.wakes:
                wake_probe = probe.enter_context(wakes.mapping(pid, probe.frequency))
                if not any(wakes.snapshot(wake_probe, len(probe.threads) - 1)):
                    raise RuntimeError("No application CPU waits since boot. Check the wake probe.")
            writer = None
            slots = SPEEDS if args.speed else DISTANCES if args.distance else TURNS
            sweeps = DELAYS if args.delay else [(slot, 0) for slot in slots]
            for i, pos, (slot, lead) in order(args.repeats, sweeps):
                leg = slot / (2 * HZ) if args.distance or args.delay else .48 if args.speed else .5
                delay = lead / HZ
                measure.position_list(q, pos)
                capture = None
                if log is not None:
                    capture = {}
                    before = measure.storage_counts(q)
                if args.hold:
                    reference = Pattern(sample())
                    row = shift(reference, motion(q, slot, sample, leg=leg, delay=delay, speed=args.speed))
                else:
                    row = timing(q, pid, slot, leg, args.stages, delay, probe, capture, args.speed,
                                 args.stores, args.irq, args.translations, execution, wake_probe)
                if args.delay:
                    row = dict(lead_ms=round(1000 * delay), **row)
                values = dict(trial=i, position=pos, turn_ms=round(1000 * (slot + lead) / HZ), **row)
                if log is not None:
                    # Bracket the sweep and settling period, never query disk counters mid-gesture.
                    time.sleep(.65)
                    io = measure.storage_delta(before, measure.storage_counts(q))
                    print(json.dumps(dict(trial=values, trace=capture, io=io), separators=(",", ":")),
                          file=log, flush=True)
                if writer is None:
                    writer = csv.DictWriter(stream, fieldnames=list(values))
                    writer.writeheader()
                writer.writerow(values)
                stream.flush()
                print(i, pos, slot, lead, row.get("queue_worst_us", row.get("shift_px")), flush=True)
                if log is None:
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
    parser.add_argument("--stages", action="store_true", help="Add developer version 3 or 4 first encodes")
    parser.add_argument("--fifo", type=Path, help="Write private v4 FIFO timelines and block counters to new JSONL")
    parser.add_argument("--activity", action="store_true", help="Measure app CPU cycles and move acknowledgements around the nominal return")
    parser.add_argument("--execution", action="store_true",
                        help="Sample the packaged Lite CPU threads during the swipe (adds overhead)")
    parser.add_argument("--wakes", action="store_true",
                        help="Measure idle CPU wake delays with the developer probe")
    parser.add_argument("--translations", action="store_true",
                        help="Add completed translation and TLB barrier times to --activity")
    parser.add_argument("--stores", action="store_true", help="Include the optional graphics MMIO timing probe")
    parser.add_argument("--irq", action="store_true", help="Also capture virtual timer and graphics interrupts")
    sweep = parser.add_mutually_exclusive_group()
    sweep.add_argument("--delay", action="store_true", help="Delay a short sweep to match a longer return time")
    sweep.add_argument("--speed", action="store_true", help="Use a 48% outward swipe with three return speeds")
    sweep.add_argument("--distance", action="store_true", help="Change first leg distance, keep endpoint")
    parser.add_argument("--hold", action="store_true", help="Measure positions instead of timing")
    parser.add_argument("--repeats", type=int, default=4, choices=range(1, 13))
    args = parser.parse_args()
    if args.irq and not args.stores:
        parser.error("--irq requires --stores")
    if args.stores and not args.fifo:
        parser.error("--stores requires --fifo")
    if args.fifo:
        if args.hold or args.fifo.exists() or args.fifo.suffix.lower() != ".jsonl":
            parser.error("Use --fifo with a timed sweep and a new .jsonl file")
        args.stages = True
    if args.execution and (args.stages or args.translations or args.wakes):
        parser.error("Use --execution on the packaged Lite engine without developer probes")
    if args.translations or args.execution or args.wakes:
        args.activity = True
    if args.activity and args.hold:
        parser.error("--activity requires a timed sweep without --hold")
    if args.out.exists() or args.out.suffix.lower() != ".csv":
        parser.error("Choose a new CSV path")
    run(args)
