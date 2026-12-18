"""Check x64 far-jump stub selection without filling a multi-GiB cache."""
import argparse
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile

import bench


def profile(exe, cache):
    # One direct branch, followed by PSCI SYSTEM_OFF in a separate block.
    # Only CPU 0 runs. With 32 vCPUs, TCG divides this cache into 256 regions.
    guest = struct.pack("<5I", 0x14000001, 0xD2800100, 0xF2B08000, 0xD4000002, 0x14000000)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("VPHONE_", "QEMU_"))}
    env.update(bench.BASE)
    env.update(VPHONE_LONG_TB="0", VPHONE_TB_ARENA="0", VPHONE_LITE_LAZY_CODE="1")
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "span.guest").write_bytes(guest)
        args = [str(exe), "-M", "virt,gic-version=3", "-cpu", bench.CPU, "-m", "64M", "-smp", "32",
                "-accel", f"tcg,tb-size={cache},thread=multi", "-nodefaults", "-display", "none",
                "-monitor", "none", "-nic", "none", "-serial", "none",
                "-d", "op,out_asm", "-dfilter", f"{bench.START:#x}..{bench.START + 3:#x}",
                "-D", "span.log", "-device",
                f"loader,file=span.guest,addr={bench.START:#x},cpu-num=0,force-raw=on"]
        subprocess.run(args, cwd=folder, env=env, stdin=subprocess.DEVNULL, check=True,
                       timeout=45, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        log = (Path(folder) / "span.log").read_text(encoding="ascii", errors="replace")
    sizes = re.findall(r"OUT: \[size=(\d+)\]", log)
    if len(sizes) != 1 or re.findall(r"^ +goto_tb \$0x(\w+)", log, re.M) != ["0"]:
        raise RuntimeError(f"{cache} MiB: expected one translated block with one direct exit")
    # The branch is the only user of the constant pool in this block. The
    # 6-byte indirect stub adds one 8-byte target. OUT also includes padding.
    pools = re.findall(r"data: \[size=(\d+)\]", log)
    if len(pools) > 1:
        raise RuntimeError(f"{cache} MiB: unexpected constant pools")
    return int(sizes[0]), int(pools[0]) if pools else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qemu", type=Path)
    exe = parser.parse_args().qemu.resolve(strict=True)
    # At 2049 MiB, 256 * (4 KiB guard + 1 KiB margin) lowers usable code
    # below 2 GiB, but the first and last regions still lie beyond rel32 reach.
    for cache, expected in ((2048, 0), (2049, 8), (3072, 8)):
        size, pool = profile(exe, cache)
        print(f"{cache} MiB: {size} bytes including {pool} bytes of jump target data")
        if pool != expected:
            raise RuntimeError(f"{cache} MiB: expected {expected} bytes of jump target data")


if __name__ == "__main__":
    main()
