# Does reducing transparency help Settings scroll?

**Leave the appearance up to the user.** On this phone, enabling Reduce Transparency left the most repeatable pause intact. It also made a shorter return more likely to pause. We restored the original setting and visually confirmed the translucent Search bar returned.

This tests a built-in iOS appearance preference in the public Preview 6 launcher. It does not use a different renderer or a custom CPU build. We wanted to know whether the [pause near the top of the list](BOUNDARY.md) depended on the translucent interface.

## 96 short swipes

Each row compares eight trials per setting. The gap columns are medians of the worst presentation interval around the scheduled return. Each pause count is the number of trials with a gap of at least 50 ms. The 160 ms hold before moving makes the final two paths return at the same time.

| Start | Travel | Hold | Normal gap (ms) | Reduced gap (ms) | Normal pauses | Reduced pauses |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Top | 34% | 0 ms | 17.21 | 38.89 | 0/8 | 1/8 |
| Top | 34% | 160 ms | 16.50 | 64.33 | 1/8 | 7/8 |
| Top | 42% | 0 ms | 77.16 | 76.38 | 8/8 | 8/8 |
| Inset | 34% | 0 ms | 34.95 | 33.75 | 0/8 | 1/8 |
| Inset | 34% | 160 ms | 33.11 | 33.35 | 0/8 | 0/8 |
| Inset | 42% | 0 ms | 32.08 | 33.97 | 0/8 | 0/8 |

The delayed short swipe is the clearest change. Starting at the top, its median worst interval was 19.39, 56.63, 68.26 and 16.10 ms over the four passes. The effect reversed when we restored the original appearance. The same path farther down the list stayed below 50 ms on every attempt.

Overall, 9 of 48 trials paused in the original appearance and 17 of 48 with reduced transparency. These numbers describe one Settings screen on one machine. Changing the preference can change layout, composition and how much content is visible. The test cannot isolate a single visual effect or predict another app's behavior.

## Eight continuous drags

Each cell covers one 12-second drag. These counts include every complete presentation interval of at least 50 ms, including gaps outside the return window. All 8,448 short-swipe moves and all 7,200 continuous-drag moves were sent.

| Pass | Reduce Transparency | Top gaps | Longest top gap (ms) | Inset gaps | Longest inset gap (ms) |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | Off | 11 | 88.26 | 0 | 44.35 |
| 2 | On | 12 | 79.30 | 3 | 270.34 |
| 3 | On | 12 | 76.54 | 0 | 43.00 |
| 4 | Off | 12 | 78.95 | 0 | 35.01 |

All four top drags included 11 long gaps crossing a direction change. Each also ended with a partial interval over 50 ms, excluded from the counts. Pass 2's inset drag had three unusually long gaps of 135, 270 and 149 ms. They did not recur on pass 3. Translation cache counters showed no clear during any of the eight drags.

## How to reproduce it

Use [Preview 6](https://github.com/mazen320/vphone-lite/releases/tag/v0.2.0-preview.6), a dedicated test phone, and the [Vulkan timing layer](README.md). In iOS open Settings → Accessibility → Display & Text Size. Record the original Reduce Transparency value, verify each switch change and return to the main Settings list before the next run. A status bar tap only scrolls the current pane. Check the list and the appearance of the floating Search field. Restore the original value after testing.

We used one boot and ran four passes in order with the switch off, on, on and off. We checked visually that the background behind Search changed and then returned to its original appearance. We did not navigate away between the two middle passes. The repeated swipes within a boot are correlated and other iOS work can change over time.

For each pass, choose a fresh prefix and use the pinned upstream checkout in `$source`. Keep the raw reports private. The [short swipe driver](BOUNDARY.md) includes a warm-up and checks all six combinations of path, initial hold and starting position in alternating order. The long drags each reverse direction every 500 ms. Neither test uses feature-specific input adjustments.

```powershell
$p = 'appearance1'
python -B tests/frames/boundary.py --checkout $source --vm $phone --delay --activity --repeats 4 --out "$p-returns.csv"
python -B tests/phone/measure.py --checkout $source --vm $phone --apps 0 --order 0 --seconds 12 --clocked --frames --position top --jit --settle 0 --out "$p-top.json"
python -B tests/phone/measure.py --checkout $source --vm $phone --apps 0 --order 0 --seconds 12 --clocked --frames --position inset --jit --settle 0 --out "$p-inset.json"
```

In the [short swipe data](appearance-returns.csv), group by `reduced`, `position`, `turn_ms` and `lead_ms`. A value of 1 means Reduce Transparency was on. For each trial, `queue_worst_us` measures the largest complete interval between Vulkan presentation calls starting from 200 ms before to 160 ms after the scheduled return. Divide by 1,000 for milliseconds. The [long drag data](appearance-drags.csv) use the same pass numbers and report complete interval statistics separately from the first and last partial intervals. These are host measurements. They cannot distinguish repeated pictures or establish physical display latency.

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · 144 Hz desktop · iOS 27.0.1 · iPhone 16 · 860 × 1864 at 60 Hz · Standard graphics · 4 GiB guest · eight application CPUs plus SEP · 2 GiB translation cache · 96 MiB L3 group · upstream 0.5.50
