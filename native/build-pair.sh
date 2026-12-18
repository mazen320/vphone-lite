#!/usr/bin/env bash
# Run in MSYS2 CLANG64 on Windows x64. Never touches the launcher's runtime.
set -euo pipefail
lite=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
work=${1:-"$lite/.build/pair"}
jobs=${JOBS:-8}
fixed_tlb=${LITE_BUILD_FIXED_TLB:-0}
stages=${LITE_BUILD_STAGES:-0}
narrow=${LITE_BUILD_NARROW:-0}
[[ $narrow == 0 || $narrow == 1 ]] || { echo 'Expected LITE_BUILD_NARROW=0 or 1' >&2; exit 1; }
edges=${LITE_BUILD_EDGES:-0}
[[ $edges == 0 || $edges == 1 ]] || { echo 'Expected LITE_BUILD_EDGES=0 or 1' >&2; exit 1; }
wake_time=${LITE_BUILD_WAKE_TIME:-0}
[[ $wake_time == 0 || $wake_time == 1 ]] || { echo 'Expected LITE_BUILD_WAKE_TIME=0 or 1' >&2; exit 1; }
timing=${LITE_BUILD_TRANSLATION_TIME:-0}
[[ $timing == 0 || $timing == 1 ]] || { echo 'Expected LITE_BUILD_TRANSLATION_TIME=0 or 1' >&2; exit 1; }
lazy_code=${LITE_BUILD_LAZY_CODE:-0}
[[ $lazy_code == 0 || $lazy_code == 1 ]] || { echo 'Expected LITE_BUILD_LAZY_CODE=0 or 1' >&2; exit 1; }
[[ $stages == 0 || $stages == 1 ]] || { echo 'Expected LITE_BUILD_STAGES=0 or 1' >&2; exit 1; }
[[ $fixed_tlb == 0 || $fixed_tlb == 1 ]] || { echo 'Expected LITE_BUILD_FIXED_TLB=0 or 1' >&2; exit 1; }
[[ ${MSYSTEM:-} == CLANG64 ]] || { echo 'Run in MSYS2 CLANG64.' >&2; exit 1; }
[[ $jobs =~ ^[1-9][0-9]?$ ]] || { echo 'Invalid JOBS value' >&2; exit 1; }
[[ ! -e "$work" && "$work" != *" "* ]] || { echo 'Choose a new folder without spaces.' >&2; exit 1; }
for item in libpng sdl2 SDL2_image; do
    pkg-config --exists "$item" || { echo "Missing $item" >&2; exit 1; }
done
mkdir -p "$work"/{reference,candidate}
cd "$work"
work=$(pwd -P)
export CARGO_BUILD_JOBS="$jobs" RUSTUP_TOOLCHAIN=nightly-2026-11-03
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.autocrlf GIT_CONFIG_VALUE_0=false
git clone --branch v0.5.50 --depth 1 https://github.com/atomsprout/vphone-windows.git source
[[ "$(git -C source rev-parse HEAD)" == 0905ed4b435dbcb00bec845632316d46ff37d76c ]]
git -C source submodule update --init --depth 1
cpu="$work/out/sources/qemu-vphone"
gpu="$work/source/external/metal2vulkan"
[[ "$(git -C source/external/qemu-vphone rev-parse HEAD)" == 43f3f0a90adfe98c60248b378664a4117ceb8d24 ]]
[[ "$(git -C "$gpu" rev-parse HEAD)" == f00c4616077595a321f7b478296a96020a7a5ee9 ]]
[[ "$(git -C source/external/reims-vgpu rev-parse HEAD)" == 7364ce66cae9936b04e673a6d797277426669a59 ]]

# The developer install tree needs Windows symlink privileges. It is unused by
# both standalone tests and by the official launcher with its own share folder.
python - "$jobs" <<'PY'
from pathlib import Path
import sys
p = Path("source/build/build.sh")
s = p.read_text()
needle = '"$qemu_src/configure"'
omit = """sed -i '/^meson.add_postconf_script.*symlink-install-tree.py/d' "$qemu_src/meson.build" """
assert s.count(needle) == 1 and s.count("ninja qemu-system-aarch64.exe") == 1
s = s.replace(needle, omit.rstrip()+"\n"+needle)
s = s.replace("-Dpvg=enabled", "-Dpvg=enabled -Dpng=enabled")
s = s.replace("ninja qemu-system-aarch64.exe", f"ninja -j {sys.argv[1]} qemu-system-aarch64.exe")
p.with_name("pair.sh").write_bytes(s.encode())
PY

