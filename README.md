# vphone lite

A smaller Windows launcher for [vphone-windows](https://github.com/atomsprout/vphone-windows). Check your PC, open an existing virtual phone, or set up a new one with a guided installer.

**[Download for Windows x64](https://github.com/mazen320/vphone-lite/releases/download/v0.1.0-preview.1/vphone-lite-windows-x64.zip)** · [Release notes and SHA-256](https://github.com/mazen320/vphone-lite/releases/tag/v0.1.0-preview.1) · [Windows tests](https://github.com/mazen320/vphone-lite/actions/workflows/windows.yml)

![The vphone lite start screen has options to create a phone, open an existing folder or check this PC](assets/welcome.png)

**Preview 0.1 is unsigned.** Tests cover the Windows interface, runtime preparation, emulator startup without a guest and synthetic phone copies. Full WSL creation, iOS boot, graphics and in-phone performance still need testing. Back up your phone before trying the preview. No Apple software or phone image is included.

## Getting started

1. Extract the **whole ZIP** to a folder you trust. Keep the two EXE files and the `maker` folder together. Open **VPhoneLite.exe**.
2. Select **Check this PC**. Aim for Windows 11 x64, at least 16 GB of memory, an SSD and a Vulkan-capable graphics driver. The check can detect driver features but cannot guarantee the phone will render.
3. Pick a path below. You can also choose **Runtime** to prepare the emulator separately or use an existing copy of the [exact v0.5.43 installer](https://github.com/atomsprout/vphone-windows/releases/tag/v0.5.43).

### I already have a phone

Shut down the phone before backing it up. Open **Open a phone folder** and select the folder containing `Disk.img`, `config.plist`, `ecid`, `nvram.bin` and the boot files. A disk image alone is insufficient. Choose a trusted local folder without square brackets. Review the graphics and memory settings, then launch. **WSL is unnecessary for this path.** The emulator will write to the selected phone.

Leave the translation cache on **Automatic** to take current memory pressure into account. **Low memory** selects 2 GiB. **Original** passes control back to vphone-windows. A small cache can cause pauses as translations are rebuilt. Try **safe graphics** if you see rendering problems. Shut down from the phone window before restarting Windows.

### I need a new phone

Read [WSL setup](#wsl-setup) first. Choose **Create a phone**, select a model and check both folders before starting. The iPhone 16 preset has the lowest display workload of the three presets. Use a new, empty phone folder on a fixed local drive. You can place the builder on another drive. Keep its location for future builds.

- Allow several hours. Expect about 13–14 GB of firmware downloads depending on the model, plus Ubuntu and build tools. Only use software you have permission to use.
- A fresh builder needs an initial 80 GiB allowance. The phone needs 32 GiB on sparse NTFS or 70 GiB elsewhere. On a single drive that means **112 GiB or 150 GiB free to start**. Those are planning thresholds. Actual peak use varies, and the disk can grow to 64 GiB. The maker checks again before copying.
- Use **Cancel** and wait for setup to stop. **Continue setup** reuses completed builder steps. Interrupted copies restart from the local build. Setup keeps its workspace for retries.

## WSL setup

New phone creation uses an up-to-date [Windows Subsystem for Linux](https://learn.microsoft.com/en-us/windows/wsl/install) with WSL 2 and hardware virtualization enabled. It needs at least 10 GiB available inside WSL. On a 16 GB PC the default limit may be too low. Review [Microsoft's WSL memory settings](https://learn.microsoft.com/en-us/windows/wsl/wsl-config) and leave enough memory for Windows. Lite leaves global settings alone.

Starting creation installs a dedicated Ubuntu 26.04 distribution called `vphone-lite-make`. Its Linux build user has passwordless sudo inside that distribution. The maker downloads tools and firmware, runs the upstream setup workflow, and stops its own distribution. Keep the builder private. Lite does not unregister it or delete its cache. See [how creation, storage checks and recovery work](maker/README.md).

## What gets smaller

The launcher ZIP is about **219 KiB**. On first use it fetches the **78.4 MiB** Windows installer directly from upstream, unless you select a local copy. The Rust helper checks its SHA-256 and reads it as data. It removes debugging information from the emulator locally and verifies every resulting file before use. The other 194 application files are unchanged.

| Measured file sizes | Upstream 0.5.43 | Lite |
| --- | ---: | ---: |
| QEMU executable | 376.5 MiB | 92.5 MiB |
| All 195 runtime files, including QEMU | 456.3 MiB | 172.3 MiB |

That saves **284 MiB (62.2%)** on the Windows runtime. These totals exclude the launcher, phone, downloads and WSL workspace. The original Windows download and Apple firmware sizes are unchanged. [Reproduce the extraction and independent LLVM comparison](engine/README.md).

**Memory.** On a [clean Windows runner](https://github.com/mazen320/vphone-lite/actions/runs/49955097640), switching the translator cache from 4 GiB to 2 GiB reduced QEMU private committed memory from 4,125.8 MiB to 2,073.9 MiB. The working set was 34.6 MiB in both runs. This [paused test](tests/CacheProbe.ps1) uses no guest. It measures a change in memory commitment only. Both builds use the same QEMU CPU translator.

**Phone copies.** Lite skips zero-filled 1 MiB blocks on sparse NTFS and checks the copy against SHA-256 before making the new phone available. When free space permits, it skips a preliminary full disk scan. [Synthetic copy measurements and limitations](maker/README.md#synthetic-transfer-check) are available.

## Troubleshooting

- **Missing or changed runtime files** — Close the phone. Move only the `runtime-0.5.43` subfolder out of `%LOCALAPPDATA%\VPhoneLite` and use **Runtime** to prepare it again. Your phones and builder may share the parent folder. Leave them in place.
- **Setup stopped** — Check **View setup log**, or open `%LOCALAPPDATA%\VPhoneLite\make.log`. If Ubuntu registration was interrupted before the ownership marker was written, Lite will refuse to reuse the distribution. Check the registered location and ownership before trying to recover it.
- **The phone window never appears** — Check `qemu.err.log` in the phone folder. Close any other vphone session. The original phone window and its update checks come from upstream. Lite uses a pinned version.
- **Reporting issues** — Include the preview version, Windows version, GPU and last completed step. Remove personal paths and identifiers. Keep phone images, firmware, full logs and memory dumps private.

## Build and test

Use Windows x64, Windows PowerShell 5.1, the built-in .NET Framework 4.8 compiler, Rust 1.88+ with the x64 MSVC build tools, and Python 3.9+ for tests. End users do not need a Rust or Python development environment.

```powershell
.\build.ps1 -Test
.\build.ps1 -Test -Installer .\vphone-windows-0.5.43-setup.exe
```

The second command adds integration checks with a local installer. The ZIP and checksum appear in `dist`. [Windows CI](.github/workflows/windows.yml) also checks the compact emulator and runs the cache test with PowerShell 7. See the [verification plan](TESTING.md) for what remains.

## Upstream updates

The [daily upstream check](UPSTREAM.md) compares official releases, the app source, QEMU and both graphics projects. Changes require review before Lite adopts them. If a registered builder disk disappears, Lite reports the missing path and preserves the registration so a temporarily disconnected drive can be recovered.

## Credits and license

This independent project builds on [atomsprout/vphone-windows](https://github.com/atomsprout/vphone-windows) and its contributors. The native Windows interface uses C# and WPF. The extraction and integrity engine uses Rust. The maker adapts upstream PowerShell and uses Python inside WSL.

[MIT license](LICENSE) · [Upstream maker license](maker/LICENSE.upstream) · [Rust dependency notices](engine/THIRD_PARTY.txt). The separately downloaded runtime includes its own notices. This project is unaffiliated with Apple or the upstream maintainers.
