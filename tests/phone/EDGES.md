# Do relaunches repeat the same forward branches?

This developer probe measures how often a conditional exit that dominated one workload is taken again during the next. It covers user-mode ARM64 execution across the guest, including background work. It does not estimate elapsed time saved.

## How the counts work

The [probe](../../native/edge-coverage.patch) samples approximately one in 1,024 eligible user-mode translation blocks at translation time. A selected block receives an entry counter and a counter for each eligible conditional exit, up to five. Ordinary unsampled blocks receive no extra generated instructions. Each virtual CPU has private counters. After pausing, the monitor sums them across the application CPUs, excluding SEP. It reports totals only. The implementation stores neither guest addresses nor instruction bytes in the counter table.

A candidate exit must be a forward conditional branch or fall-through that uses a direct jump on the same page. Calls, backward jumps, unchecked lookups and cross-page branches do not qualify. An entry count includes the other outcomes, including exceptions. With at least 32 entries and 95% taking one eligible exit, the probe predicts that exit for the next window. Each window scores the previous predictions before learning new ones.

- **Coverage** is the fraction of sampled entries in the next window that had a prediction.
- **Accuracy** is the fraction of those predicted entries taking the predicted exit.
- **Hit share** is successful predictions divided by all sampled entries in that window.
- **Concentration** matters. Divide `top` by `entries` to see how much one sampled block contributed.

Entry counts weight hot loops heavily. A large number of visits to a few blocks is weak evidence for other code. Use multiple independent boots to change the cohort. The measurements concern one branch at a time. They cannot establish a stable chain of several blocks, how much work spans a branch, or the share of total CPU time.

## Verify the probe before testing iOS

In MSYS2 CLANG64 build the [native pair](../../native/README.md) with `LITE_BUILD_EDGES=1`. The [standalone ARM64 test](../tcg/edge_guest.py) runs as part of that build. It starts with an EL1 handshake and executes 262,144 conditional guards in EL0, each visited 40 times in each of four windows. The second window repeats the first, the third reverses every branch and the fourth repeats the new direction. The test checks each guest checksum and expects 100%, 0% and 100% accuracy. A 1 GiB translation cache keeps all three paths for each guard resident. An earlier 256 MiB trial cleared the cache during the reversal and the probe rejected that comparison.

## Run the phone test

1. Use a dedicated [test phone](README.md) with the verified native build. Set `VPHONE_LITE_EDGE_COVERAGE=1` for this launch only. Select Compact and keep the ordinary three-exit setting. Confirm the process, phone, input positions and placement. The probe adds about 770 KiB per virtual CPU and some translation and execution work. Do not use this run for latency comparisons.
2. Run [tap.py](tap.py) with the usual arguments and `--order 0000 --edges`. It briefly pauses and resumes the guest after the warm-up and each complete cycle. A cycle includes going Home, terminating the app, tapping its icon, waiting for recognizable content and attempting the first action. It also includes idle time and checks between cycles. Run each app separately.
3. Use `python -B tests/phone/edges.py --cycles private.json --out aggregate.json` for one app. Four complete cycles give three overlapping comparisons. The first cycle supplies training for the second. A cleared translation cache invalidates both windows crossing that boundary. Unconfirmed content or input prevents scoring the series. Individual reports contain a local session tag. Keep them private.
4. For a different workload, capture three marks with `python -B tests/phone/edges.py --vm $vm --checkout $checkout --out start.json`, using fresh paths before, between and after two repeats. Score with `python -B tests/phone/edges.py --compare start.json train.json score.json`. The probe rejects stale marks, an exhausted 16,384-row table or a cache clear between these marks. Begin a fresh session if the table fills.