build_one() {
    bash source/build/pair.sh --out "$work/out"
    cp out/qemu-release/qemu-system-aarch64.exe "$1/"
    "$1/qemu-system-aarch64.exe" --version
}
cpu_patches=(precise-flags tlb-index compact-tb dispatch-cache bit-test longer-blocks linked-exits)
if [[ $timing == 1 ]]; then cpu_patches+=(translation-time); fi
if [[ $fixed_tlb == 1 ]]; then cpu_patches+=(fixed-tlb); fi
if [[ $lazy_code == 1 ]]; then cpu_patches+=(lazy-code trim-records); fi
if [[ $edges == 1 ]]; then cpu_patches+=(edge-coverage entry-census); fi
cpu_patches+=(page-pc fold-poll packed-pc jump-span precise-wait keep-temps direct-exits)
if [[ $wake_time == 1 ]]; then cpu_patches+=(wake-time); fi
if [[ $edges == 1 ]]; then cpu_patches+=(short-guard); fi
apply_cpu_patches() {
    local repo=$1 patch
    shift
    for patch in "${cpu_patches[@]}"; do
        git -C "$repo" apply "$@" "$lite/native/$patch.patch"
    done
}
# Check the complete stack before compiling. An isolated index sees earlier
# patches while leaving the reference sources and their real index intact.
(
    export GIT_INDEX_FILE="$(cygpath -am "$work/patch-check.index")"
    git -C source/external/qemu-vphone read-tree HEAD
    apply_cpu_patches source/external/qemu-vphone --cached
    if [[ $narrow == 1 ]]; then
        git -C source/external/qemu-vphone apply --cached "$lite/native/narrow-links.patch"
    fi
)
build_one reference
apply_cpu_patches "$cpu"
clang -O2 -Wall -Wextra -Werror -I"$cpu/util" "$lite/tests/tcg/precise_wait.c" \
    $(pkg-config --cflags --libs glib-2.0) -o precise-wait-test.exe
VPHONE_LITE_PRECISE_WAIT=0 ./precise-wait-test.exe off
VPHONE_LITE_PRECISE_WAIT=1 ./precise-wait-test.exe on
git -C "$gpu" apply "$lite/native/creation-cache.patch"
if [[ $stages == 1 ]]; then
    renderer="$work/source/external/reims-vgpu"
    git -C "$renderer" apply "$lite/tests/frames/renderer.patch"
    cp "$lite/tests/frames/stages.rs" "$renderer/crates/reims-vgpu-vulkan/src/lite_stages.rs"
fi
build_one candidate
python -B "$lite/tests/tcg/jump_span.py" candidate/qemu-system-aarch64.exe
arena_args=()
if [[ $wake_time == 1 ]]; then
    arena_args+=(--wakes)
fi
if [[ $timing == 1 ]]; then
    arena_args+=(--translations)
fi
python -B "$lite/tests/tcg/arena.py" reference/qemu-system-aarch64.exe \
    candidate/qemu-system-aarch64.exe "${arena_args[@]}"
python -B "$lite/tests/tcg/bench.py" reference/qemu-system-aarch64.exe \
    --candidate-exe candidate/qemu-system-aarch64.exe --profile combined --rounds 2 --samples 2
python -B "$lite/tests/tcg/bench.py" reference/qemu-system-aarch64.exe \
    --candidate-exe candidate/qemu-system-aarch64.exe --cache 3072 --rounds 1 --samples 1
python -B "$lite/tests/tcg/bit_test.py" reference/qemu-system-aarch64.exe \
    candidate/qemu-system-aarch64.exe --rounds 2 --samples 2
python -B "$lite/tests/tcg/longer.py" reference/qemu-system-aarch64.exe \
    candidate/qemu-system-aarch64.exe --rounds 2 --samples 2 --remap --frequent --linked
