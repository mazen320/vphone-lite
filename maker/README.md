# Compact phone creation

The desktop app starts `New-Phone.ps1` with Windows PowerShell 5.1. Keep `Compact.ps1`, `copy_phone.py` and `LICENSE.upstream` beside it. Python runs **in the builder**, so Windows needs no Python installation for normal use.

**Device test, 17 December 2026.** On Windows 11 with WSL 2.6.3.0, the builder created an iPhone 16 with iOS 27.0.1. This was a development run across the runtime update from 0.5.43 to 0.5.50. Both versions use the same WSL tools. Only this model and one host were tested.

The build resumed after moving the dedicated distribution from an HDD to an NVMe SSD. Step 5 took 2 h 51 min after resuming, including one failed virtual USB transfer during system sealing and an automatic retry. Firmware and tool downloads preceded that time. A quiet log during sealing can be normal. The second attempt spent about 26 minutes there.

The first transfer to Windows revealed that the default phone can omit `guestProductType`. Lite now uses the same iPhone 16 default as [upstream](https://github.com/atomsprout/vphone-windows/blob/v0.5.50/app/vphone-devices.ps1#L37-L38). The corrected transfer reused the built disk. WSL copied and hashed it in 3 min 43 s, then Windows verified the full logical disk. The 64 GiB guest disk occupied **16.30 GiB** on NTFS before boot. The retained WSL virtual disk file measured about **66.3 GiB**. The Windows system drive also needed paging space. These sizes can grow.

## Launch contract

Supply separate absolute local paths and the verified vphone-windows 0.5.50 runtime. Run this command only when you want to install a WSL builder and create a phone locally.

```powershell
powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File .\maker\New-Phone.ps1 -Runtime "D:\Lite\runtime-0.5.50" -Destination "D:\Phones\My phone" -Log "D:\Lite\make.log" -Device "iPhone17,3" -WslFolder "D:\Phones\vphone-lite-wsl"
```

- The optional `-WslFolder` defaults to `vphone-lite-wsl` beside the phone folder. Keep that same builder path on subsequent runs, including when changing the destination. It must point to a new empty location or the builder created by this app.
- The supported model IDs come from the pinned runtime. The default is iPhone 16. Upstream also supplies `iPhone19,4` and `iPad16,1`.
- To recover a build with automatic boot disabled, use the same command, model and builder path with `-Reinstall` added. This explicitly replaces the selected model's local WSL working disk, NVRAM and device storage. It requires an empty Windows destination and leaves existing Windows phones alone.
- Choose a new or empty phone folder. Use Open for an existing phone. Progress goes to the specified UTF-8 `.log` file, which is replaced on each run. Exit 0 indicates success. Errors use exit 1 and standard error.
- To cancel, create a file named like the log with `.cancel` appended. Allow installation and setup commands to finish. Remove the marker before retrying. Completed WSL steps can be reused. An interrupted transfer restarts from the local build. A forced exit can leave a temporary sibling directory named `.vpl-` followed by 32 hexadecimal digits. Do not open that directory as a phone.

## Capacity and data

| Check | Builder drive | Phone drive |
| --- | --- | --- |
| New dedicated environment | 80 GiB | 32 GiB on sparse NTFS, otherwise 70 GiB |
| Existing environment, unfinished model | 60 GiB minus up to 35 GiB already allocated to the selected model | Same |
| Reusing a completed build of the selected model | No provisional builder allowance | Same |

When both locations share a drive, add the allowances. **112 GiB on sparse NTFS is an initial check**, not a measured peak or an assurance that a build will fit. The maker preflights actual destination writes again before copying, including 6 GiB of headroom. Keep enough space for Windows, swap and subsequent phone growth. The virtual disk can grow to 64 GiB. A non-sparse copy requires extra room for metadata alongside the disk.

The app checks for at least 16 GB of PC memory when detectable. A new build needs at least 10 GiB visible inside WSL, using the upstream rounded check. WSL often defaults to half the PC's RAM. The maker reports low memory and leaves global settings unchanged.

The maker uses an isolated Ubuntu 26.04 WSL2 registration named `vphone-lite-make`. It checks the registration path and ID on reuse. It configures a dedicated Linux user with passwordless sudo inside that builder, downloads tools and firmware, then stops that distribution. It never unregisters it. WSL2 distributions share a kernel, and conflicting USB helpers elsewhere could still interfere. The maker does not stop processes in other distributions or drop system caches. Keep the builder private. It retains the downloads and a local workspace for retries.

The Windows folder contains the guest disk, firmware configuration, device identity, boot ROMs, display settings and first-boot markers. The WSL restore tree and build logs stay out of that folder. The maker skips all-zero 1 MiB disk blocks on sparse NTFS and hashes every byte on both sides before publishing. When the destination can hold even a fully populated disk, the accompanying files and the reserve, the maker skips the preliminary disk scan. On a tighter sparse drive it first counts blocks containing data and checks free space again. Full verification adds work. The `vphone-lite.json` checksums describe the initial copy only. Booting the guest changes its files.

## Developer checks

Run `python -B maker/test_copy_phone.py -v` from the repository root with Python 3.9 or newer. The Windows-only cases use Windows PowerShell. No test invokes WSL or uses Apple files.

### Synthetic transfer check

Run `python -B maker/test_copy_phone.py CompactCopyTests.test_sparse_io_budget -v` to reproduce these logical byte counts. The 8 MiB test file contains a few nonzero bytes at offsets 0 and 5 MiB. The test simulates destination free space with no reserve. Both paths check the SHA-256 digest and byte equality.

| Simulated free space | Lite source bytes read | Lite disk bytes written | Modeled upstream 4 MiB block writes |
| --- | --- | --- | --- |
| 4 MiB | 16 MiB | 2 MiB | 8 MiB |
| 16 MiB | 8 MiB | 2 MiB | 8 MiB |

The last column applies the [upstream sparse-copy rule](https://github.com/atomsprout/vphone-windows/blob/v0.5.43/app/vphone-make.ps1#L536-L541) to the fixture. The source counts exclude destination verification. This example deliberately separates small writes across two blocks. Real disk layouts, physical allocation and transfer times can differ substantially.

The maker adapts [vphone-windows 0.5.43](https://github.com/atomsprout/vphone-windows/blob/v0.5.43/app/vphone-make.ps1) under the [upstream MIT license](LICENSE.upstream). Do not publish the resulting phone folder, registration or firmware cache.
