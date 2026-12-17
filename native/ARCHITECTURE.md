# Faster full-system iOS on Windows x64

**Proposal for Ryzen and other x64 hosts.** Keep the local iOS kernel, frameworks, services and device models. Test two independent changes to reduce the delay between a tap and the next visible frame. Both proposals need on-device evidence.

## Where time goes

On the Ryzen, [18 warm app relaunches](../tests/phone/GENERATION.md) showed a median of 4.144 ms of completed translation work across application CPUs between the first change and recognizable content. That interval lasted a median 2.572 s. Focus the next CPU experiment on execution of existing code. In [eight instrumented drags](../tests/frames/HID.md), the virtual touchscreen supplied changing positions during all 370 long presentation gaps. Check when the guest image changes before adjusting input frequency.

During [tap launches on upstream’s Intel test PC](https://github.com/atomsprout/vphone-windows/blob/v0.5.50/docs/benchmarks.md#opening-an-app-by-a-tap), executing translated code accounted for 62% of busy CPU time. Generating translations accounted for 1%. Halving software TLB fills did little for launch time. The [pinned ARM translator](https://github.com/atomsprout/qemu-vphone/blob/43f3f0a90adfe98c60248b378664a4117ceb8d24/target/arm/tcg/translate-a64.c) already follows forward branches, caches indirect targets and predicts returns. Lite’s [branch experiment](../tests/tcg/README.md#measured-results) cut one synthetic loop’s elapsed time by 17.5% while the mixed case took 3.2% longer. Profile the target machine before choosing an optimization.

## A second tier for frequently repeated paths

1. **Measure coverage first.** Sample transitions between translated blocks per virtual CPU. Estimate how much execution falls on short, predictable paths during launches and scrolling. Use [indirect branch and return counters](https://github.com/atomsprout/qemu-vphone/blob/43f3f0a90adfe98c60248b378664a4117ceb8d24/accel/tcg/cpu-exec.c#L492-L653) in separate diagnostic runs. Stop if the predicted savings cannot cover profiling and compilation.
2. **Start small.** Keep ordinary QEMU TCG for first execution. Recompile only stable user-mode paths within one executable page, initially up to four blocks. Keep intermediate values in registers. Limit compiler time and code bytes. Suspend promotion when interactive work falls behind.
3. **Preserve guest state.** Retain QEMU’s memory permission, fault, interrupt and invalidation checks. At each possible fault or side exit, recover the exact guest PC, registers and NZCV flags. On a failed guard, resume ordinary TCG at the first unexecuted instruction. Discard optimized code when its source or translation context changes.
4. **Test against the reference.** Extend the [ARM64 checks](../tests/tcg/README.md) with forced exits, code modification, interrupts and concurrent invalidation. Reject any state divergence before timing.

## Schedule graphics work around interaction

[Reims already persists pipeline descriptors](https://github.com/atomsprout/reims-vgpu/blob/7364ce66cae9936b04e673a6d797277426669a59/crates/reims-vgpu-vulkan/src/records.rs). Metal2Vulkan [replays them asynchronously](https://github.com/atomsprout/metal2vulkan/blob/f00c4616077595a321f7b478296a96020a7a5ee9/crates/metal2vulkan-runtime/src/warm/pass.rs) with [lower compilation priority](https://github.com/atomsprout/metal2vulkan/blob/f00c4616077595a321f7b478296a96020a7a5ee9/crates/metal2vulkan-runtime/src/pipeline/budget.rs). Measure foreground waits and which warmed pipelines are used. Prioritize frequently needed descriptors, pause new speculative work during long frames and resume when idle. Preserve build-specific shader caches and normal on-demand compilation. Compare cold and warm starts separately.

## Decision and boundaries

Alternate [real-phone runs](../tests/phone/README.md) on the same host with each change alone, together and disabled. Supplement the existing scripted launches with actual icon taps and per-frame presentation timestamps. Compare tap-to-first-frame latency, longest gap, p95 frame time, failures, CPU seconds and peak memory. Adopt a change only if gains repeat beyond control variation without worsening stalls or correctness.

A [compatibility layer](https://github.com/atomsprout/vphone-windows/blob/v0.5.50/docs/research-ipa-compat-layers.md) would target individual apps and require matching framework and service behavior. Ryzen virtualization cannot execute ARM64 instructions directly. [Native ARM execution](https://github.com/atomsprout/vphone-windows/blob/v0.5.50/docs/ROADMAP.md) requires an ARM host and separate validation of the hypervisor and Apple-specific CPU features.
