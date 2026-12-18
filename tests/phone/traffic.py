"""Opt-in sampling of a verified Lite phone during tap.py trials on Windows.

Use the pinned upstream sampler and x86 decoder. Retain counts by instruction
class only. These instrumented trials are unsuitable for comparing latency.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
import ctypes as c
import hashlib
import re
import threading
import time

import boot_state
import measure
import phases
import presents

# register-traffic.py imports these two siblings. Check all three before import.
PINS = {
    "_win.py": "72c4c60253c652cde82fbf681772339b5e84b5395e8655465450400ab0e7cea3",
    "profile-cpu.py": "040818b3409c34c9f3472ac21e128b5c9c1f053f99fa6136f8b69eacdbd8943d",
    "register-traffic.py": "4a77ec70a1d680d672e06c165c12b0817f609c2e399a364fac13f9620f844577",
}
HZ = 1500
BUSY_CYCLES = 100000


def tools(checkout):
    folder = checkout / "tools"
    for name, expected in PINS.items():
        data = (folder / name).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != expected:
            raise RuntimeError("Use the pinned v0.5.50 profiling tools")
    measure.module("_win", folder / "_win.py", PINS["_win.py"])
    return measure.module("register_traffic", folder / "register-traffic.py",
                          PINS["register-traffic.py"])


def classify(op, offset, data):
    """Coarse CPUARMState regions in the pinned x64 build."""
    if op is None:
        return "other_jit"
    if offset < 0:
        if op == "use":
            # The x86 soft TLB sequence combines [env + mask] with AND
            # and [env + table] with ADD. Report opcodes, not inferred time.
            i = int(0x40 <= data[0] <= 0x4f)
            if data[i] == 0x23:
                return "before_and"
            if data[i] == 0x03:
                return "before_add"
        return "before_" + op
    if 0x40 <= offset < 0x140:
        return "gpr_" + op
    if offset == 0x140:
        return "pc_" + op
    if 0x210 <= offset < 0x220:
        return "flags_" + op
    return "state_" + op


def summarize(samples, start, stop):
    """Exclude the first cycle interval per thread and pairs crossing marks."""
    if stop <= start:
        raise ValueError("Invalid phase")
    counts = Counter(kind for a, b, kind in samples if a >= start and b <= stop)
    total = sum(counts.values())
    busy = total - counts["idle"]
    jit = busy - counts["outside"] - counts["unknown"]
    return dict(samples=total, busy=busy, jit=jit, classes=dict(sorted(counts.items())))


class Profile:
    def __init__(self, probe, upstream, process, threads):
        self.probe = probe
        self.snapshot = probe.snapshot
        self.upstream = upstream
        self.process = process
        self.threads = threads
        self.sampler = upstream.pc.Sampler(process)
        self.symbols = upstream.pc.Symbols(process, "")
        self.buf = (c.c_ubyte * 16)()
        self.got = upstream.w.SIZE()
        self.samples = []

    def category(self, address):
        region = self.symbols.location(address)[0]
        if region == "unknown memory":
            return "unknown"
        if region != "translated guest code":
            return "outside"
        self.got.value = 0
        read = self.upstream.w.ReadProcessMemory
        if not read(self.process, address, self.buf, 16, c.byref(self.got)) or self.got.value != 16:
            return "unreadable_jit"
        data = bytes(self.buf)
        return classify(*self.upstream.decode(data), data)

    def record(self, start, end, thread, cycles, kind):
        self.samples.append((start, end, kind))

    def collect(self, stop):
        previous = {}
        target = time.perf_counter()
        while not stop.is_set():
            for i, handle in enumerate(self.threads):
                if stop.is_set():
                    return
                start = presents.ticks()
                address, cycles, _ = self.sampler.sample(handle)
                end = presents.ticks()
                if i in previous:
                    before, last = previous[i]
                    if cycles < last:
                        raise ValueError("Thread cycles decreased")
                    kind = self.category(address) if cycles - last > BUSY_CYCLES else "idle"
                    self.record(before, end, i, cycles - last, kind)
                previous[i] = start, cycles
                target += 1 / HZ
                delay = target - time.perf_counter()
                if delay > 0:
                    time.sleep(delay)
                elif delay < -1 / HZ:
                    target = time.perf_counter()

    def interval(self, before, after):
        row = self.probe.interval(before, after)
        row["traffic"] = summarize(self.samples.copy(), before.tick, after.tick)
        return row

    @contextmanager
    def during_trial(self):
        self.samples.clear()
        stop = threading.Event()
        with ThreadPoolExecutor(max_workers=1) as executor:
            worker = executor.submit(self.collect, stop)
            try:
                yield
            finally:
                stop.set()
                worker.result()


EXECUTION_CLASSES = ("idle", "translated", "emulator", "system", "other", "unknown")


class ExecutionProfile(Profile):
    """Count sampled execution locations without decoding or exporting instructions."""

    def category(self, address):
        region = self.symbols.location(address)[0]
        if region == "translated guest code":
            return "translated"
        if region == "unknown memory":
            return "unknown"
        name = region.replace("\\", "/").rsplit("/", 1)[-1].lower()
        if name == "qemu-system-aarch64.exe":
            return "emulator"
        if name in ("ntdll.dll", "kernel32.dll", "kernelbase.dll"):
            return "system"
        return "other"

    def record(self, start, end, thread, cycles, kind):
        self.samples.append((start, end, thread, cycles, kind))

    def windows(self, begin, frequency, reference, gap, length):
        """Include only same-thread pairs that fit inside the selected interval."""
        if frequency != self.probe.frequency or frequency <= 0 or length <= 0:
            raise ValueError("Invalid sampling clock or gap")
        row = {"sample_hz": HZ}
        for name, start, stop in (("prior", reference - 200000, reference - 80000),
                                  ("return", reference - 80000, reference + 40000),
                                  ("gap", gap, gap + length)):
            # Convert inward to whole ticks. Compare the complete sampling pair.
            left = begin + (start * frequency + 999999) // 1000000
            right = begin + stop * frequency // 1000000
            pairs = [(i, cycles, kind) for a, b, i, cycles, kind in self.samples
                     if a >= left and b <= right]
            totals = Counter()
            for i, cycles, _ in pairs:
                totals[i] += cycles
            busiest = max(totals, key=totals.get, default=None)
            for group, values in (("all", pairs), ("peak", [r for r in pairs if r[0] == busiest])):
                prefix = f"{name}_{group}_"
                row[prefix + "cycles"] = sum(r[1] for r in values)
                counts = Counter(r[2] for r in values)
                if counts.keys() - EXECUTION_CLASSES:
                    raise ValueError("Unexpected execution category")
                for key in EXECUTION_CLASSES:
                    row[prefix + key] = counts[key]
            row[name + "_sampled_threads"] = len(totals)
        return row


@contextmanager
def profile(vm, state, q, checkout, probe, *, execution=False):
    """Bind only to the application CPUs of the active packaged Lite phone."""
    pid = int(state["Pid"])
    with ExitStack() as stack:
        current = stack.enter_context(boot_state.process(pid))
        path = current()[0]
        boot_state.verify_image(path, "lite")
        if measure.session(vm) != state:
            raise RuntimeError("Phone changed before profiling")
        upstream = tools(checkout)
        w = upstream.w
        process = w.check(w.OpenProcess(0x0400 | 0x0010, False, pid))
        stack.callback(w.CloseHandle, process)
        ids = phases.cpu_threads(q)[:-1]
        handles = {}
        for tid, _, h in w.threads(pid, re.compile(r"^CPU [0-9]+/TCG$")):
            stack.callback(w.CloseHandle, h)
            handles[tid] = h
        if not all(t in handles and probe.api.GetProcessIdOfThread(handles[t]) == pid for t in ids):
            raise RuntimeError("Missing or mismatched application CPU threads")
        if current()[0] != path:
            raise RuntimeError("Emulator changed")
        sampler = ExecutionProfile if execution else Profile
        yield sampler(probe, upstream, process, [handles[t] for t in ids])
        if current()[0] != path or phases.cpu_threads(q)[:-1] != ids:
            raise RuntimeError("CPU mapping changed")


CATEGORIES = ("idle", "outside", "unknown", "unreadable_jit", "other_jit",
              "before_and", "before_add", *(
                  f"{area}_{op}" for area in ("before", "gpr", "pc", "flags", "state")
                  for op in ("load", "store", "use")))


def rows(document):
    """Emit anonymous numbers only, preserving missing milestones."""
    app = document["app"]
    if app not in ("settings", "calendar", "notes") or document.get("traffic_hz") != HZ:
        raise ValueError("Expected a profiled launch file")
    order = document["order"]
    if not order or set(order) != {"0"} or len(document["rows"]) != len(order):
        raise ValueError("Use completed trials at the launcher's original placement")
    action = "scroll" if app == "settings" else "button"
    for i, trial in enumerate(document["rows"], 1):
        if trial["mode"] != "original":
            raise ValueError("Unexpected placement")
        for phase in ("change", "content", action):
            stats = trial.get("phases", {}).get(phase)
            if stats is None:
                yield [app, i, phase, *([None] * (3 + len(CATEGORIES)))]
                continue
            report = stats["traffic"]
            kinds = report["classes"]
            total, busy, jit = (report[k] for k in ("samples", "busy", "jit"))
            if (set(kinds) - set(CATEGORIES) or
                    any(type(v) is not int or v < 0 for v in (total, busy, jit, *kinds.values())) or
                    total != sum(kinds.values()) or busy != total - kinds.get("idle", 0) or
                    jit != busy - kinds.get("outside", 0) - kinds.get("unknown", 0)):
                raise ValueError("Invalid sample counts")
            yield [app, i, phase, total, busy, jit, *(kinds.get(k, 0) for k in CATEGORIES)]


if __name__ == "__main__":
    import argparse
    import csv
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    data = [row for f in args.files for row in rows(json.loads(f.read_text(encoding="utf-8")))]
    if len({tuple(r[:3]) for r in data}) != len(data):
        parser.error("Use one report per app")
    with args.out.open("x", encoding="ascii", newline="") as output:
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(["app", "trial", "phase", "samples", "busy", "jit", *CATEGORIES])
        writer.writerows(data)