python -B "$lite/tests/tcg/entry.py" candidate/qemu-system-aarch64.exe --packed
python -B "$lite/tests/tcg/keep_temps.py" candidate/qemu-system-aarch64.exe
python -B "$lite/tests/tcg/direct_exits.py" candidate/qemu-system-aarch64.exe
python -B "$lite/tests/tcg/entry.py" candidate/qemu-system-aarch64.exe --direct
for cache in 1 64 3072; do
    python -B "$lite/tests/tcg/page_pc.py" candidate/qemu-system-aarch64.exe --cache "$cache"
    python -B "$lite/tests/tcg/page_pc.py" candidate/qemu-system-aarch64.exe --cache "$cache" --packed
    for mode in side4 side5 linked5 fold-poll keep-temps direct-exits; do
        python -B "$lite/tests/tcg/bench.py" candidate/qemu-system-aarch64.exe \
            --cache "$cache" --profile "$mode" --rounds 1 --samples 1
    done
    python -B "$lite/tests/tcg/bench.py" candidate/qemu-system-aarch64.exe \
        --cache "$cache" --profile bit-test --rounds 1 --samples 1
    python -B "$lite/tests/tcg/bench.py" candidate/qemu-system-aarch64.exe \
        --cache "$cache" --profile local-dispatch --rounds 1 --samples 1
done
if [[ $edges == 1 ]]; then
    python -B "$lite/tests/tcg/edge_guest.py" candidate/qemu-system-aarch64.exe
    python -B "$lite/tests/tcg/edge_guest.py" candidate/qemu-system-aarch64.exe --census
    python -B "$lite/tests/tcg/edge_guest.py" candidate/qemu-system-aarch64.exe --short-guards
fi
if [[ $fixed_tlb == 1 ]]; then
    for control in off table; do
        python -B "$lite/tests/tcg/inline.py" candidate/qemu-system-aarch64.exe \
            --control "$control" --rounds 2 --samples 2
    done
    python -B "$lite/tests/tcg/bench.py" candidate/qemu-system-aarch64.exe \
        --profile direct --cache 3072 --rounds 1 --samples 2
fi
if [[ $lazy_code == 1 ]]; then
    python -B "$lite/tests/tcg/code_commit.py" candidate/qemu-system-aarch64.exe --trim
    python -B "$lite/tests/tcg/trim_records.py" candidate/qemu-system-aarch64.exe
    python -B "$lite/tests/tcg/bench.py" candidate/qemu-system-aarch64.exe \
        --profile lazy-code --cache 64 --rounds 1 --samples 2
fi
sha256sum reference/*.exe candidate/*.exe

# Optional third build. Preserve both tested binaries and only rebuild affected
# objects in the candidate's build tree. Do not use this executable as a default.
if [[ $narrow == 1 ]]; then
    git -C "$cpu" apply "$lite/native/narrow-links.patch"
    ninja -C out/qemu-release -j "$jobs" qemu-system-aarch64.exe
    mkdir narrow
    cp out/qemu-release/qemu-system-aarch64.exe narrow/
    compact=candidate/qemu-system-aarch64.exe
    smaller=narrow/qemu-system-aarch64.exe
    python -B "$lite/tests/tcg/jump_span.py" "$smaller"
    for cache in 256 3072; do
        python -B "$lite/tests/tcg/arena.py" "$compact" "$smaller" --narrow --cache "$cache"
    done
    for cache in 1 64 3072; do
        python -B "$lite/tests/tcg/relink.py" "$compact" "$smaller" --cache "$cache"
        python -B "$lite/tests/tcg/page_pc.py" "$smaller" --cache "$cache" --packed
        python -B "$lite/tests/tcg/bench.py" "$smaller" --profile linked5 \
            --cache "$cache" --rounds 1 --samples 1
    done
    for layout in inline recycle; do
        python -B "$lite/tests/tcg/relink.py" "$smaller" --cache 1 --layout "$layout"
    done
    python -B "$lite/tests/tcg/recycle.py" "$smaller" --reference "$compact"
    python -B "$lite/tests/tcg/entry.py" "$smaller" --packed
    python -B "$lite/tests/tcg/keep_temps.py" "$smaller"
    python -B "$lite/tests/tcg/direct_exits.py" "$smaller" --narrow
    python -B "$lite/tests/tcg/longer.py" "$compact" "$smaller" \
        --rounds 2 --samples 2 --remap --frequent --linked
    if [[ $lazy_code == 1 ]]; then
        python -B "$lite/tests/tcg/code_commit.py" "$smaller" --trim
        python -B "$lite/tests/tcg/trim_records.py" "$smaller"
    fi
    sha256sum "$smaller"
fi
