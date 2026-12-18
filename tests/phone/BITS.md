# Direct bit branches on a running iPhone

**Keep the switch off.** Changing how the translator emits TBZ and TBNZ did not reliably shorten relaunches. The median time ratio across five complete app comparisons was **1.0171**. Only two ratios were below 1, and neither was below 0.97. These results are consistent with small differences in either direction and ordinary run-to-run variation.

18 December 2026 · Ryzen 9 9950X3D · Windows 11 x64 · 64 GB RAM · GeForce RTX 3080 · iPhone 16 · iOS 27.0.1 · vphone-windows 0.5.50 pins

The same private Compact engine was used for all four boots. The reference had the bit-branch switch disabled. The candidate enabled it. This experiment isolates one change and cannot establish a speed advantage over upstream.

## Results

Each app had five attempts. The table shows the median seconds from icon press to recognizable content for confirmed launches. The action column counts confirmed Settings scrolls, Calendar searches and Notes menus. [Per-tap measurements](results/bit-branches.csv) include missing milestones.

| Boot | Bit test | Settings | Calendar | Notes | Actions |
| --- | --- | ---: | ---: | ---: | ---: |
| bit1 | Off | 4.589 | 3.160 | 3.438 | 15/15 |
| bit2 | On | 4.793 | 3.214 | 3.434 | 15/15 |
| bit3 | On | 4.943 | 3.213 | 3.363 | 15/15 |
| bit4 | Off | 4.799 | 3.286 | 3.9705 (4/5) | 14/15 |

The slowest confirmed content time was 5.490 seconds with the switch off and 5.481 seconds with it on. The third Notes tap on bit4 showed no confirmed screen change or content within 20 seconds. The reason is unknown. The test stopped. We verified the emulator was running and used the normal unlock, Home and calibration sequence again for the final two attempts. The three initial records and two follow-ups appear in order. Both follow-ups succeeded. The comparison drops that Notes pair from the ratio, retaining the miss in the counts.

On bit2, Calendar needed two additional preparations. Its first reference was unstable and its next warm-up did not confirm the button. Neither preparation contributed a measured tap. Background CPU use varied substantially, reaching over 90% of the machine outside the emulator during some two-second samples on bit2 and bit4. There were only two boots per condition. The small [branch loop](../tcg/BRANCHES.md) and isolated block sizes are insufficient reasons to change the launcher.

## Repeat

Use the [developer build](../../native/README.md) at b894bc2 with stages, fixed TLB, translation timing and lazy allocation compiled in. Run Compact, 4 GiB guest, eight application CPUs plus SEP, 2 GiB code cache, standard graphics, host 144 Hz and guest mode 860×1864 at 60 Hz. Enable the frame layer, frame statistics and `VPHONE_LITE_STAGES=2`. Leave the other experiments disabled. Set `VPHONE_LITE_BIT_TEST` to 0, 1, 1, 0 on successive boots.

Use [the app protocol](APPS.md) with `--phases --order 11111` for each app, in table order. All scored attempts ran on the CPU group with 96 MiB of L3. Settle for 180 seconds before Settings and zero seconds for Calendar and Notes. Each calibration includes a warm-up outside the scored trials. Restore normal scheduling between series. Follow each app series group with [the scrolling tests](../frames/COMMANDS.md).

```powershell
python -B tests/phone/launches.py tests/phone/results/bit-branches.csv --placement large_l3 large_l3 --pair bit1 bit2 --pair bit4 bit3
```
