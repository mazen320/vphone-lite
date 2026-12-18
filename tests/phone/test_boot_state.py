"""Synthetic launch-state checks. No guest, live process or network required."""
import hashlib
import io
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import Mock, patch

import boot_state as boot


class PinTests(unittest.TestCase):
    def test_pinned_v0_5_50(self):
        self.assertEqual(boot.pins(), {
            "stock": (394787328, "5e59fb1be383a1c596e51391a0593ae057441d89fde0b7c0e1365d5322b80ffe"),
            "lite": (96969728, "fac086ffb0f52e9773354997114ddb8c929d13ee5f571ffbbbc260b210d5cf31"),
        })

    def test_group_labels_require_an_exact_split(self):
        both = [dict(mask=3, mib=32), dict(mask=12, mib=96)]
        self.assertEqual(boot.placement(12, 15, both), "large_l3")
        self.assertEqual(boot.placement(3, 15, both), "small_l3")
        self.assertEqual(boot.placement(15, 15, []), "full")
        self.assertEqual(boot.placement(7, 15, both), "restricted")
        self.assertEqual(boot.placement(12, 15, []), "restricted")
        for second in (dict(mask=12, mib=32), dict(mask=14, mib=96), dict(mask=8, mib=96)):
            self.assertEqual(boot.placement(3, 15, [both[0], second]), "restricted")
        for mask in (0, 16):
            with self.assertRaises(ValueError):
                boot.placement(mask, 15, both)

    def test_connection_uses_both_verified_helpers(self):
        checkout = Path("checkout")
        before = socket.getdefaulttimeout()
        with patch.object(boot.measure, "module") as loader, patch.object(boot.measure, "checked_qmp") as qmp:
            self.assertIs(boot.connect(checkout, 12345), qmp.return_value)
            self.assertEqual([x.args for x in loader.call_args_list],
                             [(Path(f).stem, checkout / f, h) for f, h in boot.measure.PINS.items()])
            qmp.assert_called_once_with(loader.return_value.Qmp, 12345)
        self.assertEqual(socket.getdefaulttimeout(), before)


