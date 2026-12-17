"""Compare public metadata with the last reviewed upstream commits. No installs."""
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
PROJECT = "vphone-windows"
VERSION = "0.5.43"
RELEASE = "e8cbb15131248cf66d37ee4b2af02e9cf3a8215d"
SIZE = 82_208_308
DIGEST = "dc6c5340f27a72384820f8b55e79eabdeb1c2c66b4d3e6876924058861bcc363"
ASSET = f"vphone-windows-{VERSION}-setup.exe"
SITE = "https://github.com/atomsprout"
URL = f"{SITE}/{PROJECT}/releases/download/v{VERSION}/{ASSET}"

# Reviewed source may be ahead of the binary. Advancing these never updates Lite.
HEAD = "b96771d13b28aa0aaf833f98572faa298852eabe"
MODULES = {
    "qemu-vphone": "43f3f0a90adfe98c60248b378664a4117ceb8d24",
    "reims-vgpu": "7364ce66cae9936b04e673a6d797277426669a59",
    "metal2vulkan": "f00c4616077595a321f7b478296a96020a7a5ee9",
}
# The graphics fork has a merge commit with the same tree as the gitlink.
TIPS = {**MODULES, "metal2vulkan": "ad8dfcf9be06077ec8da2eb176ecb558d507899f"}


def local_pins(read=lambda name: (ROOT / name).read_text(encoding="utf-8")):
    required = {
        "ui/Runtime.cs": [f'Version = "{VERSION}"', f'Source = "{URL}"',
                          f'Digest = "{DIGEST}"', f"Bytes = {SIZE};"],
        "engine/src/main.rs": [f'INSTALLER_SHA: &str = "{DIGEST}"',
                               f"INSTALLER_BYTES: usize = {SIZE:_};"],
        ".github/workflows/windows.yml": [URL, DIGEST],
    }
    manifest = {name: sha for _, _, sha, name in
                (row.split("\t") for row in read("engine/runtime.tsv").splitlines())}
    required["maker/New-Phone.ps1"] = [
        f"'{name}' = '{manifest[name].upper()}'" for name in ("vphone-devices.ps1", "wsl-tools.txt")]
    for name, pins in required.items():
        source = read(name)
        if not all(pin in source for pin in pins):
            raise ValueError(f"Local pin mismatch in {name}")


def metadata(path, authenticated=True):
    req = Request("https://api.github.com/repos/atomsprout/" + path,
                  headers={"User-Agent": "vphone-lite-upstream-check"})
    token = os.environ.get("UPSTREAM_API_TOKEN")
    if token and authenticated:
        req.add_unredirected_header("Authorization", "Bearer " + token)
    try:
        with urlopen(req, timeout=20) as data:
            return json.load(data)
    except HTTPError as exc:
        # A repository-scoped workflow token may lack cross-repository access.
        if token and authenticated and exc.code in (401, 403, 404):
            return metadata(path, authenticated=False)
        raise


def sha(item):
    value = item["sha"]
    if not re.fullmatch("[0-9a-f]{40}", value):
        raise ValueError("Invalid upstream commit identifier")
    return value


def tree(get, commit, kind):
    data = get(f"{PROJECT}/git/trees/{commit}")
    if data["truncated"]:
        raise ValueError("Incomplete upstream tree")
    return {entry["path"]: sha(entry) for entry in data["tree"] if entry["type"] == kind}


def check(get=metadata):
    review = []
    latest = get(f"{PROJECT}/releases/latest")
    tag = f"v{VERSION}"
    if latest["tag_name"] != tag:
        new = latest["tag_name"]
        label = f" {new}" if re.fullmatch(r"v[0-9.]{1,30}", new) else ""
        review.append(f"[New stable release{label}]({SITE}/{PROJECT}/releases/latest) - review packaging and requalify the runtime.")
        pinned = get(f"{PROJECT}/releases/tags/{tag}")
    else:
        pinned = latest
    ref = get(f"{PROJECT}/git/ref/tags/{tag}")["object"]
    if ref["type"] != "commit" or sha(ref) != RELEASE:
        raise ValueError("Upstream release tag changed. Stop and investigate before upgrading.")
    assets = [entry for entry in pinned["assets"] if entry["name"] == ASSET]
    if (len(assets) != 1 or assets[0]["size"] != SIZE or assets[0]["state"] != "uploaded"
            or assets[0]["digest"] != f"sha256:{DIGEST}"):
        raise ValueError("Pinned installer missing or changed. Do not replace the expected hash without review.")

    def compare(repo, label, before, after):
        if before != after:
            review.append(f"[{label} {before[:8]} to {after[:8]}]({SITE}/{repo}/compare/{before}...{after})")

    head = sha(get(f"{PROJECT}/commits?per_page=1")[0])
    compare(PROJECT, "Upstream default branch", HEAD, head)
    external = tree(get, head, "tree").get("external")
    modules = tree(get, external, "commit") if external else {}
    if modules.keys() != MODULES.keys():
        review.append(f"[Submodule layout changed]({SITE}/{PROJECT}/tree/{head}/external)")
    for repo, before in MODULES.items():
        if repo in modules:
            compare(repo, repo + " pinned by upstream", before, modules[repo])
        tip = sha(get(f"{repo}/git/ref/heads/vphone-windows")["object"])
        compare(repo, repo + " development branch", TIPS[repo], tip)
    return review


def main():
    try:
        local_pins()
        changes = check()
        lines = [f"Verified release metadata for v{VERSION} and matching Lite pins."]
        if changes:
            lines.append("Review the following changes before updating the baseline in tests/upstream/check.py.")
            lines.extend("- " + change for change in changes)
        else:
            lines.append(f"Upstream HEAD {HEAD[:8]}, three submodules and three development branches match the review.")
        code = int(bool(changes))
    except (OSError, KeyError, IndexError, ValueError, TypeError) as exc:
        # Only emit our own messages, never unchecked upstream strings in workflow output.
        reason = str(exc) if type(exc) is ValueError else type(exc).__name__
        lines = ["Check incomplete. Inspect the pin or retry the GitHub query.", reason]
        code = 2
    summary = "\n".join(lines) + "\n"
    print(summary, end="")
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
            stream.write(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
