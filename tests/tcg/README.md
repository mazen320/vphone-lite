# ARM64 translation checks

[bench.py](bench.py) exercises the real AArch64 translator with a small, self-contained instruction stream. It needs Python 3.9+ and a trusted QEMU executable with its dependencies. The test uses a temporary guest RAM image, one vCPU by default, 64 MiB of RAM, a 64 MiB TCG cache, no guest disk or networking, and no Apple software. Each guest shuts down through PSCI. Each child has a 60-second timeout.

See the [longer-block experiment](LONGER.md) for conditional branch exits, alias and exception checks, and results at three branch limits.

The [block entry experiments](ENTRY.md) include an interrupt test and a user-mode fixture that checks PC-relative addresses through two live aliases.

## Direct conditional exits

[Four iOS boots and two synthetic timing series](../phone/DIRECT-EXITS.md) showed a launch improvement, a regression on mixed branches and continued scrolling pauses. This is an opt-in developer experiment.

The [direct exit experiment](../../native/direct-exits.patch) removes a jump from some taken ARM64 branches on Windows x64. In packed mode, a conditional jump can lead to a short piece of generated code whose only job once linked is to jump to the next translated block. This option retargets the conditional jump itself. An unlinked jump still points to its original fallback. The destination still checks for interrupts.

This requires a private forward label reached by one conditional branch with no intervening work before the packed exit. The emitter aligns the 32-bit branch displacement for atomic replacement. It pads before the compare so the compare and conditional jump remain adjacent. Alignment and changed code layout can cost performance even if the branch falls through. Blocks with other work on the exit path retain the ordinary jump. So do builds with plugins, 192-byte records and buffers whose full address span exceeds 2 GiB. Larger buffers can need an indirect jump stub after the displacement, where the conditional instruction has a live fallthrough path.

Use a 256-byte Compact developer build with its libraries available. The scripts set the switches for their child processes. The switch is off by default. Inspect `Lite direct blocks` and `Lite direct sites` in `info jit` to count resident blocks and patchable conditional instructions. These are counts of generated code and do not measure how often the CPU takes each exit.

```powershell
python -B tests/tcg/direct_exits.py $candidate
python -B tests/tcg/direct_exits.py $narrow --narrow
python -B tests/tcg/entry.py $candidate --direct --timings direct.csv
foreach ($cache in 1,64,3072) {
    python -B tests/tcg/bench.py $candidate --profile direct-exits --cache $cache --rounds 1 --samples 2
}
```

[direct_exits.py](direct_exits.py) verifies 180 calls and 900 output words per configuration. It rewrites the five branch destinations one at a time, rewrites the caller and repeats in reverse order. A filtered trace checks relinking of every slot and emission of the four direct conditionals for both versions of the caller. The disabled, unpacked, narrow and large-buffer controls must emit none.

[entry.py](entry.py) stops the running guest 64 times and verifies the program counter and register value on a ring with 36 direct branches. The optional timing run alternates order over six pairs, keeping packed mode on in both. For `mixed=0`, selector 0 always takes the branch and selector 1 always falls through. For `mixed=1`, neighboring branches take opposite directions and every pass reverses them. The two selectors start with opposite patterns. Each selector time is the median of three warm trials of 20,971,520 guards. The script checks the guest result and the direct site counts before accepting the measurements.

## Live registers across memory accesses

[Four iOS boots](../phone/KEEP-TEMPS.md) showed no consistent speedup. Keep this option off for ordinary use.

The [Windows x64 experiment](../../native/keep-temps.patch) lets the allocator keep live values in R10 and R11 across scalar guest memory operations. The fast address lookup uses RCX and RDX and the load writes its assigned result register. A miss calls a helper that can overwrite caller-saved registers. Each helper stub saves the live subset in two unused slots at the end of the reserved outgoing call area. The stub restores them after collecting any load result. It never restores over the destination of a load.

This keeps the existing global state synchronization before potential faults. It targets spills and reloads when the translator runs short of registers. A cost is more machine code in the slow path. Paired operations, other helpers and other host architectures retain their previous handling. The switch is off by default.

Run the [focused test](keep_temps.py) against the same developer binary with the runtime libraries on the path. It checks individual registers and both store readbacks across ten pairs of cold and warm accesses. The source and destination are on separate pages. Narrow writes must leave the surrounding bytes intact. An instruction trace filtered to the first loop confirms the allocator actually kept values across the initial load and store. A mask of 1 represents R10, 2 represents R11 and 3 represents both. The trace describes emitted code. It does not count runtime hits or misses.

