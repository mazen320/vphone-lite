# Can a more accurate Windows timer smooth the return swipe?

**Timer callbacks were closer to their deadlines. The repeatable pause was still there.** In all four long swipes from the top of Settings on each boot, we measured a pause of at least 50 ms. The median worst interval was 75.1 ms with the standard wait and 75.6 ms with the experimental wait. Keep the option disabled by default.

The [patch](../../native/precise-wait.patch) adds a high-resolution one-shot timer to the existing Windows event wait when the deadline is a fractional number of milliseconds under 20 ms. Other events can wake the loop first. The original timeout remains in effect. No spin loop or global timer setting is needed. The [native test](../tcg/precise_wait.c) checks the disabled and enabled paths, simultaneous events and fallbacks.

## Timer and presentation measurements

We tested one developer binary on two fresh boots of the same iOS phone, enabled first and disabled second. Each boot covered all 24 gestures and sent all 2,112 moves. Each gesture has one fixed 120 ms return window. We took the median of the callback errors inside each such window, then the median of those 24 numbers. Positive error means late on QEMU's virtual clock.

| Wait | Recorded callbacks | Median error | Latest callback | Pauses ≥50 ms | Longest gap |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Standard](irq-off.csv) | 2,093 | 381 µs | 1.984 ms | 5/24 | 87.1 ms |
| [Experimental](irq-on.csv) | 2,458 | 220 µs | 1.282 ms | 4/24 | 77.2 ms |

Median callback lateness fell by 42.2%. Match gestures by trial, position, duration and hold. The experimental run had less median lateness in 23 of 24 matches. Only 11 of 24 had a shorter worst presentation gap. All these trials share just two boots. There is no basis here for a game frame rate claim.

Each cell below shows the median worst gap in milliseconds for four swipes. Gap selection uses the broader window around the scheduled return defined in [the interrupt test](IRQ.md). The fifth standard pause occurred in one long inset trial.

| Position | Path | Hold | Standard | Experimental |
| --- | ---: | ---: | ---: | ---: |
| Top | 34% | 0 ms | 18.85 | 19.88 |
| Top | 34% | 160 ms | 15.70 | 15.99 |
| Top | 42% | 0 ms | 75.09 | 75.56 |
| Inset | 34% | 0 ms | 34.52 | 33.48 |
| Inset | 34% | 160 ms | 33.64 | 36.38 |
| Inset | 42% | 0 ms | 34.36 | 28.40 |

Even with the timer enabled the four top pauses each contained 63–65 ms without a new graphics queue notification attempt. See the [enabled](irq-on-stores.csv) and [disabled](irq-off-stores.csv) write traces. These host timings measure Vulkan calls and queue activity. They cannot report when a distinct image was physically visible. We did not measure power consumption or time spent arming timers.

## Reproduction and limitations

Use the [interrupt test](STAGES.md#measure-virtual-timer-and-graphics-interrupts) and start the developer engine with `VPHONE_LITE_PRECISE_WAIT=1` for one boot and `0` for the other. Keep recording destinations separate. We used version 4 stage timings, graphics store and interrupt probes, the Vulkan timing layer and `--activity`. The memory trimming experiment was off for both boots. Verify the workload again in reverse order before considering a default change.

Both phones needed a second wake sequence before the first measured gesture. On the first boot the display locked before Settings opened. We added a check after the settling delay. On the second boot that check stopped preparation when it could not confirm an unlocked screen. We explicitly confirmed wake and started preparation again on each boot. No measured gestures were retried. Both phones shut down normally.

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · 144 Hz desktop · iPhone 16 · iOS 27.0.1 · 860 × 1864 at 60 Hz · Standard graphics · 4 GiB guest · eight application CPUs plus SEP · 2 GiB translation cache · 256-byte records · 96 MiB L3 group

Run this from the repository root to reproduce the timing comparison from the reduced measurements without a phone.

```powershell
@'
import csv, statistics
def read(mode):
    with open(f"tests/frames/irq-{mode}.csv", encoding="ascii") as f:
        rows = [r for r in csv.DictReader(f) if r["window"] == "return"]
    key = lambda r: (r["trial"], r["position"], r["turn_ms"], r["lead_ms"])
    data = {key(r): (float(r["late_p50_ns"])/1000, int(r["gap_us"])/1000) for r in rows}
    assert len(rows) == len(data) == 24
    print(mode, statistics.median(t for t, _ in data.values()), sum(g >= 50 for _, g in data.values()))
    return data
off, on = read("off"), read("on")
assert off.keys() == on.keys()
print("Shorter intervals", sum(on[k][1] < off[k][1] for k in on))
print("Lower timer error", sum(on[k][0] < off[k][0] for k in on))
'@ | python -B -
```
