# Graphics measurements

## Logs from a real phone

To measure scrolling, start a fresh session with `REIMS_VGPU_STATS=1` in the launcher's process environment. Use the same app, motion, device, power settings and warm-up in each run. Capture the byte length of the phone's `qemu.err.log` at the start and end of a continuous scrolling interval. Substitute those values below.

```powershell
python -B tests/graphics/report.py .\qemu.err.log --offset 12000 --stop 46000
python -B tests/graphics/test_report.py -v
```

Omit both offsets to summarize the entire file. The command prints JSON with no paths or log lines. The default display port is 0. Each [stats record](https://github.com/atomsprout/reims-vgpu/blob/7364ce66cae9936b04e673a6d797277426669a59/crates/reims-vgpu/src/stats.rs) describes roughly one second. The tool includes whole lines, zero-rate intervals and open gaps in the window. It reports the 95th percentile of the **longest gap in each interval**. Individual frame times are unavailable here. Idle periods can have very long gaps. Window GPU times cover final window composition only.

For a separate diagnostic run, set `REIMS_VGPU_WORK_COUNTS=1`. Remove the variable entirely before timing normal runs. Any value activates the [work sampler](https://github.com/atomsprout/reims-vgpu/blob/7364ce66cae9936b04e673a6d797277426669a59/crates/reims-vgpu-vulkan/src/gpu/device.rs#L367-L420), which can affect rendering. The tool sums deltas from all devices in the selected byte window. A variant taken back reuses released objects. Several pipelines can belong to one variant, so these counters cannot directly give a hit percentage. Driver nanoseconds count time inside pipeline creation calls and can overlap between threads.

## Offscreen Metal-to-Vulkan benchmark

The pinned Windows [renderer](https://github.com/atomsprout/metal2vulkan/blob/f00c4616077595a321f7b478296a96020a7a5ee9/crates/metal2vulkan-runtime/src/pipeline/kept.rs#L50-L65) normally retains 256 released pipeline variants. Setting `M2V_KEPT_PIPELINES=512` lets it retain more Vulkan objects for repeated work. This costs memory and can hold more immutable samplers. First-time pipeline compilation still occurs.

The probe uses the same metal2vulkan revision as vphone-windows 0.5.43, the upstream public `colored_vertex` and `colored_fragment` example shaders, and a physical Vulkan GPU. Each pass creates render states with different blending factors in a deterministic shuffle and draws overlapping triangles to a 64 × 64 RGBA8 target. Every 16 draws it submits, waits for completion and reads back every pixel. It checks the untouched corner, verifies that the pass drew pixels and hashes every readback. The comparison fails on a checksum mismatch between runs.

**Test host** — Windows 11 x64, Ryzen 9 9950X3D, GeForce RTX 3080, driver 32.0.16.2124, Rust 1.98.1 release build and LLVM 23.1.8. Four pairs of fresh processes for each working set, reversing the order on alternate pairs. Each process runs one warm-up and three shuffled revisits. The runtime's temporary disk cache is shared across processes. Times include state creation, drawing, submission, waiting and pixel checks. Reported time is the median across processes of each process's median revisit. Pipeline and disk-read counters are medians over the 12 revisits per setting. Other builds ran concurrently on this machine. Compare pairs within an experiment and expect timing noise. [Process medians and UTC completion times](results.json) include the pilot.

### Retaining more Vulkan objects on the stock renderer

Completed 2026-12-17 at 10:03:40 UTC. Only `M2V_KEPT_PIPELINES` changed.

| Blend states | 256 retained | 512 retained | Revisit time change | New Vulkan pipelines, 256 → 512 |
| ---: | ---: | ---: | ---: | ---: |
| 128 | 8.01 ms | 8.39 ms | +4.7% | 0 → 0 |
| 384 | 153.79 ms | 115.97 ms | −24.6% | 255 → 0 |
| 640 | 360.11 ms | 321.20 ms | −10.8% | 574 → 327 |

Matching readback checksums passed across 24 processes. At 384 states, the four process medians were 147.70, 171.14, 155.30 and 152.29 ms with the default cap and 120.48, 111.46, 107.76 and 123.09 ms with 512. The small working set already fits within the default cap. Results are workload-specific, and this synthetic test cannot establish iOS frame rates, startup times or behavior on other GPUs.

### Reducing shader metadata reads in a custom build

The [native patch](../../native/creation-cache.patch) addresses a separate bottleneck. Even when the renderer reuses a Vulkan pipeline, it can still read two records from disk to recreate the Metal state. The patch lets Windows keep up to 1,024 linked-use and stage-key records in each of two small caches when `VPHONE_CREATION_CACHE=1024` is set. The default remains 256 entries. Reflection records stay capped at 256. Extra metadata uses some host memory. Neither the keys nor the matching rules change.

Completed 2026-12-17 at 10:17:36 UTC. Both sides used the same patched renderer with 512 retained variants. Only the creation metadata setting changed. Every corresponding readback matched.

| Blend states | 256 records | 1,024 records | Revisit time change | Time in shader-cache reads, 256 → 1,024 |
| ---: | ---: | ---: | ---: | ---: |
| 128 | 10.36 ms | 10.69 ms | +3.1% | 0 → 0 ms |
| 384 | 154.51 ms | 32.70 ms | −78.8% | 83.24 → 0 ms |
| 640 | 404.78 ms | 136.43 ms | −66.3% | 193.44 → 0 ms |

At 384 states both sides recreated zero Vulkan pipelines. The difference came from the path that prepares the descriptor and locates those pipelines. The cache-read counter measures time in filesystem operations, which may hit Windows' file cache. The rest of the time difference can include decoding, checks and scheduling. There was no read-time saving at 128 states.

An earlier pilot completed at 10:16:20 UTC during variable host load. It also reduced the 384- and 640-state revisit times by 77.0% and 63.8%. The small control varied widely and regressed 131% in that pilot. Both controls saw zero shader-cache read time. A separate pilot comparison holding 256 Vulkan variants gave a 57.3% reduction at 384 states. Treat these as workload-specific results. The published upstream 0.5.43 binary ignores the new metadata variable.

## Reproduce locally

Use a trusted checkout of the pinned renderer and run these commands from the Lite repository root. The optional development test needs Git, Python 3.9+, Rust 1.98 or newer with MSVC build tools, LLVM 21+ and a compatible Vulkan GPU. The checkout, compiler and test shaders are excluded from the launcher ZIP.

```powershell
git clone --filter=blob:none --no-checkout https://github.com/atomsprout/metal2vulkan .build/metal2vulkan
git -C .build/metal2vulkan checkout --detach f00c4616077595a321f7b478296a96020a7a5ee9
python -B tests/graphics/build.py .build/metal2vulkan
python -B tests/graphics/compare.py .build/graphics/target/release/vphone-graphics-probe.exe .build/graphics/runtime_examples.bc --raw
```

Use `--llvm-as PATH` with `build.py` if LLVM is outside the search path. The build helper writes a separate Cargo project under `.build/graphics`. Fetching Rust dependencies may require network access. The runner changes environment variables only in each test child and removes its temporary shader cache at the end. No VM, WSL distribution, device firmware or display window is required.

For the metadata comparison, apply the patch to the disposable checkout above. The helper verifies the upstream revision, changed paths and patched source hash. Pass `--metadata 256` to the comparison instead of 512 to hold the stock Vulkan retention limit throughout.

```powershell
git -C .build/metal2vulkan apply ../../native/creation-cache.patch
python -B tests/graphics/build.py .build/metal2vulkan --metadata
python -B tests/graphics/compare.py .build/graphics/target/release/vphone-graphics-probe.exe .build/graphics/runtime_examples.bc --metadata 512 --raw
```
