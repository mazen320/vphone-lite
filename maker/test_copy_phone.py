"""Synthetic fixture tests. No WSL, firmware or installed emulator required."""
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from copy_phone import CHUNK, REQUIRED, blocks, copy_phone


class CompactCopyTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.src = self.root / "fixture"
        self.stage = self.root / ".vpl-0123456789abcdef0123456789abcdef"
        self.dst = self.root / "final phone"
        self.src.mkdir()
        self.stage.mkdir()
        for name in (*REQUIRED, ".opengles-pending", "debug.log"):
            (self.src / name).write_bytes(b"fixture\n")
        (self.src / "FirmwareOriginals").mkdir()
        (self.src / "iPhone_Restore").mkdir()
        (self.src / ".opengles-pending").write_bytes(b"")
        (self.src / ".create-state").write_bytes(b"restore\ncfw\n")
        (self.src / "config.plist").write_bytes(plistlib.dumps({
            "guestProductType":"iPhone17,3", "romImages":{"avpBooter":"OpenAVB.bin", "avpSEPBooter":"OpenSEP.bin"},
            "diskImage":"Disk.img", "nvramStorage":"nvram.bin", "sepStorage":"SEPStorage"
        }))
        with (self.src / "Disk.img").open("wb") as fp:
            fp.write(b"start")
            fp.seek(5*CHUNK)
            fp.write(b"end")
            fp.truncate(8*CHUNK)
        (self.stage / "Disk.img").touch()

    def copy(self, sparse=True, reserve=0):
        copy_phone(self.src, self.stage, "iPhone17,3", "27.0.1", sparse, disk_bytes=8*CHUNK, reserve=reserve)

    def shell(self, action, success=True):
        helper = Path(__file__).with_name("Compact.ps1").resolve()
        cmd = "$ErrorActionPreference='Stop'; . $env:VPL_HELPER; " + action
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                                 "Bypass", "-Command", cmd], capture_output=True, text=True,
                                env=dict(os.environ, VPL_HELPER=str(helper), VPL_STAGE=str(self.stage), VPL_TARGET=str(self.dst)))
        self.assertEqual(result.returncode == 0, success, result.stderr + result.stdout)
        return result.stdout

    def publish(self, success=True):
        self.shell("Publish-LitePhone $env:VPL_STAGE $env:VPL_TARGET 'iPhone17,3' '27.0.1' ($env:VPL_STAGE+'.cancel')", success)

    def test_default_model_omitted_by_builder(self):
        path = self.src / "config.plist"
        config = plistlib.loads(path.read_bytes())
        del config["guestProductType"]
        config["schemaVersion"] = 2
        path.write_bytes(plistlib.dumps(config))
        with self.assertRaisesRegex(ValueError, "model or storage"):
            copy_phone(self.src, self.stage, "iPhone19,4", "27.1", True,
                       disk_bytes=8*CHUNK, reserve=0)
        copy_phone(self.src, self.stage, "iPhone17,3", "27.0.1", True,
                   disk_bytes=8*CHUNK, reserve=0)
        self.assertEqual(path.read_bytes(), (self.stage / "config.plist").read_bytes())

    def test_explicit_model_mismatch(self):
        path = self.src / "config.plist"
        config = plistlib.loads(path.read_bytes())
        config["guestProductType"] = "iPhone19,4"
        path.write_bytes(plistlib.dumps(config))
        with self.assertRaisesRegex(ValueError, "model or storage"):
            copy_phone(self.src, self.stage, "iPhone17,3", "27.0.1", True,
                       disk_bytes=8*CHUNK, reserve=0)

    def test_sparse_payload(self):
        self.copy()
        self.assertEqual(set(f.name for f in self.stage.iterdir()), {*REQUIRED, "Disk.img", ".opengles-pending", "vphone-lite.json"})
        meta = json.loads((self.stage / "vphone-lite.json").read_text())
        self.assertEqual(meta["diskDataBytes"], 2*CHUNK)
        self.assertEqual((self.stage / "Disk.img").read_bytes(), (self.src / "Disk.img").read_bytes())

    def test_sparse_io_budget(self):
        # Two partial 4 MiB ranges, each containing a single nonzero 1 MiB block.
        # Model the upstream sparse write policy, without invoking dd or WSL.
        original = (self.src / "Disk.img").read_bytes()
        stride = 4*CHUNK
        upstream = sum(stride for i in range(0, len(original), stride)
                       if original[i:i+stride] != bytes(stride))
        self.assertEqual(upstream, 8*CHUNK)
        for free, expected_reads in [(4*CHUNK, 16*CHUNK), (16*CHUNK, 8*CHUNK)]:
            with self.subTest(free=free):
                self.stage = self.root / str(free)
                self.stage.mkdir()
                (self.stage / "Disk.img").touch()
                read = 0
                def counted(path):
                    nonlocal read
                    for data in blocks(path):
                        read += len(data)
                        yield data

                with patch("copy_phone.shutil.disk_usage") as usage, patch("copy_phone.blocks", counted):
                    usage.return_value.free = free
                    self.copy()
                info = json.loads((self.stage / "vphone-lite.json").read_text())
                self.assertEqual(read, expected_reads)
                self.assertEqual(info["diskDataBytes"], 2*CHUNK)
                self.assertEqual(info["initialSha256"]["Disk.img"], hashlib.sha256(original).hexdigest())
                self.assertEqual((self.stage / "Disk.img").read_bytes(), original)
                print(f"Synthetic disk only: free {free//CHUNK} MiB, source read {read//CHUNK} MiB, "
                      f"writes {info['diskDataBytes']//CHUNK} MiB, modeled 4 MiB block writes {upstream//CHUNK} MiB.", flush=True)

    def test_sparse_space_rechecked_after_scan(self):
        with patch("copy_phone.shutil.disk_usage") as usage:
            usage.side_effect = [SimpleNamespace(free=4*CHUNK), SimpleNamespace(free=CHUNK)]
            with self.assertRaises(OSError):
                self.copy()
        self.assertEqual((self.stage / "Disk.img").stat().st_size, 0)

    def test_dense_fallback(self):
        self.copy(False)
        meta = json.loads((self.stage / "vphone-lite.json").read_text())
        self.assertEqual(meta["diskDataBytes"], 8*CHUNK)
        self.assertEqual((self.stage / "Disk.img").read_bytes(), (self.src / "Disk.img").read_bytes())

    def test_insufficient_space(self):
        with self.assertRaises(OSError):
            self.copy(reserve=2**63)
        self.assertEqual((self.stage / "Disk.img").stat().st_size, 0)

    def test_no_reuse(self):
        (self.stage / "Disk.img").write_bytes(b"existing")
        with self.assertRaises(ValueError):
            self.copy()
        self.assertEqual((self.stage / "Disk.img").read_bytes(), b"existing")

    def test_incomplete_source(self):
        (self.src / ".create-state").write_bytes(b"restore\n")
        with self.assertRaises(ValueError):
            self.copy()

    @unittest.skipUnless(shutil.which("powershell.exe"), "Windows PowerShell required")
    def test_resume_budget(self):
        output = self.shell("foreach ($kb in @('','invalid','-1','1048575','20971520','48234496')) { (Get-LiteBuilderBudget $kb) / 1GB }")
        self.assertEqual(output.splitlines(), ['60','60','60','60','40','25'])

    @unittest.skipUnless(shutil.which("powershell.exe"), "Windows PowerShell required")
    def test_missing_builder_does_not_remove_a_registration_or_files(self):
        check = "Assert-LiteBuilderDisk $env:VPL_STAGE "
        self.shell(check + "''", success=False)
        for name in ("ext4.vhdx", "custom.vhdx"):
            (self.stage / name).write_bytes(b"fixture")
        self.shell(check + "''; " + check + "'custom.vhdx'")
        self.shell(check + r"'..\ext4.vhdx'", success=False)
        self.assertEqual((self.stage / "ext4.vhdx").read_bytes(), b"fixture")

    @unittest.skipUnless(shutil.which("powershell.exe"), "Windows PowerShell required")
    def test_native_publish(self):
        (self.stage / "Disk.img").unlink()
        sparse = self.shell("New-LiteDisk (Join-Path $env:VPL_STAGE 'Disk.img')").strip() == "True"
        self.copy(sparse)
        self.publish()
        self.assertEqual((self.dst / "Disk.img").read_bytes(), (self.src / "Disk.img").read_bytes())
        if sparse:
            self.assertTrue(os.stat(self.dst / "Disk.img").st_file_attributes & 512)

    @unittest.skipUnless(shutil.which("powershell.exe"), "Windows PowerShell required")
    def test_protect_existing_cancel_and_verify(self):
        self.copy()
        self.dst.mkdir()
        existing = self.dst / "foreign"
        existing.write_text("keep")
        self.publish(False)
        self.assertEqual(existing.read_text(), "keep")
        existing.unlink()
        marker = Path(str(self.stage)+".cancel")
        marker.touch()
        self.publish(False)
        marker.unlink()
        with (self.stage / "Disk.img").open("r+b") as fp:
            fp.seek(3*CHUNK)
            fp.write(b"tampered")
        self.publish(False)
        self.assertEqual(list(self.dst.iterdir()), [])
        shutil.copyfile(self.src / "Disk.img", self.stage / "Disk.img")
        self.publish()
        self.assertTrue((self.dst / "Disk.img").is_file())


if __name__ == "__main__":
    unittest.main()
