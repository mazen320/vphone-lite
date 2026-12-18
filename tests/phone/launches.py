"""Compare matched tap.py boots using only the reduced phases.py CSV."""
import argparse
import csv
from decimal import Decimal, InvalidOperation
from statistics import median

import topology

APPS = ("settings", "calendar", "notes")
MODES = tuple(topology.MODES[arm] for arm in topology.TAP_MODES)


def arms(rows):
    """Validate milestone order and keep misses even when no time was recorded."""
    groups, seen = {}, set()
    for row in rows:
        boot, dash, app = row["run"].rpartition("-")
        mode = row["scheduling"]
        if not boot or not dash or app not in APPS or mode not in MODES:
            raise ValueError("Expected BOOT-APP run labels and a known placement")
        key = boot, app
        index = int(row["round"])
        if row["phase"] == "change":
            if (key, index) in seen or index != 1 + len(groups.get(key, [])):
                raise ValueError("Repeated or missing launch")
            seen.add((key, index))
            groups.setdefault(key, []).append((mode, []))
        entries = groups.get(key)
        if not entries or index != len(entries) or mode != entries[-1][0]:
            raise ValueError("Inconsistent launch")
        times = entries[-1][1]
        phases = ("change", "content", "scroll" if app == "settings" else "button")
        if len(times) >= 3 or row["phase"] != phases[len(times)]:
            raise ValueError("Unexpected milestone order")
        value = row["from_press_s"]
        t = None if value == "" else Decimal(value)
        if t is not None and (not t.is_finite() or t <= 0 or
                              any(x is not None and x > t for x in times)):
            raise ValueError("Invalid cumulative time")
        if len(times) == 2 and times[1] is None and t is not None:
            raise ValueError("Action without content")
        times.append(t)
    result = {}
    for (boot, app), launches in groups.items():
        for mode, times in launches:
            if len(times) != 3:
                raise ValueError("Missing milestone row")
            result.setdefault((boot, mode, app), []).append(times)
    return result


def summarize(values):
    content = [x[1] for x in values if x[1] is not None]
    action = [x[2] for x in values if x[2] is not None]
    return (len(values), len(content), len(action),
            median(content) if content else None, max(content, default=None),
            median(action) if action else None)


def compare(data, pairs, placements):
    seen = set()
    ratios = []
    results = []
    for i, pair in enumerate(pairs, 1):
        for arm in zip(pair, placements):
            if arm in seen:
                raise ValueError("Repeated boot and placement")
            seen.add(arm)
        for app in APPS:
            keys = [(boot, mode, app) for boot, mode in zip(pair, placements)]
            if any(key not in data for key in keys):
                raise ValueError("Missing boot, placement or app")
            a, b = (summarize(data[key]) for key in keys)
            if a[0] != b[0]:
                raise ValueError("Unmatched attempt counts")
            ratio = None
            if a[0] == a[1] and b[0] == b[1]:
                ratio = b[3] / a[3]
                ratios.append(ratio)
            results.append((i, app, *a, *b, ratio))
    return results, ratios


def target_counts(results, percent):
    """Count app pairs reaching a time reduction with every first action verified."""
    hits = complete = 0
    for row in results:
        (_, _, attempts, content, actions, control, _, _,
         trials, matches, responses, candidate, _, _, _) = row
        if not (attempts == content == actions and trials == matches == responses):
            continue
        complete += 1
        if candidate * 100 <= control * (100 - percent):
            hits += 1
    return hits, complete


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv")
    parser.add_argument("--pair", nargs=2, metavar=("CONTROL", "CANDIDATE"),
                        action="append", required=True)
    parser.add_argument("--placement", choices=MODES, nargs=2, default=("original", "original"),
                        help="Control placement then candidate placement")
    parser.add_argument("--target-percent", type=int, metavar="N",
                        help="Count fully responsive app pairs with at least N%% less time to content")
    opts = parser.parse_args()
    if opts.target_percent is not None and not 1 <= opts.target_percent <= 99:
        parser.error("Use a whole percent from 1 through 99")
    try:
        with open(opts.csv, encoding="utf-8-sig", newline="") as file:
            data = arms(csv.DictReader(file))
        results, ratios = compare(data, opts.pair, opts.placement)
    except (KeyError, TypeError, InvalidOperation, ValueError, OSError, csv.Error) as exc:
        parser.error(f"Check the phases CSV and comparison arguments. {exc}")
    print("pair app | control then candidate (attempts content actions median_s worst_s action_s) | ratio")
    for row in results:
        print(*row[:-1], f"{row[-1]:.4f}" if row[-1] is not None else "excluded")
    print("Included", len(ratios), "of", len(results), "app pairs")
    if ratios:
        print(f"Median content time ratio {median(ratios):.4f}")
    if opts.target_percent is not None:
        hits, complete = target_counts(results, opts.target_percent)
        print(f"At least {opts.target_percent}% less time to content with every action confirmed "
              f"in {hits} of {len(results)} app pairs ({complete} fully responsive)")


if __name__ == "__main__":
    main()
