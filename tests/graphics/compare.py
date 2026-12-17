"""Alternate fresh renderer processes and verify per-pass GPU readback checksums."""
import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile


def run(exe, fixture, cap, count, cache, metadata=256):
    env = dict(os.environ, M2V_KEPT_PIPELINES=str(cap), XDG_CACHE_HOME=cache)
    env.pop("VPHONE_CREATION_CACHE", None)
    if metadata == 1024:
        env["VPHONE_CREATION_CACHE"] = "1024"
    result = subprocess.run(
        [exe, fixture, str(count)], env=env, capture_output=True, text=True, timeout=120
    )
    if result.returncode:
        raise RuntimeError(f"Renderer exited {result.returncode}. Run it directly for diagnostics.")
    rows = []
    for line in result.stdout.splitlines():
        size, states, index, us, made, reused, driver, reads, digest = line.split(",")
        if (int(size), int(states), int(index)) != (cap, count, len(rows)):
            raise ValueError("unexpected renderer result")
        rows.append({
            "pass": int(index), "us": int(us), "made": int(made), "reused": int(reused),
            "render_pipeline_create_nanos": int(driver), "shader_cache_read_nanos": int(reads),
            "checksum": digest,
        })
    if len(rows) != 4:
        raise ValueError("expected one warm-up and three revisit passes")
    return rows


def compare(exe, fixture, count, pairs, cache, retained=None):
    records = []
    reference = None
    caps = (256, 1024) if retained else (256, 512)
    for pair in range(pairs):
        for cap in (caps if pair % 2 == 0 else reversed(caps)):
            rows = run(exe, fixture, retained or cap, count, cache, cap if retained else 256)
            digests = [row["checksum"] for row in rows]
            if reference is not None and digests != reference:
                raise ValueError(f"GPU readback mismatch, working set {count}, cap {cap}")
            reference = digests
            records.append({"pair": pair, "cap": cap, "passes": rows})

    summary = {}
    for cap in caps:
        warm = [run["passes"][1:] for run in records if run["cap"] == cap]
        medians = [statistics.median(row["us"] for row in trial) for trial in warm]
        summary[cap] = {
            "median_revisit_ms": statistics.median(medians) / 1000,
            "per_process_revisit_ms": [us / 1000 for us in medians],
            "median_made": statistics.median(r["made"] for trial in warm for r in trial),
            "median_reused": statistics.median(r["reused"] for trial in warm for r in trial),
            "median_shader_read_ms": statistics.median(
                r["shader_cache_read_nanos"] for trial in warm for r in trial
            ) / 1_000_000,
        }
    baseline = summary[256]["median_revisit_ms"]
    change = 100 * (summary[caps[1]]["median_revisit_ms"] / baseline - 1)
    return {
        "comparison": "metadata" if retained else "pipeline_retention",
        "fixed_retained": retained,
        "states": count, "caps": summary, "time_change_pct": round(change, 1),
        "readbacks_match": True, "records": records,
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("exe", type=Path, help="Compiled retention probe")
    cli.add_argument("fixture", type=Path, help="Assembled public runtime_examples.bc")
    cli.add_argument("--pairs", type=int, default=4, choices=(2, 4, 6, 8))
    cli.add_argument("--metadata", type=int, choices=(256, 512), metavar="RETAINED",
                     help="Compare metadata limits with 256 or 512 retained variants")
    cli.add_argument("--raw", action="store_true", help="Include all timings and readback digests")
    args = cli.parse_args()
    results = []
    with tempfile.TemporaryDirectory(prefix="vphone-lite-graphics-") as cache:
        for count in (128, 384, 640):
            item = compare(args.exe.resolve(), args.fixture.resolve(), count, args.pairs, cache, args.metadata)
            if not args.raw:
                del item["records"]
            results.append(item)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
