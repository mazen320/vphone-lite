"""Compare paired, completed measure.py boots offline. Output aggregate timings only."""
import argparse
import json
import math
from pathlib import Path
from statistics import mean, median

from presents import boundary_stats
from topology import MODES, TAP_MODES

APPS = {"com.apple.Preferences": "Settings", "com.apple.mobilecal": "Calendar",
        "com.apple.mobilenotes": "Notes"}
ARMS = ("control", "candidate")
PLACEMENTS = TAP_MODES
MOVE_HZ = 75


def require(condition, message):
    if not condition:
        raise ValueError(message)


def count(value, minimum=0):
    require(type(value) is int and value >= minimum, "Expected a valid count")
    return value


def timing(value):
    require(type(value) in (int, float) and math.isfinite(value) and value >= 0,
            "Expected a finite nonnegative duration")
    return value


def workload(doc, placement="0"):
    """Check each round, including the optional warm-up, against one workload."""
    require(placement in PLACEMENTS, "Unknown comparison placement")
    mode = MODES[placement]
    rows, order = doc["rows"], doc["order"]
    require(isinstance(rows, list) and rows and order == placement * len(rows)
            and all(row["mode"] == mode for row in rows),
            f"Use a completed order containing only {placement} ({mode}) for every boot")
    require(doc["clocked"] is True, "Use --clocked with --frames")
    seconds = count(doc["seconds"], 6)
    leg = count(doc["leg_ms"], 100)
    position = doc["position"]
    require(leg <= 4000 and position in ("top", "inset", "resume"), "Invalid gesture")
    warmup = doc["warmup"]
    # measure.py runs warm-up under the first arm and normally omits its mode.
    require(warmup is None or (isinstance(warmup, dict) and warmup.get("mode", mode) == mode),
            "Warm-up placement differs")
    apps = [item["app"] for item in rows[0]["launch"]]
    require(apps == list(APPS)[:len(apps)], "Unexpected apps or app order")
    version = rows[0]["scroll"]["presents"]["layer_version"]
    require(type(version) is int and version in (1, 2), "Unknown timing layer")
    for row in rows + ([] if warmup is None else [warmup]):
        launches = row["launch"]
        require(isinstance(launches, list) and [item["app"] for item in launches] == apps,
                "App list changed between rounds")
        for item in launches:
            require(type(item["terminate_error"]) is bool, "Missing termination status")
            if item["appeared"] != -1:
                timing(item["appeared"])
        s = row["scroll"]
        require(count(s["input_events"], 1) + count(s["skipped_targets"]) == seconds * MOVE_HZ,
                "Incomplete gesture")
        p = s["presents"]
        require(count(p["layer_version"]) == version, "Timing layer changed between rounds")
        require(count(p["at_least_50ms"]) < count(p["calls"], 2), "Invalid gap count")
        require(timing(p["first_ms"]) + timing(p["tail_ms"]) <= seconds * 1000 + 1,
                "Boundary intervals exceed the drag duration")
        intervals = p["interval_ms"]
        require(timing(intervals["p95"]) <= timing(intervals["p99"]), "Invalid percentiles")
    spec = dict(rounds_per_boot=len(rows), warmup=warmup is not None, settle_s=count(doc["settle"]),
                apps=[APPS[key] for key in apps], position=position, leg_ms=leg, drag_s=seconds,
                move_hz=MOVE_HZ, layer_version=version)
    if placement != "0":
        spec["cpu_placement"] = mode
    return spec


def frames(boots, seconds):
    drags = [row["scroll"] for boot in boots for row in boot["rows"]]
    calls = [s["presents"] for s in drags]
    gaps = sum(p["at_least_50ms"] for p in calls)
    result = dict(drags=len(drags), calls=sum(p["calls"] for p in calls),
                  moves=sum(s["input_events"] for s in drags),
                  skipped_targets=sum(s["skipped_targets"] for s in drags),
                  gaps_50ms=gaps, gaps_per_drag_minute=round(gaps * 60 / (seconds * len(drags)), 3))
    for key in ("p95", "p99"):
        result[f"mean_drag_{key}_ms"] = round(mean(p["interval_ms"][key] for p in calls), 3)
    for key in ("first_ms", "tail_ms"):
        result[f"mean_{key}"] = round(mean(p[key] for p in calls), 3)
    result.update(boundary_stats(calls))
    return result


def appearances(boots, index):
    """Pool detected appearances for each arm. Pair only complete app/boot medians."""
    observed, boot_medians = [], []
    failed = undetected = 0
    for doc in boots:
        values = []
        for row in doc["rows"]:
            item = row["launch"][index]
            if item["terminate_error"]:
                failed += 1
            elif item["appeared"] < 0:
                undetected += 1
            else:
                values.append(item["appeared"])
        observed.extend(values)
        boot_medians.append(median(values) if len(values) == len(doc["rows"]) else None)
    return dict(attempts=len(observed) + failed + undetected, detected=len(observed),
                failed_terminations=failed, undetected=undetected,
                median_s=round(median(observed), 3) if observed else None), boot_medians


def paired(ratios, total):
    return dict(paired_samples=len(ratios), excluded=total - len(ratios),
                median_candidate_over_control=round(median(ratios), 6) if ratios else None)


def compare(pairs, placement="0"):
    require(pairs, "Supply at least one pair")
    spec = None
    arms = {arm: [] for arm in ARMS}
    for pair in pairs:
        require(len(pair) == 2, "Expected one control and one candidate")
        for arm, doc in zip(ARMS, pair):
            current = workload(doc, placement)
            require(spec is None or current == spec, "Workloads differ across boots")
            spec = current
            arms[arm].append(doc)
    apps, all_ratios = {}, []
    for index, app in enumerate(spec["apps"]):
        metrics, times = {}, {}
        for arm, boots in arms.items():
            metrics[arm], times[arm] = appearances(boots, index)
        ratios = [b / a for a, b in zip(times["control"], times["candidate"])
                  if a is not None and a > 0 and b is not None]
        metrics["paired"] = paired(ratios, len(pairs))
        apps[app] = metrics
        all_ratios.extend(ratios)
    return dict(boot_pairs=len(pairs), workload=spec, apps=apps,
                paired_app_boots=paired(all_ratios, len(pairs) * len(apps)),
                frames={arm: frames(boots, spec["drag_s"]) for arm, boots in arms.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--placement", choices=PLACEMENTS, default="0",
                        help="Require a single CPU placement across boots. 0 original (default), "
                             "1 large_l3, 4 vcpu_l3, 5 vcpu_one_smt")
    parser.add_argument("--pair", nargs=2, action="append", required=True, type=Path,
                        metavar=("CONTROL", "CANDIDATE"))
    args = parser.parse_args()
    seen, pairs = set(), []
    try:
        for pair in args.pair:
            docs = []
            for path in pair:
                path = path.resolve(strict=True)
                require(path not in seen, "Each boot report may be supplied only once")
                seen.add(path)
                docs.append(json.loads(path.read_text(encoding="utf-8-sig")))
            pairs.append(docs)
        print(json.dumps(compare(pairs, args.placement), indent=2, allow_nan=False))
    except (OSError, UnicodeError, json.JSONDecodeError):
        parser.error("Could not read a boot report as JSON")
    except (KeyError, TypeError, OverflowError, IndexError):
        parser.error("Incomplete or invalid measure.py report. Use --clocked and --frames.")
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
