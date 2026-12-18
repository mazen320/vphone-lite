# How much of a relaunch goes into translating new code?

**New translation time is small on this warm phone.** From the first screen change to recognizable app content, the median interval was 2.572 seconds. The median summed time for completed code generation across application CPUs was 4.144 milliseconds. It reached 21.184 ms in the slowest such generation interval. The busiest translating CPU accounted for a median of 1.180 ms. Improving the compiler's throughput alone has little room to speed up these relaunches.

The question for the next experiment is which work dominates while the CPUs are **executing previously translated code**. The measurements do not break that work down by operation or guest service. Booting a new VM, installing software, opening apps for the first time and recovering from a translation-cache clear are different workloads.

The [instruction sampling follow-up](TRAFFIC.md) reports how often the profiler observed reads and writes to emulated registers while the apps opened.

## Evidence

18 December 2026 · Windows 11 x64 · Ryzen 9 9950X3D · 64 GB · RTX 3080 · iPhone 16 · iOS 27.0.1 · 4 GiB guest · eight application CPUs and SEP · 2 GiB translation cache.

We launched three apps six times each on one dedicated phone after settling, a calibration and a warm-up for each app. All 18 launches reached recognizable content and 17 confirmed the next input. One Notes menu tap with the larger cache group was unconfirmed. The [54 exported phases](results/translation.csv) preserve that miss. The [120-launch study](APPS.md) used a different engine without these probes and is reported separately.

Each row gives the median over three launches. Measurements cover the interval after the first visible transition and before recognizable content. Generation and barrier times sum elapsed times across all application CPUs. The last two columns describe a queue observation and the count of fallback requests. Medians are taken independently.

| App | CPU placement | Interval, s | Application CPU, s | New translation calls | Generation, ms | Barrier, ms | Empty polls | Fallbacks |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Settings | Windows | 4.512 | 10.062 | 145 | 5.010 | 93.624 | 2,541,075 | 2 |
| Settings | 96 MiB L3 | 3.534 | 6.938 | 988 | 8.962 | 61.022 | 1,523,966 | 5 |
| Calendar | Windows | 2.556 | 6.656 | 2,112 | 14.808 | 59.177 | 1,671,291 | 2 |
| Calendar | 96 MiB L3 | 2.011 | 5.562 | 367 | 4.186 | 48.611 | 1,331,505 | 2 |
| Notes | Windows | 2.627 | 7.609 | 45 | 1.546 | 75.984 | 2,153,940 | 4 |
| Notes | 96 MiB L3 | 2.208 | 6.219 | 48 | 1.365 | 54.084 | 1,500,370 | 2 |

The earlier interval from pressing the icon to the first screen change also varied. The median summed generation time there was 0.989 ms and the largest was 69.831 ms. For the two intervals together, summed generation time across all 18 attempts was 200.247 ms, compared with 72.472 seconds of elapsed intervals.

## CPU synchronization

A virtual CPU changing memory mappings may need other CPUs to finish invalidating old address translations. The mode 2 barrier checks the local queue for work during that wait. Between the first screen change and content there were 159,828 measured barriers across all launches, with 57 fallback requests. Of 32,092,898 polls just before entering the queue drain, 32,087,443 observed an empty queue. Work can arrive between that observation and acquiring the lock.

The median per-launch sum inside these barriers was 61.133 ms. The busiest single CPU spent a median 11.403 ms there. Making an empty poll cheaper could reduce lock traffic while leaving the overall wait unchanged. Keep the synchronization semantics intact. Any future change needs a separate test for concurrent queued work, exclusive work, cache invalidation and shutdown.

## What the counters mean

The probe times completed calls, including waiting and descheduling. A call crossing a boundary counts when it finishes. Nonlocal exits are excluded. Sums overlap across CPUs and cannot be subtracted from elapsed time to infer the cost of everything else. The barrier timer excludes the initial local flush and any subsequent execution of a deferred fallback. The Windows thread CPU values count scheduled CPU time and have coarser resolution. Instrumentation itself has a cost, especially inside a spin loop.

Use the [developer measurement procedure](README.md#measuring-translation-during-an-app-launch) with the Compact engine, fixed lookup and lazy commitment off, the version 2 Vulkan layer, renderer markers on and `VPHONE_TLB_BARRIER_STATS=1`. Use `--order 011001` for Settings and Notes, and `--order 100110` for Calendar. Wait 180 seconds after device readiness before starting the series. Each tap follows termination of that app. Keep the OS and code caches warm.

Local developer executable SHA-256 `52543705a7d4c33309802a960e55614ee42a8e871282e25c6b40d0eb1673b27c`. The [source patches](../../native) reproduce the measured changes. Rebuilding with different profile data or tools can change the binary. The code generation smoke test completed 4,107 translations on CPU 0 with the other three CPUs idle. Isolated ARM64 regression checks passed at 64 and 3072 MiB. The instrumented phone shut down normally.