```powershell
python -B tests/tcg/keep_temps.py $candidate
foreach ($cache in 1,64,3072) {
    python -B tests/tcg/bench.py $candidate --profile keep-temps --cache $cache --rounds 1 --samples 1
}
```

The main harness separately checks memory aliases, relinking, indirect control flow and flags at precise faults. Passing synthetic checks cannot establish an iOS speedup.

## Single-bit branches

Read the [generated code sizes and two batches of loop timings](BRANCHES.md) before interpreting the results.

[bit_test.py](bit_test.py) checks all 64 bit positions, both branch senses, forward and backward displacements, isolated and inverted masks and the zero register. Each of 768 cases verifies the branch decision, NZCV and both halves of the input register or stack pointer. The two timed loops rotate a known value and checksum the fall-through additions.

```powershell
python -B tests/tcg/bit_test.py $candidate $candidate --rounds 10 --samples 5 --out branches.json
python -B tests/tcg/bench.py $candidate --profile bit-test --cache 1 --rounds 1 --samples 1
```

Supply the same patched executable twice to isolate the switch, or a pinned reference first for a regression check. The script alternates process order, checks the cold sample, and compares warm process medians with each long-block setting. These loops intentionally concentrate conditional branches. Test real launches separately before enabling the switch.

## Code buffer commitment

The [Windows allocation experiment](CODE.md) keeps the same cache capacity and commits code regions on demand. The `lazy-code` benchmark profile uses four vCPUs on both arms. Only CPU 0 executes the test.

## Return and indirect branch checks

The [combined key experiment](packed/README.md) reduced emitted code size by 0.017% on a short trace and slowed the changing-target benchmark at both cache sizes. It remains separate from the engine.

## Direct memory lookups

The [fixed-table comparison](FIXED.md) separates the size and layout of the translation lookaside buffer from the instructions used to access it. It includes the 29-check memory test, all timing samples and a reproduction command.

## Per-CPU indirect call cache

The [prototype](../../native/dispatch-cache.patch) adds a second lookup for indirect calls with changing destinations. We ran the same native binary with this feature disabled and enabled, with all other experimental switches off. In the result files `upstream` labels the **switch-off control in this binary**. The table shows percentage change in elapsed time, with negative values faster. Each cell also gives the number of faster pairs out of ten.

| Workload | [64 MiB](results/dispatch-final-64.json) | [3072 MiB](results/dispatch-final-3072.json) |
| --- | ---: | ---: |
| Guards | +2.0% (4) | +0.2% (6) |
| Pointers | −0.5% (6) | −28.1% (7) |
| Dispatch | −21.9% (8) | −38.0% (8) |
| Polymorphic | −70.1% (10) | −57.1% (10) |
| Mixed | −32.8% (10) | −30.6% (7) |

17 December 2026, Windows 11, Ryzen 9 9950X3D. The test process and children used the two hardware threads of one physical core on the large L3 group (mask `0x30`). Each process ran four warm samples of 1,048,576 iterations per workload. Host load varied. The pointer loop does not exercise changing call destinations. Its large variation in the second test is one reason to treat timing changes cautiously.

In a separate [instrumented run](results/dispatch-counts.json) the same first 6,291,456 indirect branch events on each side had 2,324,443 and 10 host-address misses. Fills overlap misses. This test deliberately cycles through a small number of targets. It can exaggerate benefits in real iOS apps. The counter run includes instrumentation in generated code and is excluded from timings.

```powershell
python -B tests/tcg/bench.py $candidate --profile local-dispatch --rounds 10 --samples 4 --cache 64
python -B tests/tcg/bench.py $candidate --profile local-dispatch --rounds 10 --samples 4 --cache 3072
python -B tests/tcg/bench.py $candidate --profile local-dispatch --rounds 1 --samples 1 --ibc
python -B tests/tcg/bench.py $candidate --profile local-dispatch --rounds 1 --samples 1 --cache 1
```

## Translation record memory

[arena.py](arena.py) runs a deterministic backward chain of 262,144 ARM additions on the virtual board. It verifies the final sum via the serial port, stops after completion, checks block counts and flushes with QMP, and queries Windows virtual memory allocation sizes for that child process. It rejects ambiguous reservations and checks the number of committed 256 KiB chunks against each expected record size. Run with 64-bit Windows Python and the two trusted builds. The second invocation needs more than 3 GiB of commit headroom.

