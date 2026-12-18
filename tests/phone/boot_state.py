"""Verify launch settings before or after a benchmark using --order 0.

Run outside timed intervals. Hashing the executable and reading info jit take
time. Placement describes the inherited process mask, not individual threads.
"""
import argparse
from contextlib import contextmanager
import ctypes as c
import hashlib
import json
from pathlib import Path
import re
import socket

import measure
from phases import cpu_threads
from topology import topology

ENGINE = Path(__file__).resolve().parents[2] / "engine"


def pins():
    """The manifest records the source length but the extracted file's digest."""
    source = (ENGINE / "src/compact.rs").read_text(encoding="utf-8")

    def constant(pattern):
        value, = re.findall(pattern, source, re.M)
        return value

    name = constant(r'^pub const NAME: &str = "([^"]+)";$')
    original = int(constant(r"^pub const SOURCE_SIZE: usize = ([0-9_]+);$"))
    compact = int(constant(r"^pub const RESULT_SIZE: usize = ([0-9_]+);$"))
    stock = constant(r'^const EXE_SHA: &str = "([0-9a-f]{64})";$')
    rows = (ENGINE / "runtime.tsv").read_text(encoding="utf-8").splitlines()
    row, = (line for line in rows if line.endswith("\t" + name))
    _, length, lite, _ = row.split("\t")
    if (name != "bin/qemu-system-aarch64.exe" or int(length) != original
            or not 0 < compact < original or not re.fullmatch("[0-9a-f]{64}", lite)):
        raise ValueError("Inconsistent engine manifest")
    return {"stock": (original, stock), "lite": (compact, lite)}


def verify_image(path, expected):
    size, digest = pins()[expected]
    if path.name.lower() != "qemu-system-aarch64.exe" or path.stat().st_size != size:
        raise ValueError("Unexpected emulator name or size")
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(block)
    if sha.hexdigest() != digest:
        raise ValueError("Unexpected emulator digest")
    return size


def placement(mask, system, groups):
    if mask <= 0 or system <= 0 or mask & ~system:
        raise ValueError("Invalid process affinity")
    if mask == system:
        return "full"
    # Only name an asymmetric cache group for an exact, unambiguous match.
    if len(groups) == 2:
        a, b = sorted(groups, key=lambda g: -g["mib"])
        x, y = a["mask"], b["mask"]
        if a["mib"] > b["mib"] > 0 and x and y and not x & y and x | y == system:
            if mask == x:
                return "large_l3"
            if mask == y:
                return "small_l3"
    return "restricted"


@contextmanager
def process(pid):
    """Hold the same read-only process handle for both snapshots."""
    if c.sizeof(c.c_void_p) != 8 or not hasattr(c, "WinDLL"):
        raise RuntimeError("Use 64-bit Windows Python")
    api = c.WinDLL("kernel32", use_last_error=True)
    api.OpenProcess.argtypes = [c.c_uint32, c.c_int, c.c_uint32]
    api.OpenProcess.restype = c.c_void_p
    api.QueryFullProcessImageNameW.argtypes = [c.c_void_p, c.c_uint32, c.c_wchar_p, c.POINTER(c.c_uint32)]
    api.GetProcessAffinityMask.argtypes = [c.c_void_p, c.POINTER(c.c_size_t), c.POINTER(c.c_size_t)]
    api.GetActiveProcessorGroupCount.restype = c.c_ushort
    api.WaitForSingleObject.argtypes = [c.c_void_p, c.c_uint32]
    api.CloseHandle.argtypes = [c.c_void_p]
    # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
    handle = api.OpenProcess(0x101000, False, pid)
    if not handle:
        raise c.WinError(c.get_last_error())

    def read():
        if api.GetActiveProcessorGroupCount() != 1:
            raise RuntimeError("A single mask cannot describe multiple Windows processor groups")
        path = c.create_unicode_buffer(32768)
        size = c.c_uint32(len(path))
        mask, system = c.c_size_t(), c.c_size_t()
        if not (api.QueryFullProcessImageNameW(handle, 0, path, c.byref(size))
                and api.GetProcessAffinityMask(handle, c.byref(mask), c.byref(system))):
            raise c.WinError(c.get_last_error())
        if api.WaitForSingleObject(handle, 0) != 258:  # WAIT_TIMEOUT
            raise RuntimeError("Emulator exited during verification")
        return Path(path.value), mask.value, system.value

    try:
        yield read
    finally:
        api.CloseHandle(handle)


def guest(q):
    if q.cmd("query-status")["return"].get("running") is not True:
        raise RuntimeError("Guest is not running")
    memory = q.cmd("query-memory-size-summary")["return"]
    base = memory["base-memory"]
    if type(base) is not int or base <= 0 or base % (1 << 20) or memory.get("plugged-memory", 0) != 0:
        raise ValueError("Expected whole MiB of guest RAM and no hotplug memory")
    vcpus = len(cpu_threads(q)) - 1  # verifies smp.cpus plus one distinct SEP
    stats = measure.translation_stats(q)
    jit = {k: stats[k] for k in ("used_bytes", "capacity", "blocks", "flushes")}
    if any(type(n) is not int or n < 0 for n in jit.values()) or not jit["capacity"]:
        raise ValueError("Invalid translation statistics")
    return dict(guest_mib=base >> 20, vcpus=vcpus, sep=1, jit=jit)


def connect(checkout, port):
    helpers = {file: measure.module(Path(file).stem, checkout / file, digest)
               for file, digest in measure.PINS.items()}
    previous = socket.getdefaulttimeout()
    try:
        socket.setdefaulttimeout(60)
        return measure.checked_qmp(helpers["tools/bench.py"].Qmp, port)
    finally:
        socket.setdefaulttimeout(previous)


def snapshot(vm, checkout, expected):
    state = measure.session(vm)
    pid, port, vsock = (int(state[k]) for k in ("Pid", "Qmp", "Vsock"))
    if not (0 < pid <= 0xffffffff and 0 < port <= 65535 and 0 < vsock <= 65535 and port != vsock):
        raise ValueError("Invalid session identifiers")
    with process(pid) as read:
        path, mask, system = read()
        size = verify_image(path, expected)
        mode = placement(mask, system, topology())
        q = connect(checkout, port)
        try:
            result = guest(q)
        finally:
            q.f.close()
        if measure.session(vm) != state or read() != (path, mask, system):
            raise RuntimeError("Emulator session or CPU placement changed")
    return dict(runtime=expected, image_bytes=size, placement=mode,
                process_mask=mask, system_mask=system, **result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vm", required=True, type=Path)
    parser.add_argument("--checkout", required=True, type=Path)
    parser.add_argument("--expect", required=True, choices=("stock", "lite"))
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Choose a new output path")
    result = snapshot(args.vm, args.checkout, args.expect)
    text = json.dumps(result, indent=2)
    with args.out.open("x", encoding="utf-8") as stream:
        stream.write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
