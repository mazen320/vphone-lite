# Native CPU and graphics experiments

The default Lite package keeps the verified upstream executable. This directory builds a second executable from the same pinned sources for controlled comparisons. The candidate always uses compact translation records on native Windows x64. Its remaining experiments are independent switches. Both engines use the official runtime for libraries, scripts and firmware configuration.

| Patch | Switch in the candidate process | What changes |
| --- | --- | --- |
| [Compact translation records](compact-tb.patch) | Select **Compact** in a native build | Pass a jump destination directly to the x64 patcher. The 64-byte aligned storage per translated block drops from 320 to 256 bytes. |
| [Longer ARM64 blocks](longer-blocks.patch) | `VPHONE_LITE_SIDE_EXITS=4` or `5` with `VPHONE_LONG_TB=3` | Reuse unclaimed terminal jump slots for extra forward branches. [Checks and measurements](../tests/tcg/LONGER.md). |
| [Preserve direct jumps](linked-exits.patch) | Add `VPHONE_LITE_LINKED_EXITS=1` to the five-exit experiment | Retry with three exits if an extra exit would lose a direct or checked link. Test builds only, disabled for plugins. |
| [Same-page PC](page-pc.patch) | `VPHONE_LITE_PAGE_PC=1` | Skip redundant program-counter updates on linked user-mode jumps. See [checks and timings](../tests/tcg/ENTRY.md). |
| [Packed exits](packed-pc.patch) | `VPHONE_LITE_PAGE_PC=packed` | Move the fallback PC calculation into the dispatcher and store five offsets in an unused field. [Size and timing checks](../tests/tcg/ENTRY.md#packed-exits). |
| [Return unused record pages](trim-records.patch) | `VPHONE_LITE_LAZY_CODE=trim` and `VPHONE_LITE_TRIM_RECORDS=1` in a lazy code build | Keep up to 16 MiB of committed record pages after a full clear. [Constraints and verification](../tests/tcg/CODE.md#returning-record-pages-too). |
| [Direct conditional exits](direct-exits.patch) | `VPHONE_LITE_DIRECT_EXITS=1` with `VPHONE_LITE_PAGE_PC=packed` | Link an eligible x64 conditional jump straight to the next block. Requires the Compact 256-byte layout and at most 2 GiB of code address span. [Scope and checks](../tests/tcg/README.md#direct-conditional-exits). |
| [Keep live registers](keep-temps.patch) | `VPHONE_LITE_KEEP_TEMPS=1` | Preserve R10 and R11 across fast scalar memory operations. Save their live values in the cold helper path. [ARM64 checks](../tests/tcg/README.md#live-registers-across-memory-accesses). |
| [Short Windows waits](precise-wait.patch) | `VPHONE_LITE_PRECISE_WAIT=1` | Add a one-shot timer to the existing event wait for fractional millisecond deadlines below 20 ms. [Wait checks](../tests/tcg/precise_wait.c). |
| [Interrupt poll](fold-poll.patch) | `VPHONE_LITE_FOLD_POLL=1` | Compare the interrupt counter directly in memory on x64. Preserve every interrupt check. |
| [Indirect call cache](dispatch-cache.patch) | `VPHONE_LITE_DISPATCH=1` | After a single-target cache mismatch, check a small per-CPU table for a previously verified destination. |
| [Single-bit branches](bit-test.patch) | `VPHONE_LITE_BIT_TEST=1` | For ARM64 TBZ and TBNZ, let the Windows x64 backend test one bit directly. Preserve the original exit paths and guest flags. See the [checks](../tests/tcg/README.md#single-bit-branches). |
| [Precise flags](precise-flags.patch) | `VPHONE_LITE_SPLIT_CC=1` | Compare unchanged register operands directly for eligible forward conditional exits. Recompute the architecturally visible NZCV flags on both edges. Ordinary TCG liveness can then eliminate overwritten writes without discarding fault state. |
| [TLB index](tlb-index.patch) | `VPHONE_LITE_TLB_INDEX=1` | On x64 hosts with BMI2, use a rotate and masked 32-bit index. This keeps the dynamic mask, complete address tag comparison and slow path. Experimental benchmark only. |
| [Shader metadata](creation-cache.patch) | `VPHONE_CREATION_CACHE=1024` | Retain up to 1,024 small records in each of two shader metadata caches on Windows. The larger reflection cache keeps the stock limit. |

When testing the branch patch leave `VPHONE_FLAGS` unset. Lite removes that experimental upstream option from the launch environment after reproducing lost fault state. No global setting changes. A release update requires rechecking the TLB size bound, branch operands, exit bookkeeping and cache layout before reapplying a patch.

### Repeated branch coverage

Set `LITE_BUILD_EDGES=1` when building to include the [optional diagnostic](../tests/phone/EDGES.md). For a separate diagnostic launch use `VPHONE_LITE_EDGE_COVERAGE=1` to sample repeatable single exits or `VPHONE_LITE_EDGE_COVERAGE=all` to count eligible visits by exit type. Use `VPHONE_LITE_EDGE_COVERAGE=short` for [one-instruction arithmetic skips](../tests/phone/EDGES.md#counting-short-guards). Keep all three modes off in timed comparisons.

### Memory indexing

For a separate developer build, run `LITE_BUILD_FIXED_TLB=1 bash native/build-pair.sh .build/fixed-pair` from the repository root in MSYS2 CLANG64. This includes [fixed-tlb.patch](fixed-tlb.patch) in the candidate only. Even with the switch off, this binary reserves another 96 KiB of storage per CPU object. Other builds do not include these arrays.

For this build, start with `VPHONE_LITE_FIXED_TLB` unset. Set it to `table` to use embedded 1,024-entry tables and ordinary generated lookups, or `1` to also address the entries directly from the CPU environment. Use a new process per setting. The `info jit` line `Lite TLB mode` reports 0, 2 or 1 respectively. Only ARM MMU indexes 0, 2 and 4 change. The code generator and helpers use the same entries. Flushes still invalidate them and the generated comparison still checks the full page tag, alignment and slow-path bits. No direct pointer to guest RAM is retained across accesses.

Run [the ARM memory checks](../tests/tcg/inline.py) with both `--control off` and `--control table`. The latter isolates the generated lookup from capacity effects. The guest uses 16 KiB translation granules. The generic virt test machine uses 4 KiB target pages in QEMU. The iOS machine uses 16 KiB target pages. One guest page can occupy different slots depending on the offset of each pointer, so chain timings cannot predict iOS performance.

The pinned [TLB bounds](https://github.com/atomsprout/qemu-vphone/blob/43f3f0a90adfe98c60248b378664a4117ceb8d24/accel/tcg/tlb-bounds.h) cap the number of entries at 2^(32 − page bits). With a 32-byte entry and a 16 KiB page, the original shifted address selects input bits 14 through 31 at most. A rotate by 9 wraps low address bits above the largest possible mask. The upper guest address still participates in the tag check. Tests include virtual addresses separated by 4 GiB. There was no consistent overall timing benefit, so this path is absent from launcher controls.

### Code buffer memory

Use `LITE_BUILD_WAKE_TIME=1` and runtime `VPHONE_LITE_WAKE_TIME=1` for the optional [idle CPU wake timer](../tests/frames/WAKES.md). The native smoke test runs `arena.py --wakes` with the two emulator paths. The probe leaves the wait and broadcast operations in place.

Use `LITE_BUILD_TRANSLATION_TIME=1` to build the optional [per-CPU translation timer](../tests/phone/README.md#measuring-translation-during-an-app-launch). It requires a second switch at runtime, `VPHONE_LITE_TRANSLATION_TIME=1`. Use `python -B tests/tcg/arena.py <reference> <candidate> --translations` for a guest code generation smoke test.

The optional [Windows code buffer experiment](../tests/tcg/CODE.md) delays commitment of unused translation regions. Build with `LITE_BUILD_LAZY_CODE=1`. The switch is disabled at runtime unless explicitly requested. The code buffer can still reach its previous size. Keep the launcher memory checks in place.

## Compact translation records

On the pinned native x64 backend, direct jumps store their destination in a displacement or in the far jump's constant pool slot. Five copies in the block record served only to pass the address to the patcher. Removing these five fields saves 40 bytes plus 24 bytes of alignment padding. The original linking locks, invalidation lists, cross-page checks and atomic instruction updates stay in use. Other backends and the interpreter keep their original fields. The native build checks the new structure size at compile time and exposes the stride through `info jit`.

The separate Windows record area grows in 256 KiB steps. Its reservation and the executable cache capacity stay unchanged. This can reduce memory pressure on large workloads. The [controlled tests](../tests/tcg/README.md#translation-record-memory) also measured timing regressions, so the original translator remains the default.

### Narrow links

Set `LITE_BUILD_NARROW=1` to build a separate Windows x64 executable in `narrow/` after the usual pair. It uses [192-byte records](../tests/tcg/NARROW.md) on the tested cache sizes. The script checks the additional layout against the 256-byte candidate and rewrites live ARM64 links in a test guest. To collect packed branch timings from the narrow build use `entry.py --packed --timings <new.csv> --stride 192`. The ordinary candidate and the launcher default remain unchanged.

### Calls with changing destinations

**Compact · Test call cache** asks each virtual CPU to remember 256 recent branch targets in a 2 KiB table. This is experimental. A hit on the original shared slot skips the second lookup. On a mismatch, the extra lookup can avoid a call to the slower helper when a site alternates between targets. The table stores validated single-page blocks. The generated code still checks the executable TLB mapping, full host address, invalidation bit and translation keys. A full flush or partial recycle clears each CPU's table before block memory is reused. Ordinary code invalidation prevents a stale block from matching.

The extra generated instructions cost space even on sites that rarely change destination. Test the same native executable with **Compact · Saves memory** and **Compact · Test call cache** while keeping graphics and CPU placement fixed. Both modes leave the experimental ARM branch rewrite off. See [the CPU tests](../tests/tcg/README.md) for the differences between synthetic and phone workloads.

## Build on Windows

Use an isolated development machine. Allow several GB of scratch space. Install the [upstream prerequisites](https://github.com/atomsprout/vphone-windows/blob/v0.5.50/docs/build.md) including the dated Rust nightly with the Windows gnullvm target. The exact CLANG64 package list is in [native.yml](../.github/workflows/native.yml), including libpng, libjpeg-turbo and SDL2_image. Run inside MSYS2 CLANG64 from the repository root.

```bash
bash native/build-pair.sh .build/pair
llvm-objcopy --strip-debug .build/pair/candidate/qemu-system-aarch64.exe .build/qemu-system-aarch64.exe
```

Use a fresh output directory. The script verifies the release and all three submodule commits, builds the reference, applies the five patches to the scratch tree, builds the candidate and runs deterministic ARM64 checks. Both configurations omit the developer-only symlink tree to avoid requiring administrator privileges. Changed functions can lose their upstream profile weights. Include a control run with all switches disabled. Timings on shared CI runners are diagnostics only.

To package a **local** native preview, use Windows PowerShell from the same repository. Supply only a binary compiled from sources you trust. A digest prevents accidentally substituting another binary after packaging. It does not authenticate the compiler or code.

```powershell
.\build.ps1 -Test -NativeEngine .build\qemu-system-aarch64.exe
```

Extract `dist\vphone-lite-native-x64.zip` in a new folder. The launcher verifies the extra executable against its embedded SHA-256 before each custom launch. Start with **Original** and **Standard** graphics. Select **Compact · Saves memory** to try just the smaller records. **Compact · Test ARM branches** also enables the branch patch. **Extended cache** requests 512 retained Vulkan pipeline variants on either engine and enables the larger shader metadata caches on Compact. **Safe graphics** returns to the original engine. Shut down before switching. Local binaries may embed build paths. Keep them private.

[CPU checks and results](../tests/tcg/README.md) · [Graphics checks and results](../tests/graphics/README.md) · [On-device test protocol](../tests/phone/README.md)

## Source notices

The compact patch modifies the [pinned QEMU fork](https://github.com/atomsprout/qemu-vphone/tree/43f3f0a90adfe98c60248b378664a4117ceb8d24). Its hunks retain the respective source files' copyright and license terms.

The patches carry the licenses of the files they change. The AArch64 translator is [LGPL-2.1-or-later](https://github.com/atomsprout/qemu-vphone/blob/43f3f0a90adfe98c60248b378664a4117ceb8d24/target/arm/tcg/translate-a64.c), the x86 backend retains [Fabrice Bellard's MIT notice](https://github.com/atomsprout/qemu-vphone/blob/43f3f0a90adfe98c60248b378664a4117ceb8d24/tcg/i386/tcg-target.c.inc), and the renderer is [GPL-2.0-or-later or LGPL-3.0-or-later](https://github.com/atomsprout/metal2vulkan/blob/f00c4616077595a321f7b478296a96020a7a5ee9/Cargo.toml). See the individual source trees for full license texts and dependency notices. No third-party emulator binary, firmware or phone data is committed here.
