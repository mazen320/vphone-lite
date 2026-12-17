"""Measure a dedicated, running local test phone. See README before use."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import socket
import statistics
import subprocess
import sys
import tempfile
import time

from topology import affinity

HERE = Path(__file__).resolve().parent
PINS = {
    "app/vphoned.py": "e2fa00a701b27804a5ecae6a02f443b6e3572d13db67e8450f82ef812626450b",
    "tools/bench.py": "3dc474d1de4a32b6cf91e2705dab20edc9335e8398ca414767f37359033d5ac0",
}
BUNDLES = ("com.apple.Preferences", "com.apple.mobilecal", "com.apple.mobilenotes")


def module(name, path, digest=None):
    if digest and hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() != digest:
        raise RuntimeError(f"Unexpected revision of {name}. Use the v0.5.50 checkout.")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def session(vm):
    running = Path(os.environ["APPDATA"]) / "vphone-windows" / "running.json"
    state = json.loads(running.read_text(encoding="utf-8-sig"))
    if not vm.samefile(state["VM"]) or not state.get("Started"):
        raise RuntimeError("The active phone is not the specified test phone.")
    # Check process identity, start time and both loopback ports before sending input.
    check = r"""
$ErrorActionPreference = 'Stop'
$p = Get-Process -Id ([int]$env:LITE_PID)
if ($p.ProcessName -ne 'qemu-system-aarch64' -or
    $p.StartTime.ToUniversalTime().ToString('o') -ne $env:LITE_STARTED) { exit 1 }
