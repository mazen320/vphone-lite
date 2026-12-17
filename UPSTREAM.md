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

- The tested runtime comes from [v0.5.43](https://github.com/atomsprout/vphone-windows/releases/tag/v0.5.43) at [e8cbb151](https://github.com/atomsprout/vphone-windows/commit/e8cbb15131248cf66d37ee4b2af02e9cf3a8215d). The watch compares installer metadata and checks that Lite's UI, extractor, Windows workflow and maker agree with their pins. The [Windows tests](.github/workflows/windows.yml) separately verify the actual installer bytes.
- Upstream [b96771d1](https://github.com/atomsprout/vphone-windows/commit/b96771d13b28aa0aaf833f98572faa298852eabe) adds missing WSL disk recovery. The CPU and graphics pins are unchanged. Lite keeps its own builder ownership checks.
- [454d530e](https://github.com/atomsprout/vphone-windows/commit/454d530e424f63e7b1a5f696bed1211021628eb1) updates the maker test notes and [game compatibility findings](https://github.com/atomsprout/vphone-windows/blob/454d530e424f63e7b1a5f696bed1211021628eb1/docs/compatibility.md). It leaves the code unchanged. ETPad's black textures and Phira's missing glyphs remain open. Lite's cache experiments have not been validated for either game.
- The [three upstream submodules](https://github.com/atomsprout/vphone-windows/tree/454d530e424f63e7b1a5f696bed1211021628eb1/external) and each fork's `vphone-windows` branch are tracked separately. The [metal2vulkan merge](https://github.com/atomsprout/metal2vulkan/compare/f00c4616077595a321f7b478296a96020a7a5ee9...ad8dfcf9be06077ec8da2eb176ecb558d507899f) has the same source tree as the pinned commit.

## Reviewing updates

For source changes, inspect the comparison, record the decision here, then update only the matching `HEAD`, `MODULES` or `TIPS` values in [check.py](tests/upstream/check.py). For a new binary, review and [regenerate the runtime manifest](engine/README.md#reproduce-the-manifest), update the version and integrity checks together and rerun [Windows and real-phone tests](TESTING.md). Compare CPU and graphics results on the same hardware and phone before keeping a Lite override that overlaps an upstream improvement.
