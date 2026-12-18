"""Measure a dedicated, running local test phone. See README before use."""
import argparse
from contextlib import ExitStack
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

from topology import MODES, trial_placement

HERE = Path(__file__).resolve().parent
PINS = {
    "app/vphoned.py": "e2fa00a701b27804a5ecae6a02f443b6e3572d13db67e8450f82ef812626450b",
    "tools/bench.py": "3dc474d1de4a32b6cf91e2705dab20edc9335e8398ca414767f37359033d5ac0",
}
BUNDLES = ("com.apple.Preferences", "com.apple.mobilecal", "com.apple.mobilenotes")
MOVE_HZ = 75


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


def position_list(q, position, sleep=time.sleep):
    # Touch the status bar to go back to the start of Settings. For the
    # interior test, move the list first and hold still to avoid a fling.
    if position == "resume":
        return
    try:
        q.touch(0.18, 0.028, True)
        sleep(0.12)
    finally:
        q.touch(0.18, 0.028, False)
    sleep(2)
    if position == "inset":
        y = 0.75
        try:
            q.touch(0.5, y, True)
            for step in range(1, 31):
                y = 0.75 - step / 75
                q.touch(0.5, y)
                sleep(0.02)
            sleep(0.4)
        finally:
            q.touch(0.5, y, False)
        sleep(1)


