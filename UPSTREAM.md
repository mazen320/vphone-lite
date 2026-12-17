# Keeping pace with vphone-windows

[Upstream watch](https://github.com/mazen320/vphone-lite/actions/workflows/upstream.yml) runs daily at 04:37 UTC, on relevant changes to Lite's main branch and on manual dispatch. It reads GitHub metadata. It never downloads a new runtime, runs upstream code, pushes a commit or opens an issue.

Run the same checks locally from the repository root with Python 3.9 or newer. Only the second command needs network access.

```powershell
python -B tests/upstream/test_check.py -v
python -B tests/upstream/check.py
```

| Exit | Meaning | Action |
| --- | --- | --- |
| 0 | No unreviewed changes | Keep the current runtime. |
| 1 | A release, branch or submodule moved | Open the comparison links in the Actions summary. Review the changes before advancing the relevant baseline. |
| 2 | Check incomplete | Retry network failures. Investigate a changed tag, asset digest, file size or local pin before shipping. |

## Reviewed baseline

- The [v0.5.50 tag](https://github.com/atomsprout/vphone-windows/releases/tag/v0.5.50) and latest reviewed upstream HEAD both point to [0905ed4b](https://github.com/atomsprout/vphone-windows/commit/0905ed4b435dbcb00bec845632316d46ff37d76c). The watch checks the 82,198,095-byte installer's published size and SHA-256, its tag and Lite's local pins. The [Windows tests](.github/workflows/windows.yml) separately verify the downloaded bytes.
- [Changes since v0.5.43](https://github.com/atomsprout/vphone-windows/compare/v0.5.43...v0.5.50) add recovery for a missing WSL disk. Lite checks the disk and builder ownership and leaves existing registrations intact. The WSL tools, CPU translator and graphics sources are unchanged.
- Upstream reports a successful iPhone 16 smoke test on an RTX 4080 SUPER. Lite requires its own [device tests](TESTING.md). [Known compatibility issues](https://github.com/atomsprout/vphone-windows/blob/0905ed4b435dbcb00bec845632316d46ff37d76c/docs/compatibility.md) include black textures in ETPad, missing glyphs in Phira and black shapes in Block Drop and Grimoji.
- The [three upstream submodules](https://github.com/atomsprout/vphone-windows/tree/0905ed4b435dbcb00bec845632316d46ff37d76c/external) and each fork's `vphone-windows` branch are tracked separately. The [metal2vulkan merge](https://github.com/atomsprout/metal2vulkan/compare/f00c4616077595a321f7b478296a96020a7a5ee9...ad8dfcf9be06077ec8da2eb176ecb558d507899f) has the same source tree as the pinned commit.

## Reviewing updates

For source changes, inspect the comparison, record the decision here, then update only the matching `HEAD`, `MODULES` or `TIPS` values in [check.py](tests/upstream/check.py). For a new binary, review and [regenerate the runtime manifest](engine/README.md#reproduce-the-manifest), update the version and integrity checks together and rerun [Windows and real-phone tests](TESTING.md). Compare CPU and graphics results on the same hardware and phone before keeping a Lite override that overlaps an upstream improvement.
