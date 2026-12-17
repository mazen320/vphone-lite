import struct
import unittest
import os
from topology import parse, candidate, topology
from measure import summary


class Helpers(unittest.TestCase):
    def test_asymmetric_cache(self):
        records = bytearray()
        for core in range(16):
            record = bytearray(48)
            struct.pack_into("<II", record, 0, 0, len(record))
            struct.pack_into("<HQH", record, 30, 1, 3 << (core*2), 0)
            records += record
        for mb, mask in ((32, 0xffff0000), (96, 0xffff)):
            record = bytearray(56)
            struct.pack_into("<IIB", record, 0, 2, len(record), 3)
            struct.pack_into("<I", record, 12, mb << 20)
            struct.pack_into("<HQH", record, 38, 1, mask, 0)
            records += record
        rows = parse(records)
        self.assertEqual(candidate(rows, 0xffffffff), 0xffff)
        for data in (rows[:1], [rows[1], rows[1]], [dict(rows[0], cores=6), rows[1]]):
            with self.assertRaises(RuntimeError):
                candidate(data, 0xffffffff)
        with self.assertRaises(RuntimeError):
            candidate(rows, 0xffff0000)
        with self.assertRaises(ValueError):
            parse(records[:-12])

    @unittest.skipUnless(os.name == "nt", "Windows host check")
    def test_host_topology(self):
        self.assertIsInstance(topology(), list)

    def test_missing_launch_results_are_not_zero_times(self):
        row = dict(mode="reference", launch=[dict(appeared=-1, settled=-1, cpu_s=-1, terminate_error=True),
                                             dict(appeared=1.2, settled=2.5, cpu_s=3)],
                   scroll=dict(cores=2.4, guest=dict(mean_fps=51.0, lowest_fps=34.8,
                                          p95_interval_max_gap_ms=None), window=None))
        data = summary([row])["reference"]
        self.assertEqual(data["appeared_missing"], 1)
        self.assertEqual(data["terminate_errors"], 1)
        self.assertEqual(data["scroll_cores"], 2.4)
        self.assertEqual(data["appeared"], 1.2)
        self.assertIsNone(data["window_mean_fps"])
        self.assertIsNone(data["guest_p95_interval_max_gap_ms"])


if __name__ == "__main__":
    unittest.main()
