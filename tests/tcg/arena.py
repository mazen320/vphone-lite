"""Compare actual Windows commits for the same count of distinct translated blocks."""
import argparse
from contextlib import contextmanager, nullcontext
import ctypes as c
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time

from bench import BASE, CPU, START
from records import CHUNK, arena_totals, code_totals, reservations

COUNT = 262144


def program(count=COUNT):
    # Walk backward so forward-jump folding cannot combine the blocks.
    # Every add executes once. The first block in memory returns to the caller.
    words = [0xd2800000, 0, 0xd2a1201d]  # mov x0,#0 ; bl last ; mov x29,#0x09000000
    for shift in range(0, 32, 8):
        words += [0x5300001c | shift << 16 | (shift + 7) << 10, 0xb90003bc]
    words += [0xd503207f, 0x17ffffff, 0xd65f03c0]  # wfi ; b idle ; ret
    words[1] = 0x94000000 | (len(words) + (count - 1) * 2 - 1)
    # add w0,w0,#1 ; b ret (first) or b previous_add (remaining)
    return (struct.pack(f"<{len(words)}I", *words) + struct.pack("<II", 0x11000400, 0x17fffffe)
            + struct.pack("<II", 0x11000400, 0x17fffffd) * (count - 1))


def jit_info(child, *, stop=False):
    # Finish capability negotiation before sending another command. Pipelining
    # here can lose input when the Windows monitor changes protocol state.
    watchdog = threading.Timer(30, child.kill)
    watchdog.start()
    try:
        if "QMP" not in json.loads(child.stdout.readline()):
            raise RuntimeError("Missing QMP greeting")
        commands = [{"execute": "qmp_capabilities"}]
        if stop:
            commands.append({"execute": "stop"})
        commands.append({"execute": "human-monitor-command", "arguments": {"command-line": "info jit"}})
        for i, cmd in enumerate(commands):
            child.stdin.write(json.dumps(dict(cmd, id=i)).encode() + b"\n")
            child.stdin.flush()
            while True:
                reply = json.loads(child.stdout.readline())
                if "event" not in reply:
                    break
            if reply.get("id") != i or "return" not in reply:
                raise RuntimeError(f"QMP query failed: {reply}")
        # communicate() closes stdin. Keep the pipe open until QEMU consumes
        # quit so a Windows pipe disconnect cannot discard the last command.
        child.stdin.write(json.dumps(dict(execute="quit", id=len(commands))).encode() + b"\n")
        child.stdin.flush()
        for line in child.stdout:
            closing = json.loads(line)
            if "event" in closing:
                continue
            if closing.get("id") != len(commands) or "return" not in closing:
                raise RuntimeError(f"QMP shutdown failed: {closing}")
            break
        # QEMU may exit before sending the quit response. The caller checks
        # its exit status and guest checksum even on that EOF path.
        _, err = child.communicate(timeout=10)
        return reply["return"], err
    finally:
        watchdog.cancel()
        watchdog.join()


def check_translations(pid, count, cpus):
    # The virt machine has no SEP. Only CPU 0 executes this checksum program.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "phone"))
    try:
        import translation
    finally:
        sys.path.pop(0)
    freq = c.c_int64()
    if not c.windll.kernel32.QueryPerformanceFrequency(c.byref(freq)):
        raise RuntimeError("Missing Windows performance clock")
    with translation.mapping(pid, freq.value) as view:
        mark = translation.snapshot(view, cpus)
    calls, ticks = mark[0][:2]
    if not count <= calls < count + 100 or not ticks or any(any(row[:2]) for row in mark[1:]):
        raise RuntimeError("Unexpected translation counts or time")
    print(f"CPU 0 generated {calls} blocks in {ticks / freq.value:.6f} seconds")


