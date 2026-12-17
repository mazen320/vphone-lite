"""Offline cases for the monitor. No upstream code or credentials needed."""
import unittest

import check as u


class WatchTests(unittest.TestCase):
    def setUp(self):
        tag = f"v{u.VERSION}"
        self.asset = {"name": u.ASSET, "size": u.SIZE, "state": "uploaded", "digest": "sha256:" + u.DIGEST}
        pinned = {"tag_name": tag, "assets": [self.asset]}
        self.root = {"tree": [{"path": "external", "type": "tree", "sha": "0" * 40}], "truncated": False}
        self.subs = [{"path": name, "sha": pin, "type": "commit"} for name, pin in u.MODULES.items()]
        self.ref = {"object": {"type": "commit", "sha": u.RELEASE}}
        self.data = {
            f"{u.PROJECT}/releases/latest": pinned,
            f"{u.PROJECT}/releases/tags/{tag}": pinned,
            f"{u.PROJECT}/git/ref/tags/{tag}": self.ref,
            f"{u.PROJECT}/commits?per_page=1": [{"sha": u.HEAD}],
            f"{u.PROJECT}/git/trees/{u.HEAD}": self.root,
            f"{u.PROJECT}/git/trees/{'0' * 40}": {"tree": self.subs, "truncated": False},
        }
        for name, sha in u.TIPS.items():
            self.data[f"{name}/git/ref/heads/vphone-windows"] = {"object": {"sha": sha}}

    def run_check(self):
        return u.check(self.data.__getitem__)

    def test_reviewed_sources(self):
        u.local_pins()
        self.assertEqual(self.run_check(), [])

    def test_local_mismatch(self):
        def altered(name):
            data = (u.ROOT / name).read_text(encoding="utf-8")
            return data.replace(u.DIGEST, "0" * 64) if name == "ui/Runtime.cs" else data

        with self.assertRaisesRegex(ValueError, "ui/Runtime.cs"):
            u.local_pins(altered)

    def test_release_drift_still_checks_pinned_installer(self):
        self.data[f"{u.PROJECT}/releases/latest"] = {"tag_name": "v99.0.0"}
        self.assertIn("New stable release", self.run_check()[0])
        self.asset["digest"] = "sha256:" + "1" * 64
        with self.assertRaisesRegex(ValueError, "installer"):
            self.run_check()

    def test_moved_tag(self):
        self.ref["object"]["sha"] = "1" * 40
        with self.assertRaisesRegex(ValueError, "tag changed"):
            self.run_check()

    def test_missing_installer(self):
        self.asset["name"] = "removed"
        with self.assertRaisesRegex(ValueError, "installer"):
            self.run_check()

    def test_incomplete_upload(self):
        self.asset["size"] -= 1
        with self.assertRaisesRegex(ValueError, "installer"):
            self.run_check()
        self.asset.update(size=u.SIZE, state="open")
        with self.assertRaisesRegex(ValueError, "installer"):
            self.run_check()

    def test_distinct_source_alerts(self):
        self.data[f"{u.PROJECT}/commits?per_page=1"] = [{"sha": "1" * 40}]
        self.data[f"{u.PROJECT}/git/trees/{'1' * 40}"] = self.root
        self.subs[0]["sha"] = "2" * 40
        self.data["reims-vgpu/git/ref/heads/vphone-windows"]["object"]["sha"] = "3" * 40
        changes = self.run_check()
        self.assertEqual(len(changes), 3)
        for expected, line in zip(("default branch", "qemu-vphone pinned", "reims-vgpu development"), changes):
            self.assertIn(expected, line)

    def test_removed_submodule(self):
        self.subs.pop()
        self.assertIn("layout changed", self.run_check()[0])

    def test_incomplete_tree(self):
        self.root["truncated"] = True
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            self.run_check()

    def test_untrusted_commit_identifier(self):
        self.subs[0]["sha"] = "\n::warning::bad"
        with self.assertRaisesRegex(ValueError, "Invalid upstream"):
            self.run_check()


if __name__ == "__main__":
    unittest.main()
