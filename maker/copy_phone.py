"""Run inside the dedicated WSL builder. Never write to the source phone."""
import hashlib
import json
import os
import plistlib
import shutil
import sys
from pathlib import Path

GIB = 1024**3
CHUNK = 1024**2
ZERO = bytes(CHUNK)
REQUIRED = (
    "config.plist", "ecid", "nvram.bin", "SEPStorage",
    "OpenAVB.bin", "OpenSEP.bin", "gfx-res", "gfx-res.3x", ".create-state",
)
OPTIONAL = (".opengles-pending",)


def regular(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or unsafe phone file: {path.name}")
    return path.stat()


def blocks(src):
    with src.open("rb") as fp:
        while data := fp.read(CHUNK):
            yield data


def copy_phone(source, stage, model, version, sparse, *, disk_bytes=64*GIB, reserve=6*GIB):
    if source.is_symlink() or stage.is_symlink() or source.resolve() == stage.resolve():
        raise ValueError("Invalid staging or source folder.")
    disk = source / "Disk.img"
    target = stage / "Disk.img"
    disk_stat = regular(disk)
    if disk_stat.st_size != disk_bytes or regular(target).st_size or regular(target).st_nlink != 1:
        raise ValueError("Expected a complete guest disk and a new empty destination file.")
    names = list(REQUIRED) + [n for n in OPTIONAL if (source / n).exists()]
    for name in names:
        size = regular(source / name).st_size
        if (not size and name in REQUIRED) or size > 128*CHUNK:
            raise ValueError(f"Unexpected size for {name}")
    config = plistlib.loads((source / "config.plist").read_bytes())
    # The upstream builder omits the default iPhone 16 model in schema 2.
    # Match vphone-devices.ps1 only for a missing key. Reject explicit mismatches.
    if (config.get("guestProductType", "iPhone17,3") != model or
            config.get("romImages") != {"avpBooter":"OpenAVB.bin", "avpSEPBooter":"OpenSEP.bin"} or
            config.get("diskImage") != "Disk.img" or config.get("nvramStorage") != "nvram.bin" or
            config.get("sepStorage") != "SEPStorage"):
        raise ValueError("Unexpected VM model or storage layout.")
    if "cfw" not in (source / ".create-state").read_text().splitlines():
        raise ValueError("The guest creation step has not finished.")
    # If even a fully populated disk fits, count actual writes during the copy.
    # On tighter drives count nonzero blocks first, before writing any phone data.
    fixed = sum(regular(source / n).st_size for n in names) + reserve
    free = shutil.disk_usage(stage).free
    budget = fixed + disk_bytes
    if sparse and free < budget:
        print("PROGRESS Checking the space needed for nonzero disk blocks.", flush=True)
        budget = fixed + sum(len(b) for b in blocks(disk) if b != ZERO)
        free = shutil.disk_usage(stage).free
    if free < budget:
        raise OSError(f"Free {(budget+GIB-1)//GIB} GiB on the destination drive and retry. The WSL phone is ready.")
    print("PROGRESS Copying phone files. Keeping the restore workspace in WSL.", flush=True)
    checksums = {}
    for name in names:
        data = (source / name).read_bytes()
        with (stage / name).open("xb") as out:
            out.write(data)
        checksums[name] = hashlib.sha256(data).hexdigest()

    digest = hashlib.sha256()
    written = 0
    with target.open("r+b") as out:
        out.truncate(disk_bytes)
        for i, data in enumerate(blocks(disk)):
            digest.update(data)
            if sparse and data == ZERO:
                out.seek(len(data), os.SEEK_CUR)
            else:
                written += out.write(data)
            if (i + 1) % 8192 == 0:
                print(f"PROGRESS Processed {(i+1)*CHUNK//GIB} GiB of the logical disk.", flush=True)
        if out.tell() != disk_bytes or disk.stat().st_mtime_ns != disk_stat.st_mtime_ns:
            raise OSError("Source changed during copy. Stop the phone and retry.")
        out.flush()
        os.fsync(out.fileno())
    checksums["Disk.img"] = digest.hexdigest()
    print(f"PROGRESS Wrote {written/GIB:.2f} GiB of disk data.", flush=True)
    with (stage / "vphone-lite.json").open("x", encoding="ascii") as out:
        json.dump({"model":model, "version":version, "logicalBytes":disk_bytes,
                   "diskDataBytes":written, "initialSha256":checksums}, out, indent=2)


if __name__ == "__main__":
    _, src, dst, device, ios, mode = sys.argv
    copy_phone(Path(src), Path(dst), device, ios, mode == "sparse")
