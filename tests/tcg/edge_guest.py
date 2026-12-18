"""Check the developer edge probe with a freestanding EL0 workload on ARM64 virt."""
import argparse
import json
import mmap
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import threading

import bench

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "phone"))
try:
    import edges
finally:
    sys.path.pop(0)

USER = 0x42000000
COUNT = 1 << 18
PASSES = 40
SWITCH = "VPHONE_LITE_EDGE_COVERAGE"
CENSUS = ("entries", "taken", "fallthrough", "side", "backward", "other")


def images(loop=False):
    """EL1 handles only startup and a local UART handshake between windows."""
    image = bytearray()

    def emit(*words):
        image.extend(struct.pack(f"<{len(words)}I", *words))

    def mov(reg, value):
        emit(0xD2800000 | (value & 65535) << 5 | reg)
        for i in range(1, 4):
            part = value >> (16 * i) & 65535
            if part:
                emit(0xF2800000 | i << 21 | part << 5 | reg)

    # bench.py's 16 KiB granule, normal identity mappings and PL011.
    mov(10, bench.VECTORS)
    emit(0xD518C00A)
    mov(28, bench.TABLE)
    emit(0xD518201C)
    mov(28, 0xFF)
    emit(0xD518A21C)
    mov(28, (2 << 32) | (2 << 30) | (1 << 23) | (28 << 16) | (2 << 14) | 28)
    emit(0xD518205C, 0xD5033FDF)
    mov(28, 5)
    emit(0xD538101B, 0xAA1C037B, 0xD518101B, 0xD5033FDF)
    mov(20, USER)
    mov(21, 0x3C0)  # SPSR_EL1 for masked EL0t
    mov(29, 0x09000000)
    mov(28, ord("R"))
    emit(0xB90003BC)  # ready
    wait = len(image)
    emit(0xB9401BAA, 0x3727FFEA, 0xB94003A1)  # poll RXFE then read selector into w1
    mov(2, 0)
    mov(3, PASSES)
    enter = len(image)
    emit(0xD5184034, 0xD5184015, 0xD69F03E0)  # ELR_EL1, SPSR_EL1, eret

    # Synchronous exception from lower EL, AArch64. Only SVC ends a pass.
    image.extend(bytes(bench.VECTORS + 0x400 - bench.START - len(image)))
    emit(0xD538520A, 0x531A7D4A, 0x7100555F, 0x54000001)  # ESR.EC == 0x15
    emit(0x71000463)  # subs w3,w3,#1
    emit(0x54000001 | (((enter - len(image)) // 4) & 0x7FFFF) << 5)
    for shift in range(0, 32, 8):
        emit(0x5300005C | shift << 16 | (shift + 7) << 10, 0xB90003BC)
    emit(0x14000000 | (((wait - len(image)) // 4) & 0x3FFFFFF))
    image.extend(bytes(bench.TABLE - bench.START - len(image)))
    root = [0] * 2048
    root[4] = 0x08000405
    root[32] = 0x40000701
    root[33] = USER | 0x741  # EL0 access
    image.extend(struct.pack("<2048Q", *root))

    if loop:
        # Three passes, two backward edges then fall through. The next CBZ
        # can use a side exit when long translations are enabled.
        # mov w4,#3 / subs w4,w4,#1 / b.ne -4 / cbz w1,+8 / add w2,w2,#1 / svc #0
        return image, struct.pack("<6I", 0x52800064, 0x71000484, 0x54FFFFE1,
                                  0x34000041, 0x11000442, 0xD4000001)

    # Each guard starts its own block on both paths. Its two same-page
    # exits rejoin at the next guard. Only the fallthrough increments w2.
    # cbz w1,+12 / add w2,w2,#1 / b +8 / b +4
    guard = struct.pack("<4I", 0x34000061, 0x11000442, 0x14000002, 0x14000001)
    return image, guard * COUNT + struct.pack("<I", 0xD4000001)  # svc #0


class Monitor:
    def __init__(self, child):
        self.child, self.seq = child, 0
        if "QMP" not in json.loads(child.stdout.readline()):
            raise RuntimeError("Missing QMP greeting")
        self.cmd("qmp_capabilities")

    def cmd(self, name, **args):
        self.seq += 1
        msg = dict(execute=name, arguments=args, id=self.seq)
        self.child.stdin.write(json.dumps(msg).encode() + b"\n")
        self.child.stdin.flush()
        for line in self.child.stdout:
            reply = json.loads(line)
            if "event" in reply:
                continue
            if reply.get("id") != self.seq or "return" not in reply:
                raise RuntimeError(f"QMP failed for {name}")
            return reply
        if name != "quit":
            raise RuntimeError(f"QMP closed during {name}")


def exercise(q, uart, census=False, loop=False):
    uart.settimeout(60)
    with uart.makefile("rb") as reader:
        if reader.read(1) != b"R":
            raise RuntimeError("Missing guest handshake")
        options = {"census": True} if census else {}
        base = edges.mark(q, **options)
        nonempty = any(base[k] for k in CENSUS) if census else base["rows"]
        if base["state"] != "baseline" or base["mark"] != 1 or nonempty:
            raise RuntimeError(f"Expected no EL0 blocks at startup: {base}")
        forward = None
        for mark, selector in enumerate((0, 0, 1, 1), 2):
            uart.sendall(bytes([selector]))
            if reader.read(4) != struct.pack("<I", selector * PASSES * (1 if loop else COUNT)):
                raise RuntimeError("Guest branch checksum mismatch")
            row = edges.mark(q, **options)
            if row["mark"] != mark or row["flushes"] != base["flushes"]:
                raise RuntimeError(f"Skipped mark or cache flush at mark {mark}: {row}")
            if census:
                # Both CBZ destinations stay on the same page even for the
                # last guard on each page. Each unconditional rejoin and the
                # final SVC contribute one other exit. EL1 is excluded.
                guards = COUNT * PASSES
                expected = ((2 * COUNT + 1) * PASSES, guards if not selector else 0,
                            guards if selector else 0, 0, 0, guards + PASSES)
                if loop:
                    side = 0 if selector else PASSES
                    expected = (4 * PASSES + side, 0, PASSES, side, 2 * PASSES, PASSES)
                if row["state"] != "count" or tuple(row[k] for k in CENSUS) != expected:
                    raise RuntimeError(f"Unexpected census at mark {mark}: {row}, expected {expected}")
                print(f"mark {mark}  selector {selector}  entries {row['entries']}  "
                      f"taken {row['taken']}  fallthrough {row['fallthrough']}  "
                      f"side {row['side']}  backward {row['backward']}  other {row['other']}")
                continue
            if mark == 2:
                forward = row["forward"]
            if (row["state"] != ("train" if mark == 2 else "score")
                    or row["top"] != PASSES or row["entries"] != PASSES * row["active"]
                    or not forward or row["forward"] != forward
                    or row["trained"] * PASSES != forward
                    or row["predicted"] != (0 if mark == 2 else forward)
                    or row["hits"] != (forward if mark in (3, 5) else 0)):
                raise RuntimeError(f"Unexpected counters at mark {mark}: {row}")
            print(f"mark {mark}  selector {selector}  sampled {row['active']}  "
                  f"predicted {row['predicted']}  hits {row['hits']}")


def short_guards(exe):
    """Count cases in EL0 without changing the semantics of either path."""
    kernel, _ = images(loop=True)
    cbz, cbnz, add, sub = 0x34000041, 0xB5000041, 0x11000442, 0xD1000442
    svc = 0xD4000001
    # Selector in w1, accumulator in w2. The final SVC is the +8 target.
    # One pass visits another block if the side exit skips the arithmetic.
    def test(words, expected):
        def check(q, uart):
            uart.settimeout(30)
            with uart.makefile("rb") as reader:
                if reader.read(1) != b"R" or edges.mark(q, census="short")["state"] != "baseline":
                    raise RuntimeError("Missing short guard baseline")
                for selector, (delta, bucket, hits, visits) in enumerate(expected):
                    uart.sendall(bytes([selector]))
                    if reader.read(4) != struct.pack("<I", (delta * PASSES) & 0xffffffff):
                        raise RuntimeError("Short guard checksum mismatch")
                    row = edges.mark(q, census="short")
                    counts = {k: hits * PASSES if k == bucket else 0 for k in edges.SHORT_PATHS[:-1]}
                    counts["other"] = visits * PASSES - sum(counts.values())
                    if (row["state"] != "count" or row["mark"] != selector + 2 or
                            any(row[k] != v for k, v in counts.items())):
                        raise RuntimeError(f"Short guard totals {row}, expected {counts}")

        payload = struct.pack(f"<{len(words)}I", *words)
        with_guest(exe, (kernel, payload), {SWITCH: "short", "VPHONE_LONG_TB": "3"}, check, cache=64)

    test([cbz, add, svc], [(0, "taken32", 1, 2), (1, "pass32", 1, 1)])
    test([cbnz, sub, svc], [(-1, "pass64", 1, 1), (0, "taken64", 1, 2)])
    # ADDS updates flags, so its guard does not qualify.
    test([cbz, 0x31000442, svc], [(0, None, 0, 2), (1, None, 0, 1)])
    # On selector 1 both guards run inside the original translation. Only
    # the first contributes. On selector 0 the second starts a new block.
    test([cbz, add, cbz, add, svc], [(0, "taken32", 2, 3), (2, "pass32", 1, 1)])
    print("Verified short guard widths, taken and untaken paths, exclusions and multiple guards")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("candidate", type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--census", action="store_true", help="check every EL0 block and exit count")
    mode.add_argument("--short-guards", action="store_true", help="check arithmetic skip counts")
    opts = p.parse_args()
    exe = opts.candidate.resolve(strict=True)
    with exe.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as binary:
        if binary.find(SWITCH.encode() + b"\0") < 0:
            p.error(f"Executable lacks {SWITCH}")
        if opts.census and binary.find(b"lite-census\0") < 0:
            p.error("Executable lacks info lite-census")
    if opts.short_guards:
        short_guards(exe)
        return
    run(exe, opts.census, False)
    if opts.census:
        run(exe, True, True)


def run(exe, census, loop):
    # Keep one terminal conditional per guard in both probe modes.
    settings = {SWITCH: "all" if census else "1", "VPHONE_LONG_TB": "3" if loop else "0"}
    with_guest(exe, images(loop), settings, lambda q, uart: exercise(q, uart, census, loop))


def with_guest(exe, binaries, settings, exercise_guest, *, cache=1024):
    """Run a bounded EL0 fixture with its own QMP monitor and loopback UART."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("VPHONE_", "QEMU_"))}
    env.update(bench.BASE)
    env.update(settings)
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as server:
        for name, data in zip(("kernel.bin", "guards.bin"), binaries):
            (Path(tmp) / name).write_bytes(data)
        # Private loopback UART. No emulated NIC, disk, firmware or guest OS.
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        server.settimeout(20)
        args = [str(exe), "-M", "virt", "-cpu", bench.CPU, "-m", "64M", "-smp", "1",
                "-accel", f"tcg,tb-size={cache},thread=multi", "-nodefaults", "-display", "none",
                "-monitor", "none", "-nic", "none", "-qmp", "stdio", "-chardev",
                f"socket,id=uart,host=127.0.0.1,port={server.getsockname()[1]}",
                "-serial", "chardev:uart",
                "-device", f"loader,file=kernel.bin,addr={bench.START:#x},cpu-num=0,force-raw=on",
                "-device", f"loader,file=guards.bin,addr={USER:#x},force-raw=on"]
        with subprocess.Popen(args, cwd=tmp, env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
            watchdog = threading.Timer(150, child.kill)
            watchdog.start()
            try:
                q = Monitor(child)
                with server.accept()[0] as uart:
                    result = exercise_guest(q, uart)
                q.cmd("quit")
                if child.wait(timeout=10):
                    raise RuntimeError("QEMU shutdown failed")
                return result
            finally:
                watchdog.cancel()
                watchdog.join()
                if child.poll() is None:
                    child.kill()
                    child.wait()


if __name__ == "__main__":
    main()
