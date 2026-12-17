"""Compare private --hid drag timings with QEMU touchrep delivery during long gaps."""
import argparse
import csv
import sys
from bisect import bisect_left
import json
import math
from pathlib import Path
import re

LINE = re.compile(rb"touchrep (\d+) btn (\d+) x (\d+) y (\d+)")
STATS = re.compile(
    rb"reims-vgpu stats: port \d+: guest \d+\.\d+/s, max gap \d+\.\d+ ms; "
    rb"window \d+\.\d+/s, max gap \d+\.\d+ ms; "
    rb"window GPU \d+\.\d+ ms avg, \d+\.\d+ ms max\r?\n\Z"
)
MODES = ("original", "large_l3", "per_core", "small_l3", "vcpu_l3")


def check(valid):
    if not valid:
        raise ValueError("Incomplete, ambiguous or mismatched HID capture")


def reports(source):
    """Discard unrelated stderr lines. Only keep the parsed numbers in memory."""
    rows = []
    lines = iter(source)
    for line in lines:
        if b"touchrep" not in line:
            continue
        # The graphics logger can insert one complete statistics record in
        # the middle of a touch report. Keep every byte of both fragments.
        split = STATS.search(line)
        if split and line.startswith(b"touchrep"):
            suffix = next(lines, b"")
            check(suffix.endswith(b"\n"))
            line = line[:split.start()] + suffix
        match = LINE.fullmatch(line.strip())
        check(match and line.endswith(b"\n"))
        event = tuple(map(int, match.groups()))
        check(not rows or event[0] > rows[-1][0])
        rows.append(event)
    return rows


def longest(times, start, end):
    # Clip the first and last silences to the observation window.
    points = [start, *times, end]
    return max(b - a for a, b in zip(points, points[1:]))


def drag(scroll, events, seconds, leg):
    hid, frames = scroll["hid"], scroll["presents"]
    begin, end, release = hid["begin_ns"], hid["end_ns"], hid["release_us"]
    check(all(type(x) is int for x in (begin, end, release)) and 0 < begin < end)
    check(seconds * 1_000_000 - 1000 <= release <= (end - begin) // 1000 + 1)
    moves = hid["moves_us"]
    check(type(scroll["input_events"]) is type(scroll["skipped_targets"]) is int and
          0 < len(moves) == scroll["input_events"] and
          len(moves) + scroll["skipped_targets"] == 75 * seconds and scroll["skipped_targets"] >= 0)
    last = 0
    for a, b in moves:
        check(type(a) is type(b) is int and last <= a <= b <= release)
        last = b

    # bench.touch sends the initial position with no button, then presses.
    # On release it sends the last position once more before lifting.
    margin = min(250000, leg // 2)
    i = bisect_left(events, (begin,))
    j = bisect_left(events, (end + margin * 1000,))
    samples = [((t - begin + 500) // 1000, button, x, y) for t, button, x, y in events[i:j]]
    check(len(samples) >= 3 and samples[0][1:] == (0, 16383, 24575))
    check(samples[1][0] <= margin and samples[-1][1] == 0 and samples[-1][0] >= release - 1)
    check(samples[-1][3] == samples[-2][3])
    check(all(x == 16383 and 8191 <= y <= 24575 for _, _, x, y in samples))
    check(all(b == 1 for _, b, _, _ in samples[1:-1]))
    held = [(t, y) for t, _, _, y in samples[1:-1] if t < release]
    check(1 <= len(held) <= len(moves) + 1)
    # A new Y is evidence of motion in the USB reports, not that iOS drew it.
    changes = [(t, y - prev) for (_, prev), (t, y) in zip(held, held[1:]) if y != prev]
    sends = [a for a, _ in moves]
    replies = [b for _, b in moves]
    polls = [t for t, _ in held]
    check(all(sent <= poll + 1 for sent, poll in zip(sends, polls[1:])))
    gaps = []
    previous = 0
    for start_ms, duration_ms in frames["gaps_ms"]:
        check(all(type(v) in (int, float) and math.isfinite(v) for v in (start_ms, duration_ms)))
        start, duration = round(start_ms * 1000), round(duration_ms * 1000)
        stop = start + duration
        check(start >= 0 and start >= previous - 1 and duration >= 50000
              and stop <= (end - begin) // 1000 + 2)
        previous = stop
        item = dict(start_us=start, duration_us=duration,
                    turns=list(range(start // leg + 1, min(stop, seconds * 1_000_000 - 1) // leg + 1)),
                    edge=start < polls[0] or stop > release)
        if not item["edge"]:
            sent = sends[bisect_left(sends, start):bisect_left(sends, stop)]
            taken = polls[bisect_left(polls, start):bisect_left(polls, stop)]
            motion = changes[bisect_left(changes, (start,)):bisect_left(changes, (stop,))]
            item.update(moves=len(sent), replies=bisect_left(replies, stop) - bisect_left(replies, start),
                        held_reports=len(taken), y_increases=sum(d > 0 for _, d in motion),
                        y_decreases=sum(d < 0 for _, d in motion),
                        send_silence_us=longest(sent, start, stop),
                        hid_silence_us=longest(taken, start, stop))
        gaps.append(item)
    check(type(frames["at_least_50ms"]) is int and len(gaps) == frames["at_least_50ms"])
    return dict(moves=len(moves), skipped=scroll["skipped_targets"], held_reports=len(held),
                position_changes=len(changes), max_send_silence_us=longest(sends, 0, release),
                max_hid_silence_us=longest(polls, 0, release), gaps=gaps)


def analyze(doc, source):
    seconds, leg_ms = doc["seconds"], doc["leg_ms"]
    check(doc["clocked"] is True and type(seconds) is int and seconds >= 6
          and type(leg_ms) is int and 100 <= leg_ms <= 4000 and doc["position"] in ("top", "inset"))
    check(isinstance(doc["order"], str) and len(doc["rows"]) == len(doc["order"]) > 0)
    events = reports(source)
    rounds = []
    end = 0
    for i, (arm, row) in enumerate(zip(doc["order"], doc["rows"]), 1):
        check(arm in "01234" and row["mode"] == MODES[int(arm)])
        scroll = row["scroll"]
        check(scroll["hid"]["begin_ns"] > end)
        end = scroll["hid"]["end_ns"]
        rounds.append(dict(round=i, scheduling=row["mode"], **drag(scroll, events, seconds, leg_ms * 1000)))
    return dict(position=doc["position"], leg_ms=leg_ms, seconds=seconds, rounds=rounds)


def export_gaps(result, stream):
    fields = ("start_us duration_us moves replies held_reports y_increases y_decreases "
              "send_silence_us hid_silence_us").split()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(["position", "round", "scheduling", *fields, "turns", "edge"])
    for row in result["rounds"]:
        for gap in row["gaps"]:
            writer.writerow([result["position"], row["round"], row["scheduling"],
                             *(gap.get(k) for k in fields), " ".join(map(str, gap["turns"])),
                             int(gap["edge"])])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--csv", action="store_true", help="Export relative timings per long gap")
    p.add_argument("report", type=Path)
    p.add_argument("trace", type=Path)
    args = p.parse_args()
    try:
        doc = json.loads(args.report.read_text(encoding="utf-8-sig"))
        with args.trace.open("rb") as source:
            result = analyze(doc, source)
        if args.csv:
            export_gaps(result, sys.stdout)
        else:
            print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError):
        p.error("Invalid capture. Use --clocked --frames --hid and its matching VPHONE_TOUCH_TRACE=1 log.")


if __name__ == "__main__":
    main()