class BootTests(unittest.TestCase):
    def setUp(self):
        def mock(target, name, **kwargs):
            p = patch.object(target, name, **kwargs)
            self.addCleanup(p.stop)
            return p.start()

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.image = self.root / "qemu-system-aarch64.exe"
        self.image.write_bytes(b"stub")
        mock(boot, "pins", return_value={"lite": (4, hashlib.sha256(b"stub").hexdigest()),
                                         "stock": (5, hashlib.sha256(b"stock").hexdigest())})
        self.state = dict(Pid=10001, Started="private", Qmp=10002, Vsock=10003, VM="private")
        self.session = mock(boot.measure, "session", return_value=self.state)
        mock(boot, "topology", return_value=[dict(mask=3, mib=96), dict(mask=12, mib=32)])
        self.api = mock(boot.c, "WinDLL", create=True).return_value
        self.api.OpenProcess.return_value = 321
        self.api.GetActiveProcessorGroupCount.return_value = 1
        self.api.WaitForSingleObject.return_value = 258
        self.masks = [3, 3]

        def image(handle, flags, path, size):
            path.value = str(self.image)
            return True

        def affinity(handle, mask, system):
            mask._obj.value, system._obj.value = self.masks.pop(0), 15
            return True

        self.api.QueryFullProcessImageNameW.side_effect = image
        self.api.GetProcessAffinityMask.side_effect = affinity
        self.replies = {
            "query-status": {"running": True},
            "query-memory-size-summary": {"base-memory": 8 << 30, "plugged-memory": 0},
            "qom-get": {"cpus": 6, "maxcpus": 7},
            "query-cpus-fast": [{"cpu-index": i, "thread-id": i + 10004} for i in range(7)],
            "human-monitor-command": "private\ngen code size 24/1000\nTB count 3\nTB flush count 1\n",
        }

        def command(name, **args):
            if name == "human-monitor-command":
                self.assertEqual(args, {"command-line": "info jit"})
            if name == "qom-get":
                self.assertEqual(args, {"path": "/machine", "property": "smp"})
            return {"return": self.replies[name]}

        self.q = Mock()
        self.q.cmd.side_effect = command
        self.connect = mock(boot, "connect", return_value=self.q)

    def snapshot(self):
        return boot.snapshot(self.root, self.root, "lite")

    def test_cli_outputs_only_checked_values_and_never_overwrites(self):
        out = self.root / "result.json"
        args = ["boot_state.py", "--vm", "private", "--checkout", "repo", "--expect", "lite", "--out", str(out)]
        with patch("sys.argv", args), patch("sys.stdout", new=io.StringIO()) as log:
            boot.main()
            data = json.loads(out.read_text())
            self.assertEqual(data, json.loads(log.getvalue()))
            self.assertEqual(data, dict(runtime="lite", image_bytes=4, placement="large_l3",
                                        process_mask=3, system_mask=15, guest_mib=8192, vcpus=6, sep=1,
                                        jit=dict(used_bytes=24, capacity=1000, blocks=3, flushes=1)))
            with self.assertRaises(SystemExit), patch("sys.stderr", new=io.StringIO()):
                boot.main()
            self.assertEqual(data, json.loads(out.read_text()))
        self.assertEqual(self.session.call_count, 2)
        self.api.OpenProcess.assert_called_once_with(0x101000, False, 10001)
        self.api.CloseHandle.assert_called_once_with(321)
        self.assertEqual(self.api.GetProcessAffinityMask.call_count, 2)
        self.api.SetProcessAffinityMask.assert_not_called()
        self.q.f.close.assert_called_once()

    def test_wrong_expected_runtime_or_changed_bytes_stop_before_qmp(self):
        with self.assertRaisesRegex(ValueError, "size"):
            boot.snapshot(self.root, self.root, "stock")
        self.image.write_bytes(b"bad!")
        with self.assertRaisesRegex(ValueError, "digest"):
            self.snapshot()
        self.connect.assert_not_called()

    def test_inconsistent_session_or_affinity(self):
        self.session.side_effect = [self.state, dict(self.state, Started="changed")]
        with self.assertRaisesRegex(RuntimeError, "changed"):
            self.snapshot()
        self.session.side_effect = None
        self.masks = [3, 15]
        with self.assertRaisesRegex(RuntimeError, "changed"):
            self.snapshot()

    def test_exited_or_unsupported_process_rejected(self):
        self.api.WaitForSingleObject.return_value = 0
        with self.assertRaisesRegex(RuntimeError, "exited"):
            self.snapshot()
        self.api.GetActiveProcessorGroupCount.return_value = 2
        with self.assertRaisesRegex(RuntimeError, "groups"):
            self.snapshot()
        self.connect.assert_not_called()
        self.assertEqual(self.api.CloseHandle.call_count, 2)

    def test_invalid_or_duplicate_ports(self):
        for port in (0, 65536, self.state["Vsock"]):
            self.state["Qmp"] = port
            with self.assertRaisesRegex(ValueError, "identifiers"):
                self.snapshot()
        self.connect.assert_not_called()

    def test_invalid_guest_data(self):
        for name, value in (("query-status", {"running": False}),
                            ("query-memory-size-summary", {"base-memory": 1025}),
                            ("query-memory-size-summary", {"base-memory": 4 << 30, "plugged-memory": 1}),
                            ("qom-get", {"cpus": 7, "maxcpus": 7}),
                            ("query-cpus-fast", self.replies["query-cpus-fast"][:-1]),
                            ("human-monitor-command", "unknown")):
            with self.subTest(name=name), patch.dict(self.replies, {name: value}):
                with self.assertRaises((ValueError, RuntimeError)):
                    boot.guest(self.q)


if __name__ == "__main__":
    unittest.main()
