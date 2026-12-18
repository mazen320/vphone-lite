"""Export relative timings from private boundary.py --fifo JSONL traces."""
import argparse
from bisect import bisect_left
import csv
import json
from pathlib import Path
import sys

# Numeric IDs from the version 4 renderer. Only these events include a FIFO slot.
COMMAND, DEPENDENCIES, ENQUEUED = 10, 11, 12
KICK, NOTIFY, EMPTY, RESUME, EXECUTE, EXECUTED, OTHER, DISPATCHED = range(15, 23)
CODES = frozenset((COMMAND, DEPENDENCIES, ENQUEUED, *range(KICK, DISPATCHED+1)))
FIELDS = ("trial position turn_ms lead_ms return_screens_per_s sent skipped "
          "start_us duration_us encode_worst_us quiet_us first_kick_us "
          "first_execute_us display_reads first_read_us waiting_from_us "
          "wake_request_us to_notify_us to_resume_us to_read_us dependencies_us "
          "rd_operations wr_operations flush_operations io_total_us").split()


def natural(value):
    if type(value) is not int or value < 0:
        raise ValueError("Expected a nonnegative counter")
    return value


def reader(events, start, stop):
    """Match only an adjacent sequence on the single observed display channel."""
    slots = {slot for _, code, slot in events if code == COMMAND}
    if len(slots) != 1:
        raise ValueError("Expected exactly one display FIFO")
    lane = [(t, code) for t, code, slot in events if slot in slots]
    reads = [i for i, (t, code) in enumerate(lane) if code == COMMAND and start <= t < stop]
    out = dict(display_reads=len(reads))
    if not reads:
        return out
    i = reads[0]
    at = lane[i][0]
    out["first_read_us"] = at - start
    # A second command may already be in the ring. Don't assign it to a kick.
    prev = lane[max(0, i-4):i]
    if [code for _, code in prev] == [EMPTY, KICK, NOTIFY, RESUME]:
        empty, kick, notify, resume = (t for t, _ in prev)
        out.update(waiting_from_us=empty-start, wake_request_us=kick-start,
                   to_notify_us=notify-kick, to_resume_us=resume-notify, to_read_us=at-resume)
    # Another kick may arrive during a dependency wait. Never match through it.
    if i+1 < len(lane):
        t, code = lane[i+1]
        if code == DEPENDENCIES and t < stop:
            out["dependencies_us"] = t - at
    return out


def summarize(data):
    trial, trace = data["trial"], data["trace"]
    if trace["version"] != 4 or trial["position"] not in ("top", "inset"):
        raise ValueError("Expected v4 Settings trial")
    speed = trial.get("return_screens_per_s")
    if speed is not None and (type(speed) not in (float, int) or speed not in (.5, 1, 2)):
        raise ValueError("Unexpected speed")
    row = {name: natural(trial[name]) for name in ("trial", "turn_ms", "sent", "skipped", "encode_worst_us")}
    row.update(position=trial["position"], lead_ms=natural(trial.get("lead_ms", 0)),
               return_screens_per_s=speed)
    start = natural(trial["queue_start_us"])
    length = natural(trial["queue_worst_us"])
    stop = start + length
    calls = [natural(t) for t in trace["queue_us"]]
    if any(x >= y for x, y in zip(calls, calls[1:])) or len(calls) != trial["queue_count"]:
        raise ValueError("Invalid presentation timestamps")
    i = bisect_left(calls, start)
    if not length or calls[i:i+2] != [start, stop]:
        raise ValueError("Missing presentation interval")
    events = trace["fifo_us"]
    last = 0
    inside = []
    for t, code, slot in events:
        if (natural(t) < last or natural(slot) >= 64 or
                natural(code) not in CODES):
            raise ValueError("Invalid FIFO timeline")
        last = t
        if start <= t < stop:
            inside.append(t)
            if code in (KICK, EXECUTE):
                row.setdefault("first_kick_us" if code == KICK else "first_execute_us", t-start)
    # Clip both ends of the longest interval without a recorded FIFO event.
    points = [start, *inside, stop]
    row.update(start_us=start, duration_us=length, quiet_us=max(b-a for a, b in zip(points, points[1:])))
    row.update(reader(events, start, stop))
    io = data["io"]
    if io is not None:
        ns = 0
        for kind in ("rd", "wr", "flush"):
            key = kind + "_operations"
            row[key] = natural(io[key])
            ns += natural(io[kind + "_total_time_ns"])
        row["io_total_us"] = (ns + 500) // 1000
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    with args.capture.open(encoding="ascii") as f:
        results = [summarize(json.loads(line)) for line in f]
    writer = csv.DictWriter(sys.stdout, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(results)


if __name__ == "__main__":
    main()
