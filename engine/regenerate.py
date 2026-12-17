"""Maintainer tool. Read the pinned installer as data. Never run it."""
import argparse
import hashlib
import lzma
import re
import struct
import subprocess
import tempfile
from pathlib import Path

INSTALLER = "33baf504453d89bdc8e7b70e317cbb9d088cf26ee1bb2e2b9055ea10b16f6c66"
QEMU = "bin/qemu-system-aarch64.exe"
COMPACT = "fac086ffb0f52e9773354997114ddb8c929d13ee5f571ffbbbc260b210d5cf31"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("installer", type=Path)
    parser.add_argument("--seven", default="7z")
    parser.add_argument("--objcopy", default="llvm-objcopy")
    args = parser.parse_args()
    if args.installer.stat().st_size != 82198095:
        raise SystemExit("Wrong size for v0.5.50")
    data = args.installer.read_bytes()
    if sha(data) != INSTALLER:
        raise SystemExit("Wrong SHA-256 for v0.5.50")

    # Independent reference implementation. 7-Zip lists NSIS offsets only.
    listing = subprocess.check_output(
        [args.seven, "l", "-tNsis", "-slt", "-sccUTF-8", str(args.installer.resolve())],
        encoding="utf-8",
    )
    decoder = lzma.LZMADecompressor(
        format=lzma.FORMAT_RAW,
        filters=[dict(id=lzma.FILTER_LZMA1, dict_size=1 << 26, lc=3, lp=0, pb=2)],
    )
    stream = decoder.decompress(data[338465:], max_length=478598732)
    if len(stream) != 478598731:
        raise SystemExit("Unexpected NSIS stream size")
    manifest = []
    names = set()
    for block in listing.split("\n\n"):
        fields = dict(line.split(" = ", 1) for line in block.splitlines() if " = " in line)
        if "Offset" not in fields:
            continue
        name = fields["Path"].replace("\\", "/")
        if name.startswith("$PLUGINSDIR/"):
            continue
        parts = name.split("/")
        if name.lower() in names or any(not re.fullmatch(r"[a-zA-Z0-9_+.-][a-zA-Z0-9_+. -]*", p)
                                        or p.endswith((".", " ")) for p in parts):
            raise SystemExit(f"Bad name {name}")
        names.add(name.lower())
        pos = 45306 + int(fields["Offset"])
        size, = struct.unpack_from("<I", stream, pos)
        file = memoryview(stream)[pos + 4:pos + 4 + size]
        if len(file) != size:
            raise SystemExit("Incomplete NSIS entry")
        digest = sha(file)
        if name == QEMU:
            with tempfile.TemporaryDirectory() as tmp:
                src, out = Path(tmp) / "original.bin", Path(tmp) / "compact.bin"
                src.write_bytes(file)
                subprocess.run([args.objcopy, "--strip-debug", src, out], check=True)
                digest = sha(out.read_bytes())
                if digest != COMPACT:
                    raise SystemExit("Unexpected llvm-objcopy output")
        manifest.append((pos, size, digest, name))
    if len(manifest) != 195 or len({row[0] for row in manifest}) != 185:
        raise SystemExit("Unexpected file count")
    text = "".join(f"{pos}\t{size}\t{digest}\t{name}\n" for pos, size, digest, name in sorted(manifest))
    Path(__file__).with_name("runtime.tsv").write_text(text, encoding="ascii", newline="\n")


if __name__ == "__main__":
    main()