@contextmanager
def check_wakes(pid, cpus):
    """Keep the ring mapped across QMP stop and process exit."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "frames"))
    try:
        import wakes
    finally:
        sys.path.pop(0)
    freq = c.c_int64()
    if not c.windll.kernel32.QueryPerformanceFrequency(c.byref(freq)):
        raise RuntimeError("Missing Windows performance clock")
    with wakes.mapping(pid, freq.value) as view:
        first = wakes.snapshot(view, cpus)
        yield
        events = wakes.read(view, first)
    if not any(cpu == 0 and start <= kick <= end for cpu, start, kick, end in events):
        raise RuntimeError("No valid wake on the CPU running the WFI loop")
    print("Verified wake after ARM checksum", len(events), "completed waits")


def run(exe, cache, *, allocator=None, cpus=1, count=COUNT, records=True, timing=False, wake=False):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("VPHONE_", "QEMU_"))}
    env.update(BASE, VPHONE_TB_ARENA="1" if records else "0")
    if timing:
        env["VPHONE_LITE_TRANSLATION_TIME"] = "1"
    if wake:
        env["VPHONE_LITE_WAKE_TIME"] = "1"
    if allocator is not None:
        env["VPHONE_LITE_LAZY_CODE"] = {"eager": "0", "lazy": "1", "trim": "trim"}[allocator]
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "program.bin").write_bytes(program(count))
        args = [str(exe), "-M", "virt", "-accel", f"tcg,tb-size={cache},thread=multi",
                "-cpu", CPU, "-m", "64M", "-smp", str(cpus), "-nodefaults", "-display", "none",
                "-monitor", "none", "-nic", "none", "-serial", "file:result.bin", "-qmp", "stdio",
                "-device", f"loader,file=program.bin,addr={START:#x},cpu-num=0,force-raw=on"]
        with subprocess.Popen(args, env=env, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW) as child:
            try:
                end = time.monotonic() + 90
                while True:
                    if child.poll() is not None:
                        raise RuntimeError(f"QEMU exited early {child.returncode}: {child.stderr.read()[:400]!r}")
                    if time.monotonic() > end:
                        raise TimeoutError("Timed out waiting for ARM checksum")
                    try:
                        if len((folder / "result.bin").read_bytes()) >= 4:
                            break
                    except FileNotFoundError:
                        pass
                    time.sleep(0.05)
                if allocator is None:
                    regions = reservations(child.pid)
                else:
                    code = code_totals(cache, reservations(child.pid, code=True))
                if timing:
                    check_translations(child.pid, count, cpus)
                with check_wakes(child.pid, cpus) if wake else nullcontext():
                    info, err = jit_info(child, stop=wake)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        if child.returncode or (folder / "result.bin").read_bytes() != struct.pack("<I", count):
            raise RuntimeError(f"QEMU exit {child.returncode} or checksum mismatch, stderr {err[:400]!r}")
    used, capacity = map(int, re.search(r"^gen code size\s+(\d+)/(\d+)", info, re.M).groups())
    blocks = int(re.search(r"^TB count\s+(\d+)", info, re.M)[1])
    flushes = int(re.search(r"^TB flush count\s+(\d+)", info, re.M)[1])
    if allocator is not None:
        return dict(blocks=blocks, code=used, capacity=capacity, flushes=flushes, **code)
    if not count <= blocks < count + 100 or flushes:
        raise RuntimeError(f"Unexpected JIT statistics: {blocks} records, {flushes} clears")
    return dict(blocks=blocks, code=used, capacity=capacity, **arena_totals(capacity, regions))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("reference", type=Path)
    p.add_argument("candidate", type=Path)
    p.add_argument("--narrow", action="store_true", help="Compare 256-byte and 192-byte developer builds")
    p.add_argument("--wakes", action="store_true", help="Check the candidate's idle CPU wake probe")
    p.add_argument("--translations", action="store_true", help="Check candidate timing with four vCPUs")
    p.add_argument("--cache", choices=[256, 3072], default=256, type=int)
    args = p.parse_args()
    if os.name != "nt" or c.sizeof(c.c_void_p) != 8:
        p.error("This test requires Windows x64 and a 64-bit Python.")
    if args.translations or args.wakes:
        run(args.candidate.resolve(strict=True), 64, cpus=4, count=4096,
            timing=args.translations, wake=args.wakes)
    rows = []
    old, new = (256, 192) if args.narrow else (320, 256)
    for label, path, stride in [("reference", args.reference, old), ("candidate", args.candidate, new)]:
        data = run(path.resolve(strict=True), args.cache)
        print(label, data)
        blocks_per_chunk = CHUNK // stride
        expected = (data["blocks"] + blocks_per_chunk - 1) // blocks_per_chunk * CHUNK
        if data["committed"] != expected:
            raise RuntimeError(f"Expected {expected} committed bytes with {stride}-byte records")
        rows.append(data)
    if rows[0]["blocks"] != rows[1]["blocks"] or rows[0]["capacity"] != rows[1]["capacity"]:
        raise RuntimeError("Different workloads or code capacities")
    if args.narrow and rows[0]["code"] != rows[1]["code"]:
        raise RuntimeError("Unexpected change in translated code size")
    print(f'Committed bytes saved: {rows[0]["committed"] - rows[1]["committed"]:,}')


if __name__ == "__main__":
    main()
