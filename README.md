# vphone lite

A smaller Windows launcher for [vphone-windows](https://github.com/atomsprout/vphone-windows). Check your PC, open an existing virtual phone, or set up a new one with a guided installer.

**[Download for Windows x64](https://github.com/mazen320/vphone-lite/releases/download/v0.2.0-preview.6/vphone-lite-windows-x64.zip)** · [Release notes and SHA-256](https://github.com/mazen320/vphone-lite/releases/tag/v0.2.0-preview.6) · [Windows tests](https://github.com/mazen320/vphone-lite/actions/workflows/windows.yml)

**Preview 0.2 is unsigned.** We created an iPhone 16 in WSL, booted iOS 27.0.1 and tested app launches and scrolling on one Windows 11 PC with a Ryzen 9 9950X3D and an RTX 3080. The first boot took about 11 minutes. [Test coverage and limits](TESTING.md). Back up your phone before trying the preview. No Apple software or phone image is included.

## Getting started

1. Extract the **whole ZIP** to a folder you trust. Keep the two EXE files and the `maker` folder together. Open **VPhoneLite.exe**.
2. Select **Check this PC**. Aim for Windows 11 x64, at least 16 GB of memory, an SSD and a Vulkan-capable graphics driver. The check can detect driver features but cannot guarantee the phone will render.
3. Pick a path below. You can also choose **Runtime** to prepare the emulator separately or use an existing copy of the [exact v0.5.50 installer](https://github.com/atomsprout/vphone-windows/releases/tag/v0.5.50).

### I already have a phone

The launcher saves up to six recent folder paths locally. Choose a row to review settings. The × beside a phone removes its shortcut and leaves all files in place. A phone on a disconnected drive stays in the list. Reconnect its drive before opening it.

Shut down the phone before backing it up. Drop a phone folder onto **Phones** or click **Open a phone folder**. Select the folder containing `Disk.img`, `config.plist`, `ecid`, `nvram.bin` and the boot files. A disk image alone is insufficient. Choose a trusted local folder without square brackets. Review the graphics and memory settings, then launch. **WSL is unnecessary for this path.** The emulator will write to the selected phone.

Start with **Memory profile → Automatic**. Lite compares free RAM and the amount of memory Windows can still commit against the estimated launch budget. It chooses a 2–8 GiB translation cache in 1 GiB steps. On PCs with up to 16 GB of RAM, if both readings are available and either falls below the 13.5 GiB budget for an 8 GiB phone, Automatic selects a **4 GiB phone** with a 2 GiB cache. This smaller phone is experimental. Apps can reload sooner.

Check the phone size on the launch screen. Automatic checks memory again just before launch and can reduce either allocation. It never increases either beyond what you reviewed. If available RAM or Windows commit headroom is still below the estimate, Automatic pauses before starting the emulator. Close unused apps and choose **Recheck and launch**. **Launch anyway** accepts the risk of a failed launch or a slow PC for this attempt only. Manual profiles keep their warnings and launch directly. The session page confirms which sizes Lite requested. If the selected profile still looks tight, close unused apps. Hover over the warning or focus **Memory profile** and press **F1** for the memory readings.

| Manual choice | Phone memory | Translation cache |
| --- | ---: | ---: |
| 8 GiB phone | 8 GiB | 2 GiB |
| 4 GiB phone (test) | 4 GiB | 2 GiB |
| Original | 8 GiB | Chosen by vphone-windows |

An explicit choice stays in effect even under pressure. Shut the phone down before changing settings. The graphics memory backend shares the guest allocation. A smaller translation cache can introduce pauses when the emulator has to rebuild code.

With a 2 GiB cache, Lite estimates 13.5 GiB for the usual phone and 9.5 GiB for the smaller one. Each estimate includes guest memory, the cache, an allowance of 75% of the cache for translation records and 2 GiB of headroom. Actual usage varies. The [iOS memory trials](tests/phone/MEMORY.md) ran on a 64 GB PC. Physical 16 GB testing is still needed.

The [developer engine](tests/phone/RECLAIM.md) can return unused translation memory to Windows. In four short matched boots, average physical memory use fell by 509 MiB. The public preview still uses the original engine. See the [frame timing study](tests/frames/FLOW.md) for results at different scroll positions.

### Test a game

On a running phone, press **Ctrl + I** to install a compatible unencrypted iOS device build that you own or have permission to test. For Unity Web builds, the [game testing guide](tests/games/README.md) includes a local Safari runner. It also includes Orbit, a small native game for checking touch input and 60 or 120 Hz timing. The tools live in the source checkout. See [how Orbit ran on Lite and upstream](tests/games/Orbit/WINDOWS.md).

### If the phone window is black

The window can be black before the Apple logo appears. Give the phone time to boot, especially on the first start. If the toolbar reports **Locked**, click the phone window and press **Ctrl + H** to unlock. **Ctrl + L** locks or wakes the phone.

If the window stays black after boot, use **Phone → Shut down** and try **Safe graphics** on the next launch. [What we saw in the display tests](tests/frames/PACING.md#separate-visual-checks).

### Smoother scrolling and app switching

In a [direct comparison with upstream](tests/phone/WINDOWS.md), Preview 4 took **19.3% less time** to show app content across six comparisons on the Ryzen 9 9950X3D. Scrolling within Settings showed far fewer long pauses away from the top of the list. Pauses near the top persisted. Both sides used 8 GiB guest RAM. Results depend on your PC and workload.

Start with **Standard** graphics. Turn on **Show frame rates in this launcher** to see how often iOS updates its display, how often Windows presents a frame and the longest gap in the last interval. A still screen can show zero. Wait a few minutes after first boot for indexing to settle before comparing modes.

If the same animation keeps stuttering, try **Extended cache**. It retains up to 512 released Vulkan pipelines for reuse, which costs memory. **Safe graphics** works around some driver incompatibilities. Shut down the phone between comparisons. No profile changes your system-wide graphics settings.

If you see **Keep the phone on the CPU cores with more L3 cache**, try it with Standard graphics first. Lite preselects it only on a Ryzen 9 9950X3D with 16 physical cores detected and 16 hardware threads in the larger cache group. In [120 launches](tests/phone/APPS.md) on that PC, the median reduction in time to recognizable content was 19.6% across app and boot comparisons. Some follow-up actions were unconfirmed. See also the [earlier scrolling tests](tests/phone/RESULTS.md). Uncheck it to use normal Windows scheduling. Other workloads may benefit from more cores.

[Direct Settings icon tests](tests/phone/TAPS.md) on the 9950X3D also favored the larger cache group. In the 4 GiB profile with the original engine, recognizable Settings content appeared in 3.90 seconds with this placement and 4.69 seconds under normal scheduling. The experimental engine took 4.09 seconds with the same larger group.

On eligible processors with two groups of six physical cores, **Use six guest CPUs on the cores with more L3 cache** is optional. When enabled, Lite assigns six virtual CPUs so the guest fits in the chosen group. If another program already limits the launcher to a subset of processor cores, Lite counts the available physical cores on supported non-hybrid systems. Four cores with eight hardware threads then get four guest CPUs. [Timing results and hardware limits](tests/frames/RESULTS.md).

### I need a new phone

Read [WSL setup](#wsl-setup) first. Choose **New phone**, select a model and check both folders before starting. The iPhone 16 preset has the lowest display workload of the three presets. Use a new, empty phone folder on a fixed local drive. You can place the builder on another drive. Keep its location for future builds.

- Allow several hours. Expect about 13–14 GB of firmware downloads depending on the model, plus Ubuntu and build tools. Only use software you have permission to use.
- A fresh builder needs an initial 80 GiB allowance. The phone needs 32 GiB on sparse NTFS or 70 GiB elsewhere. On a single drive that means **112 GiB or 150 GiB free to start**. Those are planning thresholds. Actual peak use varies, and the disk can grow to 64 GiB. The maker checks again before copying.
- Use **Cancel** and wait for setup to stop. **Continue setup** reuses completed builder steps. Interrupted copies restart from the local build. Setup keeps its workspace for retries.

## WSL setup

New phone creation uses an up-to-date [Windows Subsystem for Linux](https://learn.microsoft.com/en-us/windows/wsl/install) with WSL 2 and hardware virtualization enabled. It needs at least 10 GiB available inside WSL. On a 16 GB PC the default limit may be too low. Review [Microsoft's WSL memory settings](https://learn.microsoft.com/en-us/windows/wsl/wsl-config) and leave enough memory for Windows. Lite leaves global settings alone.

Starting creation installs a dedicated Ubuntu 26.04 distribution called `vphone-lite-make`. Its Linux build user has passwordless sudo inside that distribution. The maker downloads tools and firmware, runs the upstream setup workflow, and stops its own distribution. Keep the builder private. Lite does not unregister it or delete its cache. See [how creation, storage checks and recovery work](maker/README.md).

## What gets smaller

The launcher ZIP is about **231 KiB**. On first use it fetches the **78.4 MiB** Windows installer directly from upstream, unless you select a local copy. The Rust helper checks its SHA-256 and reads it as data. It removes debugging information from the emulator locally and verifies every resulting file before use. The other 194 application files are unchanged.

| Measured file sizes | Upstream 0.5.50 | Lite |
| --- | ---: | ---: |
| QEMU executable | 376.5 MiB | 92.5 MiB |
| All 195 runtime files, including QEMU | 456.3 MiB | 172.3 MiB |

That saves **284 MiB (62.2%)** on the Windows runtime. These totals exclude the launcher, phone, downloads and WSL workspace. The original Windows download and Apple firmware sizes are unchanged. [Reproduce the extraction and independent LLVM comparison](engine/README.md).

**Memory.** On a [clean Windows runner](https://github.com/mazen320/vphone-lite/actions/runs/49955097640), switching the translator cache from 4 GiB to 2 GiB reduced QEMU private committed memory from 4,125.8 MiB to 2,073.9 MiB. The working set was 34.6 MiB in both runs. This [paused test](tests/CacheProbe.ps1) uses no guest. It measures a change in memory commitment only. Both builds use the same QEMU CPU translator.

**Phone copies.** Lite skips zero-filled 1 MiB blocks on sparse NTFS and checks the copy against SHA-256 before making the new phone available. When free space permits, it skips a preliminary full disk scan. [Synthetic copy measurements and limitations](maker/README.md#synthetic-transfer-check) are available.

## Emulator experiments

See the [performance roadmap](ROADMAP.md) for the game testing, launch, frame pacing and 16 GB reliability goals, along with the evidence needed to verify them.

The public ZIP uses the verified upstream emulator. [Build a native preview](native/README.md) to test the ARM64 translator and renderer changes individually. [Windows native checks](https://github.com/mazen320/vphone-lite/actions/workflows/native.yml) build both versions against the same source revisions.

| Experiment | What the test measured |
| --- | --- |
| [Compact translation records](tests/tcg/README.md#translation-record-memory) | 64.25 MiB committed instead of 80.25 MiB for 262,155 blocks. The effect on speed varied with cache size. Available in native test builds. |
| [Indirect call cache](tests/phone/MEMORY.md) | On a four-core limit, 16 measured iOS launches across two boot pairs gave a 16.2% lower paired time with the cache enabled. Long frame gaps persisted. This experiment uses the same native build for both controls and trials. |
| [ARM64 conditional branches](tests/tcg/README.md) | 17.5% less elapsed time on a branch-heavy loop and 3.2% more on a mixed workload. Every run checks memory, condition flags and exception state. |
| [Vulkan pipeline retention](tests/graphics/README.md) | 24.6% less time revisiting 384 states in an offscreen test. A smaller 128-state workload was slower. |
| [Shader metadata cache](tests/graphics/README.md) | 78.8% less time in a separate 384-state comparison that held pipeline retention at 512. Matching pixel checksums passed. |

These tests isolate different types of work. Their percentages cannot be added together or converted into an iOS speedup. Use the [phone benchmark](tests/phone/README.md) to compare actual app launches and scrolling. The [architecture proposal](native/ARCHITECTURE.md) explains how to test a second translation tier and prioritize graphics work during interaction.

## Troubleshooting

- **Missing or changed runtime files** — Close the phone. Move only the `runtime-0.5.50` subfolder out of `%LOCALAPPDATA%\VPhoneLite` and use **Runtime** to prepare it again. Your phones and builder may share the parent folder. Leave them in place.
- **Setup stopped** — Check **View setup log**, or open `%LOCALAPPDATA%\VPhoneLite\make.log`. If Ubuntu registration was interrupted before the ownership marker was written, Lite will refuse to reuse the distribution. Check the registered location and ownership before trying to recover it.
- **The phone window never appears** — Check `qemu.err.log` in the phone folder. Close any other vphone session. The original phone window and its update checks come from upstream. Lite uses a pinned version.
- **Reporting issues** — Include the preview version, Windows version, GPU and last completed step. Remove personal paths and identifiers. Keep phone images, firmware, full logs and memory dumps private.

## Build and test

Use Windows x64, Windows PowerShell 5.1, the built-in .NET Framework 4.8 compiler, Rust 1.88+ with the x64 MSVC build tools, and Python 3.9+ for tests. End users do not need a Rust or Python development environment.

```powershell
.\build.ps1 -Test
.\build.ps1 -Test -Installer .\vphone-windows-0.5.50-setup.exe
```

The second command adds integration checks with a local installer. The ZIP and checksum appear in `dist`. [Windows CI](.github/workflows/windows.yml) also checks the compact emulator and runs the cache test with PowerShell 7. See the [verification plan](TESTING.md) for what remains.

## Upstream updates

The [daily upstream check](UPSTREAM.md) compares official releases, the app source, QEMU and both graphics projects. Changes require review before Lite adopts them. If a registered builder disk disappears, Lite reports the missing path and preserves the registration so a temporarily disconnected drive can be recovered.

## Credits and license

This independent project builds on [atomsprout/vphone-windows](https://github.com/atomsprout/vphone-windows) and its contributors. The native Windows interface uses C# and WPF. The extraction and integrity engine uses Rust. The maker adapts upstream PowerShell and uses Python inside WSL. [Native patch sources and licenses](native/README.md#source-notices) cover the QEMU C code and the Rust graphics backend.

[MIT license](LICENSE) · [Upstream maker license](maker/LICENSE.upstream) · [Rust dependency notices](engine/THIRD_PARTY.txt). The separately downloaded runtime includes its own notices. This project is unaffiliated with Apple or the upstream maintainers.
