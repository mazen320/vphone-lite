# Offline runtime extractor

The engine accepts one exact [vphone-windows v0.5.50 installer](https://github.com/atomsprout/vphone-windows/releases/tag/v0.5.50).
It reads the installer as data. It makes no network requests and runs no installer or extracted program.

## Build and test

From this directory with Rust 1.88 or later, run these PowerShell commands. The first line remaps paths under the Windows user profile in compiler diagnostics embedded in the executable.

```powershell
$env:CARGO_ENCODED_RUSTFLAGS = "--remap-path-prefix=$env:USERPROFILE=/local" + [char]31 + "-Ctarget-feature=+crt-static"
cargo build --locked --release
cargo test --locked --release
```

For the full end-to-end test, point the environment variable to an already downloaded installer.

```powershell
$env:VPHONE_TEST_INSTALLER = (Resolve-Path '.\vphone-windows-0.5.50-setup.exe').Path
cargo test --locked --release -- --include-ignored
```

The test extracts into a temporary directory under the Cargo build output, verifies every file, and checks that a changed byte fails verification. It does not boot a phone.

## Commands

```powershell
.\target\release\lite-engine.exe unpack .\vphone-windows-0.5.50-setup.exe .\runtime-new
.\target\release\lite-engine.exe verify .\runtime-new
```

Use a trusted, private location. The destination can be absent or empty. A failed extract can leave a partial directory. Only publish the directory to the launcher after a zero exit status. Progress goes to stdout and errors to stderr.

The installer must be 82,198,095 bytes with SHA-256
`33baf504453d89bdc8e7b70e317cbb9d088cf26ee1bb2e2b9055ea10b16f6c66`.
This pin checks for the expected release bytes. It does not certify the publisher or the behavior of the upstream software.

The engine hashes the complete input buffer before decoding that same buffer. It streams the NSIS payload through a 64 MiB LZMA dictionary. The largest extra record buffer is the 22,942,208-byte COFF table. Each output path comes from the compiled manifest. Its 195 filenames map to 185 distinct NSIS records. The temporary installer resources and generated uninstaller are excluded.

The compact emulator retains the eight loaded sections and symbol names. The engine discards seven DWARF sections, updates the four affected PE header fields, removes the unused section names from the COFF string table and adjusts its name offsets. The result must exactly match the SHA-256 of the independent LLVM reference below. Removing line-level information limits debugging with that copy. Keep the original installer for access to the matching upstream image.

The resulting application files total **180,628,714 bytes** before filesystem overhead. This conversion does not shrink the original download or an iOS image. The engine verifies the entire runtime tree after unpacking. The standalone verification command also rejects missing or additional files, links and Windows reparse points in the tree. Store user content, logs and supplementary tools outside it.

## Reproduce the manifest

Maintainers can regenerate `runtime.tsv` from the pinned installer with Python 3.10+, 7-Zip and LLVM. The reference used 7-Zip 26.01 and LLVM 21.1.8 from the Rust 1.94.1 Windows x64 toolchain. This independent check uses more than 1 GB of working memory and temporary space for two executable images. The extractor does not need these development tools at runtime.

```powershell
$objcopy = Join-Path (rustc --print sysroot) 'lib\rustlib\x86_64-pc-windows-msvc\bin\rust-objcopy.exe'
python .\regenerate.py $env:VPHONE_TEST_INSTALLER --seven 'C:\Program Files\7-Zip\7z.exe' --objcopy $objcopy
```

The script verifies the installer, lists the NSIS records with 7-Zip, decodes the stream with Python and uses LLVM's `--strip-debug` on a temporary copy. It requires the compact emulator to hash to `fac086ffb0f52e9773354997114ddb8c929d13ee5f571ffbbbc260b210d5cf31`. Compare the regenerated file with the checked-in copy and rerun the complete tests.

The four tab-separated columns are the record offset in the decompressed stream, **original** file size, **output** SHA-256 and relative output path. Offsets point to four-byte little-endian record lengths. These offsets and the compaction logic are specific to the pinned build. A new upstream version requires a fresh layout review, new reference measurements and a new allowlist.
