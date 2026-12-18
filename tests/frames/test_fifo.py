import unittest

import fifo


def sample():
    return dict(trial=dict(trial=2, position="top", turn_ms=840, sent=96, skipped=0,
                           queue_start_us=780000, queue_worst_us=80000,
                           queue_count=4, encode_worst_us=79777),
                io=None, trace=dict(version=4, queue_us=[770000, 780000, 860000, 870000],
                    fifo_us=[[779950, 17, 4], [840000, 15, 2], [842000, 19, 1],
                             [850000, 15, 4], [850001, 16, 4], [850010, 18, 4],
                             [850012, 10, 4], [852000, 20, 1], [859012, 11, 4],
                             [860000, 15, 4], [860000, 10, 4]]))


class ReaderTests(unittest.TestCase):
    def test_interleaved_channels(self):
        row = fifo.summarize(sample())
        self.assertEqual(row["first_kick_us"], 60000)
        self.assertEqual(row["first_execute_us"], 62000)
        self.assertEqual(row["quiet_us"], 60000)
        self.assertEqual(row["waiting_from_us"], -50)
        self.assertEqual(row["wake_request_us"], 70000)
        self.assertEqual(row["to_notify_us"], 1)
        self.assertEqual(row["to_resume_us"], 9)
        self.assertEqual(row["to_read_us"], 2)
        self.assertEqual(row["first_read_us"], 70012)
        self.assertEqual(row["dependencies_us"], 9000)
        self.assertEqual(row["display_reads"], 1)
        self.assertNotIn("io_total_us", row)
        self.assertLessEqual(row.keys(), set(fifo.FIELDS))

    def test_buffered_or_ambiguous_wake(self):
        data = sample()
        events = data["trace"]["fifo_us"]
        events.insert(4, [850000, 15, 4])
        events.insert(9, [858000, 15, 4])
        row = fifo.summarize(data)
        self.assertNotIn("to_resume_us", row)
        self.assertNotIn("dependencies_us", row)
        self.assertEqual(row["first_read_us"], 70012)
        self.assertEqual(row["first_kick_us"], 60000)

    def test_clipped_wait_and_missing_reads(self):
        data = sample()
        events = data["trace"]["fifo_us"]
        del events[0]
        self.assertNotIn("to_resume_us", fifo.summarize(data))
        del events[:-2]
        row = fifo.summarize(data)
        self.assertEqual(row["quiet_us"], 80000)
        self.assertEqual(row["display_reads"], 0)
        self.assertNotIn("first_kick_us", row)
        self.assertNotIn("first_read_us", row)

    def test_storage_and_private_details(self):
        data = sample()
        data["io"] = dict(rd_operations=3, wr_operations=0, flush_operations=1,
                          rd_total_time_ns=1100, wr_total_time_ns=0, flush_total_time_ns=450)
        data["trial"].update(return_screens_per_s=.5, label="private")
        row = fifo.summarize(data)
        self.assertEqual(row["io_total_us"], 2)
        self.assertEqual(row["rd_operations"], 3)
        self.assertNotIn("private", str(row))
        data["trial"]["turn_ms"] = "invalid"
        with self.assertRaises(ValueError):
            fifo.summarize(data)

    def test_rejects_ambiguous_channels_or_invalid_records(self):
        for extra in ([860001, 10, 7], [860001, 10, 64], [860001, 9, 0], [70, 15, 4]):
            data = sample()
            data["trace"]["fifo_us"].append(extra)
            with self.assertRaises(ValueError):
                fifo.summarize(data)

    def test_rejects_nonconsecutive_gap(self):
        data = sample()
        data["trial"]["queue_worst_us"] = 90000
        with self.assertRaisesRegex(ValueError, "Missing"):
            fifo.summarize(data)


if __name__ == "__main__":
    unittest.main()