```powershell
python -B tests/tcg/arena.py $reference $candidate
python -B tests/tcg/arena.py $reference $candidate --cache 3072
```

On the Ryzen 9 9950X3D test PC, both builds reported 262,155 blocks and zero clears in both configurations. Committed record storage fell from 80.25 MiB to 64.25 MiB. The 256 MiB test used 25,234,111 bytes of translated code in each build. With 3 GiB it used 33,557,295 bytes in each. The larger cache includes far-jump stubs. Its size alone cannot prove a jump beyond 2 GiB executed.

In separate comparisons against the previous native build, with experimental switches off, the mixed loop was 7.9% faster with a 64 MiB cache and 14.6% slower with a 3 GiB cache. Four alternating pairs per configuration with three timed samples per process were insufficient to establish a general speed improvement. Toolchain, process layout and host load can affect timings.

## Measured results

The [precise flags patch](../../native/precise-flags.patch) reduced the branch-heavy guards test from **12.305 to 10.157 ms** in one Windows x64 comparison. The candidate finished sooner in all eight pairs. The mixed workload took **34.235 to 35.345 ms**, a 3.2% regression, and finished sooner in only one pair. Keep this option experimental until a phone test establishes its effect on apps and scrolling.

Each column compares the candidate to a fresh reference run using the same pair of executables. Values are percentage changes in median elapsed time. **Negative is faster.** The column links contain all warm samples and the SHA-256 of each tested executable.

| Workload | [Both switches off](results/upstream.json) | [Precise flags](results/split.json) | [TLB index](results/index.json) | [Both switches on](results/combined.json) |
| --- | ---: | ---: | ---: | ---: |
| Guards | +0.1% | −17.5% | +0.4% | −17.4% |
| Pointers | −0.5% | +0.9% | −0.3% | +1.0% |
| Dispatch | −1.7% | +0.1% | −2.1% | +1.0% |
| Polymorphic | −4.9% | +0.8% | +1.7% | +2.1% |
| Mixed | +0.2% | +3.2% | −1.7% | +0.7% |

Even the control with both switches disabled changed by as much as 4.9%. Host scheduling, code layout and compiler profile weights can affect these short tests. The TLB index experiment showed no consistent overall improvement. The mixed case deserves further testing before enabling any switch by default.