def drag(q, start, duration, clocked=False, now=time.monotonic, sleep=time.sleep, leg_ms=500):
    """Return move and skipped target counts. Press and release are separate."""
    sent = 0
    release_y = 0.75 if clocked else 0.5
    try:
        q.touch(0.5, 0.75, True)
        if not clocked:
            while now() - start < duration:
                phase = (sent % 40) / 40
                y = 0.75 - 0.5 * phase if (sent // 40) % 2 == 0 else 0.25 + 0.5 * phase
                q.touch(0.5, y)
                sleep(0.012)
                sent += 1
            return sent, 0

        # Target slots 0 through N-1. Slot N only ends the hold. Never replay
        # old positions after a slow QMP reply or an oversleep.
        targets = duration * MOVE_HZ
        slot = 0
        while True:
            t = now()
            deadline = start + slot / MOVE_HZ
            if t < deadline:
                sleep(deadline - t)
                continue
            if t >= start + duration:
                break
            elapsed = t - start
            slot = max(slot, int(elapsed * MOVE_HZ)) + 1
            # Subtracting a large monotonic start can round an exact slot down.
            if start + slot / MOVE_HZ <= t:
                slot += 1
            phase = (elapsed * 1000 / leg_ms) % 2
            release_y = 0.25 + 0.5 * abs(phase - 1.0)
            q.touch(0.5, release_y)
            sent += 1
        return sent, targets - sent
    finally:
        q.touch(0.5, release_y, False)


class HidMoves:
    """Private QPC anchors for matching QEMU touchrep lines after a test."""

    def __init__(self, q, ticks):
        self.q, self.ticks = q, ticks
        self.moves = []
        self.release = None

    def touch(self, x, y, *button):
        if button:
            if not button[0]:
                self.release = self.ticks()
            return self.q.touch(x, y, *button)
        start = self.ticks()
        result = self.q.touch(x, y)
        self.moves.append((start, self.ticks()))
        return result

    def report(self, begin, end, freq):
        def us(t):
            return ((t - begin) * 1_000_000 + freq // 2) // freq

        return dict(begin_ns=begin * 1_000_000_000 // freq, end_ns=end * 1_000_000_000 // freq,
                    release_us=us(self.release), moves_us=[[us(a), us(b)] for a, b in self.moves])


def scroll(bench, report, q, pid, log, duration, clocked=False, frames=False, leg_ms=500,
           trace_stages=False, activity_probe=None, hid=False):
    if frames:
        import presents
    if hid:
        q = HidMoves(q, presents.ticks)
    moves = None
    if activity_probe is not None:
        import activity
        moves = activity.Moves(q, activity_probe)
    if trace_stages:
        import stages
        _, first_stage = stages.header(stages.snapshot(pid))
    if frames:
        frequency, initial = presents.header(presents.snapshot(pid))
    old = log.stat().st_size
    start = time.monotonic()
    cpu = bench.cpu_seconds(pid)
    if clocked:
        start = time.monotonic()  # Do not charge CPU counter collection to the drag.
    if frames:
        begin = presents.ticks()
    sent, skipped = drag(moves or q, start, duration, clocked, leg_ms=leg_ms)
    if frames:
        finish = presents.ticks()
    elapsed = time.monotonic() - start
    cpu_used = bench.cpu_seconds(pid) - cpu
    with log.open("rb") as f:
        end = log.stat().st_size
        data = active_scroll(report, f, old, end)
    if not data["guest"] or data["guest"]["samples"] < duration // 2:
        raise RuntimeError("Missing frame samples. Use REIMS_VGPU_STATS=1 at launch.")
    data.update(input_events=sent, skipped_targets=skipped, cores=round(cpu_used/elapsed, 3))
    if frames:
        trace = presents.snapshot(pid)
        data["presents"] = presents.summarize(trace, initial, begin, finish, clocked, leg_ms)
        if hid:
            if frequency != presents.header(trace)[0]:
                raise RuntimeError("Frame clock changed during drag")
            data["hid"] = q.report(begin, finish, frequency)
        if trace_stages:
            data["pipeline"] = stages.summarize(stages.snapshot(pid, first_stage), first_stage, begin, finish,
                                                trace, initial, leg_ms)
            # A new guest frame can be encoded every time. Zero redraws is valid.
            if not all(n for key, n in data["pipeline"]["counts"].items() if key != "redraw"):
                raise RuntimeError("Missing renderer stage. Check the developer build and frame statistics.")
            if moves is not None:
                data["activity"] = moves.report(begin, data["pipeline"])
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


def confirm_wake(rpc, sleep=time.sleep, settle=0):
    """Retry a slow wake before sending any input. Never replay a tap or a drag."""
    for attempt in range(3):
        try:
            state = rpc("screen.unlock", {})
        except RuntimeError as error:
            if "display did not turn on within" not in str(error) or attempt == 2:
                raise
            print("Display wake timed out. Rechecking before input.", flush=True)
        else:
            if state.get("locked") is not False or state.get("screen_off") is not False:
                raise RuntimeError("Cannot confirm an unlocked test display")
            if not state.get("was_locked") and not state.get("was_screen_off"):
                if settle and attempt == 0:
                    sleep(settle)
                    # Auto-lock can race the delay before launching Settings.
                    continue
                return
        if attempt < 2:
            sleep(4)
    raise RuntimeError("Test phone locked again during wake")


def run(bench, report, q, pid, tmp, options):
    rpc = bench.vphoned.rpc
    confirm_wake(rpc)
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
    position_list(q, options.position)
    before = bench.screen_sample(q, tmp)
    counters = storage_counts(q)
    with ExitStack() as resources:
        probe = None
        if options.activity:
            from phases import Probe
            probe = resources.enter_context(Probe(pid, q))
        frame = scroll(bench, report, q, pid, log, options.seconds, options.clocked, options.frames,
                       options.leg_ms, options.stages, probe, options.hid)
    frame["io"] = storage_delta(counters, storage_counts(q))
    after = bench.screen_sample(q, tmp)
    frame["changed_fraction"] = round(bench.changed_fraction(before, after), 4)
    print("Scroll", frame["guest"], "host window", frame["window"], flush=True)
    return dict(launch=launch, scroll=frame)


def translation_stats(q, arena_pid=None):
    # info jit walks translated blocks. Only request it outside timed sections.
    text = q.cmd("human-monitor-command", **{"command-line": "info jit"}).get("return", "")
    size = re.search(r"^gen code size\s+([0-9]+)/([0-9]+)", text, re.M)
    count = re.search(r"^TB count\s+([0-9]+)", text, re.M)
    flushes = re.search(r"^TB flush count\s+([0-9]+)", text, re.M)
    if not (size and count and flushes):
        raise RuntimeError("Unable to read translation-buffer statistics")
    stats = dict(used_bytes=int(size[1]), capacity=int(size[2]), blocks=int(count[1]),
                 flushes=int(flushes[1]))
    stride = re.search(r"^TB record stride\s+(\d+) bytes", text, re.M)
    if stride:
        stats["record_stride"] = int(stride[1])
    limit = re.search(r"^Lite side limit[ \t]+([0-5])\r?$", text, re.M)
    if limit:
        stats["side_limit"] = int(limit[1])
    linked = re.search(r"^Lite linked exits[ \t]+([01])\r?$", text, re.M)
    if linked:
        stats["linked_exits"] = int(linked[1])
    page = re.search(r"^Lite page PC[ \t]+([012])\r?$", text, re.M)
    if page:
        stats["page_pc"] = int(page[1])
        for field in ("page blocks", "packed blocks", "direct blocks", "direct sites"):
            count = re.search(rf"^Lite {field}[ \t]+(\d+)\r?$", text, re.M)
            if count:
                stats[field.replace(" ", "_")] = int(count[1])
    if arena_pid is not None:
        records = module("records", HERE.parent / "tcg" / "records.py")
        stats["arena"] = records.arena_totals(stats["capacity"], records.reservations(arena_pid))
    return stats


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
        traces = [r["scroll"]["presents"] for r in group if "presents" in r["scroll"]]
        if traces:
            import presents
            metrics["presentation_boundaries"] = presents.boundary_stats(traces)
        res[mode] = metrics
    return res


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--checkout", required=True, type=Path)
    p.add_argument("--vm", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--settle", type=int, default=180)
    p.add_argument("--order", default="000",
                   help="0 original, 1 large L3, 2 per core, 3 small L3, 4 large L3 for application CPUs only, "
                        "5 one logical processor per core for vCPUs on an existing 96 MiB launch mask")
    p.add_argument("--apps", type=int, choices=range(4), default=3)
    p.add_argument("--seconds", type=int, default=12)
    p.add_argument("--clocked", action="store_true",
                   help="Target 75 moves/s and skip missed moves")
    p.add_argument("--leg-ms", type=int, default=500, help="Time per direction in clocked mode (100 to 4000 ms)")
    p.add_argument("--position", choices=("resume", "top", "inset"), default="resume",
                   help="Set the starting position in Settings before each measurement")
    p.add_argument("--warmup", action="store_true",
                   help="Record a separate first round, excluded from the summary")
    p.add_argument("--frames", action="store_true", help="Read the opt-in Vulkan timing layer")
    p.add_argument("--hid", action="store_true",
                   help="Store private host clock anchors and move times for tests/frames/hid.py")
    p.add_argument("--stages", action="store_true",
                   help="Read the test renderer timeline alongside the Vulkan layer")
    p.add_argument("--activity", action="store_true",
                   help="Sample application CPU cycles after clocked moves during a separate --stages run")
    p.add_argument("--jit", action="store_true",
                   help="Read QEMU translation cache counters before and after the experiment")
    p.add_argument("--arena", action="store_true", help="With --jit, record Windows translation record commits")
    opts = p.parse_args()
    if opts.arena and not opts.jit:
        p.error("--arena requires --jit")
    if opts.stages and not (opts.frames and opts.clocked):
        p.error("--stages requires --frames and --clocked")
    if opts.hid and not (opts.frames and opts.clocked):
        p.error("--hid requires --frames and --clocked")
    if opts.activity and not opts.stages:
        p.error("--activity requires --stages")
    if not 100 <= opts.leg_ms <= 4000 or (opts.leg_ms != 500 and not opts.clocked):
        p.error("Use --clocked with a leg length between 100 and 4000 ms.")
    if (not opts.order or set(opts.order) - MODES.keys() or opts.seconds < 6 or opts.settle < 0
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
    if opts.stages:
        import stages
        stages.header(stages.snapshot(pid))
    rows = []
    print("Settling", opts.settle, "s", flush=True)
    time.sleep(opts.settle)
    if session(opts.vm) != state:
        raise RuntimeError("The phone session changed while settling.")
    arena_pid = pid if opts.arena else None
    start_jit = translation_stats(q, arena_pid) if opts.jit else None
    with tempfile.TemporaryDirectory(dir=opts.out.parent) as folder:
        tmp = (Path(folder).resolve() / "sample.ppm").as_posix()
        warmup = None
        if opts.warmup:
            print("Warm-up round", flush=True)
            with trial_placement(pid, opts.order[0], q):
                warmup = run(bench, report, q, pid, tmp, opts)
        for arm in opts.order:
            print("Scheduling arm", arm, flush=True)
            with trial_placement(pid, arm, q):
                time.sleep(3)
                result = run(bench, report, q, pid, tmp, opts)
            rows.append(dict(mode=MODES[arm], **result))
            data = dict(order=opts.order, seconds=opts.seconds, settle=opts.settle, clocked=opts.clocked,
                        leg_ms=opts.leg_ms if opts.clocked else None, position=opts.position,
                        warmup=warmup, rows=rows, summary=summary(rows))
            opts.out.write_text(json.dumps(data, indent=2)+"\n", encoding="utf-8")
    if opts.jit:
        if opts.arena and session(opts.vm) != state:
            raise RuntimeError("The phone session changed during the test.")
        data["jit"] = dict(before=start_jit, after=translation_stats(q, arena_pid))
        opts.out.write_text(json.dumps(data, indent=2)+"\n", encoding="utf-8")
        print("Translation cache", data["jit"], flush=True)
    print(json.dumps(data["summary"], indent=2))


if __name__ == "__main__":
    main()
