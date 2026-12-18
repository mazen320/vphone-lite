# Allocating translation memory as the phone boots

**Developer experiment for Windows x64.** The normal engine asks Windows to commit the entire translated code buffer when the emulator starts. The [prototype](../../native/lazy-code.patch) reserves the same address space and commits one region per possible CPU thread. When a translator needs more room, it commits another region while holding the existing region lock.

Commit measures memory Windows has promised to back. It differs from physical RAM in use. Reserving two GiB of address space need not consume two GiB of either. The metadata for each translated block lives in a [separate arena](../../native/README.md#compact-translation-records).

The [iOS boot comparisons](../phone/RECLAIM.md) include process memory, launches and scrolling with page reclamation on and off.

## Allocation checks on Windows 11

All 12 [runs on the same x64 engine](results/code-commit.json) returned the expected checksum. Both modes reported the same code capacity for each configuration. Sizes below are committed memory in MiB, rounded to three decimal places.

| Workload | vCPUs | Code buffer | Normal | On demand |
| --- | ---: | ---: | ---: | ---: |
| 4,096 additions | 4 | 2,048 | 2,048 | 255.984 |
| 4,096 additions | 8 | 2,048 | 2,048 | 255.969 |
| 262,144 additions | 4 | 128 | 128 | 39.961 |
| 262,144 additions, nine clears | 4 | 16 | 16 | 15.969 |
| Single CPU fallback | 1 | 64 | 64 | 64 |
| No spare region | 4 | 8 | 8 | 8 |

The 16 MiB test grew to full capacity. Only the uncommitted guard pages account for the small remaining difference. Both modes passed an additional 1,268 ARM64 correctness checks per process with the 64 and 3,072 MiB settings. This checks translation results and cache behavior. The operating system refusing a later allocation under pressure remains untested.

## Returning pages on a full clear

A second experimental mode (`VPHONE_LITE_LAZY_CODE=trim`) releases the extra code regions only after all virtual CPUs have stopped for a full translation cache clear, the lookup trees are empty and all live contexts have returned to their starting regions. One Windows decommit operation preserves the reservation. If decommit fails, the committed prefix stays intact. The metadata arena retains its prior commitment. Later code growth still needs new commitments. This trades lower memory use between clears for possible pauses and extra page faults.

To [check the result](results/reclaim.json), the test first runs 262,144 additions, then uses the remaining translated block count to stop the next pair shortly after the last clear. Each arm cleared the 16 MiB buffer nine times, ended with 1,024 blocks and passed the checksum. The retaining arm kept 15.969 MiB committed. The trimming arm needed only the four initial regions (7.984 MiB). This workload exercises repeated clears and subsequent code generation. It does not measure stutter during a clear.

## What changed

- Each potential thread has a guaranteed starting region. The first contains the code generator prologue. Every region still ends with an inaccessible guard page.
- In mode `1`, a full translation cache clear reuses the committed prefix. This avoids paying again to grow the cache after every clear. It also means the initial reduction can disappear during normal use.
- If Windows refuses a later commit, the allocator reports a full buffer without advancing its cursor. QEMU can recycle the committed capacity through a normal full clear. Failure to commit the initial regions is fatal at startup. Repeated failures could cause excessive clears.
- The experiment defaults off. It requires Windows x64 with 4 KiB pages, ordinary page-aligned code memory, multiple translator threads and more regions than threads. Split write/execute mappings, large page requests and partial region recycling keep the ordinary allocator.

## Repeat the checks

Follow the [native build instructions](../../native/README.md) in MSYS2 CLANG64. The other two build switches reproduce the test engine. The memory change works independently.

```bash
LITE_BUILD_LAZY_CODE=1 LITE_BUILD_FIXED_TLB=1 LITE_BUILD_STAGES=1 bash native/build-pair.sh .build/memory
exe=.build/memory/candidate/qemu-system-aarch64.exe
python -B tests/tcg/code_commit.py "$exe" --trim --out .build/code.json
python -B tests/tcg/bench.py "$exe" --profile lazy-code --cache 64 --rounds 1 --samples 2
python -B tests/tcg/bench.py "$exe" --profile lazy-code --cache 3072 --rounds 1 --samples 2
```

The [allocation check](code_commit.py) runs bare-metal ARM64 instructions twice per configuration, once with each allocator on the same binary. CPU 0 executes the checksum workload. The additional CPUs create the target region layout. Each run reads the guest result, the code buffer capacity and the allocation metadata. The reset case disables the separate records arena to force exhaustion of the code buffer itself. The two fallback cases use one thread or no spare regions.

For a real phone, use the [developer test build](../frames/STAGES.md) with Compact, fixed lookup off, ordinary pages and a 2048 MiB cache. Set `$env:VPHONE_LITE_LAZY_CODE = '1'` in the launcher shell before startup. Use `'trim'` to return the extra regions at each full clear. For the control, set it to `'0'`. Use a dedicated local phone. Start this command once the runtime reports the running phone and both ports are listening. Use a fresh filename each time.

```powershell
python -B tests/phone/pressure.py --vm 'F:\TestPhone' --out .build/boot-memory.csv --code-mib 2048 --seconds 220
```

Keep the raw recording and executable local. Compare code commitment at matching points in the boot. Measure stalls and application behavior separately. An early reduction alone cannot establish reliability on 16 GB PCs.

## Returning record pages too

The [record patch](../../native/trim-records.patch) adds an independent switch to the lazy build. Set `VPHONE_LITE_LAZY_CODE=trim` and `VPHONE_LITE_TRIM_RECORDS=1` in the test process. Keep the record arena enabled. The second switch has no effect when lazy trim cannot activate, including a single CPU or no spare regions. Both the original and [smaller records](NARROW.md) are supported.

After an existing full clear has stopped translation and removed the old lookup trees, the allocator keeps up to 16 MiB of the record area committed. It decommits excess chunks and keeps the whole address reservation. Each thread discards its old generation before using a new chunk. The pre-existing allocator commits each chunk before it is handed to a translator. Decommit failure retains the pages and emits a warning. A subsequent failure to commit follows the existing allocation retry path. Sustained commit exhaustion can cause repeated clears. The change never requests an extra clear to reclaim memory.

Run this against each executable, with its runtime DLLs on the path.

```powershell
python -B tests/tcg/trim_records.py .build/pair/candidate/qemu-system-aarch64.exe
python -B tests/tcg/trim_records.py .build/pair/narrow/qemu-system-aarch64.exe
```

The [test](trim_records.py) uses six fresh ARM64 guests per executable. Four virtual CPUs reserve distinct code regions, with the first running a reverse chain of additions. At 32 MiB of code the record allocation reserves 24 MiB. Check the checksum and number of live translations before exhaustion, shortly after one clear and after allocating past the retained prefix. Expected commitments after the clear are 24 MiB on the control and 16 MiB with trimming. After refill they are 24 MiB and 20.25 MiB. These endpoints check allocation behavior. Filling the arena again can still reach its old peak.

For the iOS experiment, `pressure.py --code-mib 2048 --arena 2147115008` samples both allocations in a single Windows metadata scan. Use the actual `info jit` code capacity in bytes for the selected CPU count. This example uses eight application CPUs plus SEP. Keep the recording private and use [memory_report.py](../phone/memory_report.py) to compare equivalent sessions. A clear and refill between samples can escape detection.