The reference and candidate were built locally with MSYS2 CLANG64 from the [pinned QEMU source](https://github.com/atomsprout/qemu-vphone/tree/43f3f0a90adfe98c60248b378664a4117ceb8d24) for vphone-windows v0.5.43. The candidate includes the [native patches](../../native/README.md). No guest graphics workload ran here. The control compares the two different binaries with the same settings. All four comparisons used eight alternating process pairs, four warm samples per process and 4,194,304 loop iterations per sample. All 64 processes passed the five workload checksums, 112 memory checks and 676 condition and exception checks. These results cover this test host only.

## Run

Run these examples from the repository root after extracting and verifying the pinned Windows runtime. Adjust the executable paths to match your local builds.

```powershell
$release = '.build/runtime/bin/qemu-system-aarch64.exe'
python -B tests/tcg/bench.py $release --profile short --rounds 2 --samples 2
```

This quick comparison uses the Windows launcher's current CPU settings as its reference. The second arm disables forward branch chaining. The benchmark clears inherited QEMU and vphone tuning settings in the child environment. Checksums and exception checks are pass/fail gates. Timing varies across hosts.

For a source comparison, [build both executables](../../native/README.md#build-on-windows) from the same source and toolchain with identical options. Run from a shell that can find the matching dependency DLLs. Substitute the correct paths for your local builds. For a same-binary control you can point both arguments to the candidate.

```powershell
$base = '.build/pair/reference/qemu-system-aarch64.exe'
$candidate = '.build/pair/candidate/qemu-system-aarch64.exe'
foreach ($profile in 'upstream', 'split', 'index', 'combined') {
    python -B tests/tcg/bench.py $base --candidate-exe $candidate --profile $profile --rounds 8 --samples 4 --passes 32768 --out ".build/tcg-$profile.json"
    if ($LASTEXITCODE) { throw "Failed CPU comparison for $profile" }
}
```

Run `split` and `index` separately before attributing a change to either patch. The script checks that the candidate includes the requested Lite switch names. That check alone cannot prove the optimized code executed. In particular the indexed path needs host BMI2 support. JSON output preserves every timed sample, switch overrides and executable SHA-256 values without storing local paths. Keep the PC otherwise idle, avoid background builds and repeat runs before drawing conclusions.

| Profile | Change from the reference arm |
| --- | --- |
| `upstream` | No override. Use this to compare two builds at identical settings. |
| `short` | `VPHONE_LONG_TB=0` instead of the launcher's 3. |
| `split` | `VPHONE_LITE_SPLIT_CC=1` in a patched binary. |
| `index` | `VPHONE_LITE_TLB_INDEX=1` in a patched binary. |
| `combined` | Both Lite switches. |
| `no-ibc` | Disable the fork's indirect branch cache. |
| `replace1`, `replace2`, `replace4`, `replace16`, `replace32`, `replace64` | Change the replacement interval for the indirect branch cache from 8. |
| `flags` | Negative control for the upstream experimental `VPHONE_FLAGS=1` path. On the pinned v0.5.43 binary this fails the saved-flags check described below. Leave it disabled for normal use. |

## What runs

The generic Arm `virt` board allows a tiny test program to execute without boot ROMs. The `cortex-a76` CPU shares the absence of branch target identification with the fork's [apple-gxf model](https://github.com/atomsprout/qemu-vphone/blob/43f3f0a90adfe98c60248b378664a4117ceb8d24/target/arm/cpu64.c#L747-L779). This matters because the [indirect branch cache](https://github.com/atomsprout/qemu-vphone/blob/43f3f0a90adfe98c60248b378664a4117ceb8d24/target/arm/tcg/translate-a64.c#L1058-L1099) is unavailable on the generic `max` CPU with BTI. The guest enables stage-1 translation with a 16 KiB granule, maps its RAM with 32 MiB blocks and writes results to a PL011 serial port.

| Timed case | Instructions exercised |
| --- | --- |
| Guards | Integer mixing with three forward conditional branches and a backward loop |
| Pointers | Paired loads through a shuffled 64 KiB cyclic graph, scratch stores and reloads |
| Dispatch | Indirect calls with a preferred target for each batch, eight handlers on different pages and returns |
| Polymorphic | The same indirect call site with frequent target changes |
| Mixed | Dependent loads, branch-based target selection, indirect calls, arithmetic, stores and reloads |

Each process runs one discarded warm-up followed by the requested timed samples. The guest reads its virtual counter immediately before and after each workload. UART output, process startup and validation are outside the measured interval. The host recomputes results independently with Python integers and checks **every** sample including warm-up. Run order alternates by process pair. The reported value is the median of the process medians, and the delta is the percentage change in elapsed time. Lower is faster. Host scheduling and thermal variation still affect the values.

## Correctness gates

After timing, every process checks 112 memory results, 192 direct and 288 indirect results after code changes, and 676 condition and exception results.

- The guest rewrites an aligned ADD instruction 32 times, cleans the data cache, invalidates the instruction cache and executes the required barriers. Each version runs three times from each of two paths, a call from a different page and a backward jump from the same page. The host checks every result to catch stale links.
- A single indirect call rotates between a stable target, a rewritten instruction and another function 4 MiB away. The last two have matching hash indices and different results. With `--cache 1` the test walks a chain of 16,384 distinct blocks between rewrites to put pressure on the 1 MiB cache. These tests run on one vCPU. They leave concurrent invalidation and partial recycling to separate tests.

- The memory cases cross 16 KiB boundaries with unaligned byte, word and paired operations. Surrounding bytes must survive a paired store. Two virtual addresses 4 GiB apart map to distinct physical RAM with identical low address bits. Alternating reads must return the correct value even when the TLB indices collide.
- The condition matrix compares branch choice and the full NZCV register for 32-bit and 64-bit CMP and ANDS, register and immediate operands, six input pairs, and all fourteen conditional branch codes. High input bits are deliberately nonzero for W-register operations.
- The final two cases enable alignment checking, compare `0x80000000` against 1, take either branch path, then read an unaligned word before the next compare. An EL1 exception handler saves the syndrome and status before it returns. Both paths must report a synchronous alignment fault with carry and overflow set (`NZCV = 0x30000000`). The upstream experimental flags scan loses this state on the pinned build, even though ordinary workload checksums pass.

These are focused single-core translator experiments. They do not reproduce a full iOS guest, real applications, multi-core scheduling, frame pacing, boot latency or graphics. A shorter guest loop alone cannot establish an iOS speedup.