$ports = (Get-NetTCPConnection -State Listen -OwningProcess $p.Id).LocalPort
if ($ports -notcontains [int]$env:LITE_QMP -or $ports -notcontains [int]$env:LITE_VSOCK) { exit 1 }
"""
    extra = {"LITE_"+k.upper(): str(state[k]) for k in ("Pid", "Started", "Qmp", "Vsock")}
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", check],
                   env=dict(os.environ, **extra), check=True, timeout=25,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    os.environ["VPHONE_VSOCK_PORT"] = str(state["Vsock"])
    return state


def checked_qmp(base, port):
    # The upstream helper returns QMP errors as dictionaries. In particular,
    # a failed screendump must not leave us measuring the previous sample.
    class Checked(base):
        def cmd(self, name, **args):
            reply = super().cmd(name, **args)
            if "return" not in reply or "error" in reply:
                raise RuntimeError(f"QMP {name} failed")
            return reply
    return Checked(port)


def active_scroll(report, source, old, end):
    # The renderer carries its last frame timestamp across reporting periods.
    # The first frame after a static screen can close a multi-second idle gap.
    # Exclude that period, then keep every period, even a complete stall.
    for line in report.lines(source, old, end):
        match = report.STATS.search(line)
        if (match and int(match["port"]) == 0 and float(match["guest"]) > 0
                and (match["window"] is None or float(match["window"]) > 0)):
            return report.summarize(source, source.tell(), end)
    raise RuntimeError("No frame updates during the drag. Check the screen and enable frame stats.")


def scroll(bench, report, q, pid, log, duration):
    old = log.stat().st_size
    start = time.monotonic()
    cpu = bench.cpu_seconds(pid)
    q.touch(0.5, 0.75, True)
    i = 0
    try:
        while time.monotonic() - start < duration:
            phase = (i % 40) / 40
            y = 0.75 - 0.5 * phase if (i // 40) % 2 == 0 else 0.25 + 0.5 * phase
            q.touch(0.5, y)
            time.sleep(0.012)
            i += 1
    finally:
        q.touch(0.5, 0.5, False)
    elapsed = time.monotonic() - start
    cpu_used = bench.cpu_seconds(pid) - cpu
    with log.open("rb") as f:
        end = log.stat().st_size
        data = active_scroll(report, f, old, end)
    if not data["guest"] or data["guest"]["samples"] < duration // 2:
        raise RuntimeError("Missing frame samples. Use REIMS_VGPU_STATS=1 at launch.")
    data.update(input_events=i, cores=round(cpu_used/elapsed, 3))
    return data


def storage_counts(q):
    """Sum guest-facing block devices once. Never log names, paths or backing files."""
    devices = q.cmd("query-blockstats")["return"]
    if not devices:
        return None
    return {k: sum(d["stats"][k] for d in devices) for k in (
        "rd_bytes", "wr_bytes", "rd_operations", "wr_operations", "flush_operations",
        "rd_total_time_ns", "wr_total_time_ns", "flush_total_time_ns")}


def storage_delta(before, after):
    if not before or not after or any(after[k] < v for k, v in before.items()):
        return None
    return {k: after[k] - v for k, v in before.items()}


def run(bench, report, q, pid, tmp, options):
    rpc = bench.vphoned.rpc
    rpc("screen.unlock")
    log = options.vm / "qemu.err.log"
    launch = []
    for bundle in BUNDLES[:options.apps]:
        bench.home()
        # On first launch the app might not be running. Record any failure
        # so reopening a running app cannot look like a successful cold start.
        stop = bench.rpc("apps.terminate", {"bundle_id": bundle})
        time.sleep(2)
        counters = storage_counts(q)
        result = bench.launch(q, tmp, bundle, pid=pid)
        result["io"] = storage_delta(counters, storage_counts(q))
        result["terminate_error"] = isinstance(stop, dict) and "error" in stop
        launch.append(dict(app=bundle, **result))
        print(bundle, {k: v for k, v in result.items() if k != "io"}, flush=True)
    bench.home()
    rpc("apps.launch", {"bundle_id": BUNDLES[0]})
    time.sleep(7)
    before = bench.screen_sample(q, tmp)
    counters = storage_counts(q)
    frame = scroll(bench, report, q, pid, log, options.seconds)
    frame["io"] = storage_delta(counters, storage_counts(q))
    after = bench.screen_sample(q, tmp)
    frame["changed_fraction"] = round(bench.changed_fraction(before, after), 4)
    print("Scroll", frame["guest"], "host window", frame["window"], flush=True)
    return dict(launch=launch, scroll=frame)


def translation_stats(q):
    # info jit walks translated blocks. Only request it outside timed sections.
    text = q.cmd("human-monitor-command", **{"command-line": "info jit"}).get("return", "")
    size = re.search(r"^gen code size\s+([0-9]+)/([0-9]+)", text, re.M)
    count = re.search(r"^TB count\s+([0-9]+)", text, re.M)
    flushes = re.search(r"^TB flush count\s+([0-9]+)", text, re.M)
    if not (size and count and flushes):
        raise RuntimeError("Unable to read translation-buffer statistics")
    return dict(used_bytes=int(size[1]), capacity=int(size[2]), blocks=int(count[1]),
                flushes=int(flushes[1]))


def summary(rows):
    def med(vals):
        return round(statistics.median(vals), 3) if vals else None
    res = {}
    for mode in sorted({r["mode"] for r in rows}):
        group = [r for r in rows if r["mode"] == mode]
        launch = [v for r in group for v in r["launch"]]
        metrics = {"rounds": len(group), "launches": len(launch)}
        valid = [v for v in launch if not v.get("terminate_error")]
        metrics["terminate_errors"] = len(launch) - len(valid)
        metrics["scroll_events"] = med([r["scroll"]["input_events"] for r in group if "input_events" in r["scroll"]])
        metrics["scroll_cores"] = med([r["scroll"]["cores"] for r in group if "cores" in r["scroll"]])
        for k in ("appeared", "settled", "cpu_s"):
            values = [v[k] for v in valid if v[k] >= 0]
            metrics[k] = med(values)
            metrics[k+"_missing"] = len(launch) - len(values)
        metrics["apps"] = {}
        for bundle in sorted({v["app"] for v in launch if "app" in v}):
            observations = [v for v in valid if v.get("app") == bundle and v["appeared"] >= 0]
            metrics["apps"][bundle] = dict(appearances=len(observations),
                                            median_s=med([v["appeared"] for v in observations]))
        for side in ("guest", "window"):
            for name in ("mean_fps", "p95_interval_max_gap_ms", "lowest_fps"):
                metrics[side+"_"+name] = med([r["scroll"][side][name] for r in group
                                             if r["scroll"][side] and r["scroll"][side][name] is not None])
        res[mode] = metrics
    return res


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--checkout", required=True, type=Path)
    p.add_argument("--vm", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--settle", type=int, default=180)
    p.add_argument("--order", default="000", help="0 original scheduling, 1 larger L3 group")
    p.add_argument("--apps", type=int, choices=range(4), default=3)
    p.add_argument("--seconds", type=int, default=12)
    p.add_argument("--warmup", action="store_true",
                   help="Record a separate first round, excluded from the summary")
    p.add_argument("--jit", action="store_true",
                   help="Read QEMU translation cache counters before and after the experiment")
    opts = p.parse_args()
    if (not opts.order or set(opts.order) - set("01") or opts.seconds < 6 or opts.settle < 0
            or opts.out.suffix.lower() != ".json" or opts.out.exists()):
        p.error("Check --order, --seconds (6+), --settle and choose a new output JSON.")
    state = session(opts.vm)
    for file, digest in PINS.items():
        module(Path(file).stem, opts.checkout / file, digest)
    report = module("report", HERE.parent / "graphics" / "report.py")
    bench = sys.modules["bench"]
    socket.setdefaulttimeout(60)
    q = checked_qmp(bench.Qmp, int(state["Qmp"]))
    reply = q.cmd("query-status")
    if not reply.get("return", {}).get("running"):
        raise RuntimeError("The guest is not running.")
    ready = bench.vphoned.rpc("setup.status")
    if not ready.get("data_migration_done") or (ready.get("pending") and not ready.get("setup_done")):
        raise RuntimeError("Device setup has not finished.")
    pid = int(state["Pid"])
    rows = []
    print("Settling", opts.settle, "s", flush=True)
    time.sleep(opts.settle)
    if session(opts.vm) != state:
        raise RuntimeError("The phone session changed while settling.")
    start_jit = translation_stats(q) if opts.jit else None
    with tempfile.TemporaryDirectory(dir=opts.out.parent) as folder:
        tmp = (Path(folder).resolve() / "sample.ppm").as_posix()
        warmup = None
        if opts.warmup:
            print("Warm-up round", flush=True)
            with affinity(pid, opts.order[0] == "1"):
                warmup = run(bench, report, q, pid, tmp, opts)
        for arm in opts.order:
            print("Scheduling arm", arm, flush=True)
            with affinity(pid, arm == "1"):
                time.sleep(3)
                result = run(bench, report, q, pid, tmp, opts)
            rows.append(dict(mode="large_l3" if arm == "1" else "original", **result))
            data = dict(order=opts.order, seconds=opts.seconds, settle=opts.settle,
                        warmup=warmup, rows=rows, summary=summary(rows))
            opts.out.write_text(json.dumps(data, indent=2)+"\n", encoding="utf-8")
    if opts.jit:
        data["jit"] = dict(before=start_jit, after=translation_stats(q))
        opts.out.write_text(json.dumps(data, indent=2)+"\n", encoding="utf-8")
        print("Translation cache", data["jit"], flush=True)
    print(json.dumps(data["summary"], indent=2))


if __name__ == "__main__":
    main()
