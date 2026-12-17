"""Build the offscreen benchmark separately from the Windows launcher."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

PIN = "f00c4616077595a321f7b478296a96020a7a5ee9"
CREATION = "crates/metal2vulkan-runtime/src/shader_cache/creation.rs"
PATCHED = "7b79719c8c9ee2411bd72b04b182b54792d689b68d9eefd4cdfc149d55f621bf"


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path, help="Trusted pinned metal2vulkan checkout")
    cli.add_argument("--llvm-as", default="llvm-as", help="Path to LLVM assembler")
    cli.add_argument("--metadata", action="store_true", help="Require Lite's metadata patch")
    args = cli.parse_args()
    source = args.source.resolve()
    git = ["git", "-C", str(source)]
    commit = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    changed = subprocess.check_output([*git, "diff", "--name-only", "HEAD", "--"], text=True)
    expected = [CREATION] if args.metadata else []
    if commit != PIN or changed.splitlines() != expected:
        cli.error(f"Use {PIN} with just the requested changes.")
    if args.metadata:
        data = (source / CREATION).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != PATCHED:
            cli.error("Unexpected metadata patch.")

    tests = Path(__file__).resolve().parent
    work = tests.parents[1] / ".build" / "graphics"
    (work / "src").mkdir(parents=True, exist_ok=True)
    fixture = source / "crates/metal2vulkan-validation/fixtures/public/examples/runtime_examples.ll"
    subprocess.run([args.llvm_as, fixture, "-o", work / "runtime_examples.bc"], check=True)

    # The runtime examples pull in Unix-only dev tools. Depend on its libraries alone.
    translator = json.dumps(str(source / "crates/metal2vulkan"), ensure_ascii=False)
    runtime = json.dumps(str(source / "crates/metal2vulkan-runtime"), ensure_ascii=False)
    (work / "Cargo.toml").write_text(
        '[package]\nname = "vphone-graphics-probe"\nversion = "0.1.0"\n'
        'edition = "2021"\npublish = false\n[dependencies]\n'
        f'metal2vulkan = {{path={translator}, features=["ash"]}}\n'
        f'metal2vulkan-runtime = {{path={runtime}}}\n', encoding="utf-8"
    )
    shutil.copyfile(tests / "retention.rs", work / "src/main.rs")
    shutil.copyfile(tests / "Cargo.lock", work / "Cargo.lock")
    env = dict(os.environ, CARGO_TARGET_DIR=str(work / "target"),
               VPHONE_PROBE_METADATA="yes" if args.metadata else "no")
    subprocess.run(["cargo", "build", "--release", "--locked"], cwd=work, env=env, check=True)


if __name__ == "__main__":
    main()
