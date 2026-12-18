import struct
import unittest
import os
from topology import parse, candidate, topology, placements, application_cpus
from measure import checked_qmp, summary, translation_stats, active_scroll, module, HERE
import io
from measure import storage_counts, storage_delta, drag, position_list, scroll
from unittest.mock import Mock, patch

import topology as placement


class DisplayWake(unittest.TestCase):
    def test_slow_wake_rechecks_before_input(self):
        from measure import confirm_wake
        ready = dict(locked=False, screen_off=False)
        rpc = Mock(side_effect=[RuntimeError("the display did not turn on within 10 s"),
                                dict(ready, was_locked=True), ready])
        sleep = Mock()
        confirm_wake(rpc, sleep)
        self.assertEqual(rpc.call_count, 3)
        self.assertEqual(sleep.call_count, 2)
        for call in rpc.call_args_list:
            self.assertEqual(call.args, ("screen.unlock", {}))

    def test_wake_failure_is_bounded(self):
        from measure import confirm_wake
        for msg, count in (("the display did not turn on within 10 s", 3), ("service failed", 1)):
            rpc = Mock(side_effect=RuntimeError(msg))
            with self.assertRaisesRegex(RuntimeError, msg):
                confirm_wake(rpc, Mock())
            self.assertEqual(rpc.call_count, count)


class CpuPlacement(unittest.TestCase):
    def setUp(self):
        self.group = dict(mib=96, mask=0xffff, cores=8, pairs=[3 << (i*2) for i in range(8)])
        groups = self.groups = [self.group, dict(mib=32, mask=0xffff0000, cores=8,
                                                pairs=[3 << (i*2+16) for i in range(8)])]
        self.allowed = self.system = 0xffffffff
        self.cpu = {n: 0xffffffff for n in range(1, 10)}
        self.q = Mock()
        self.q.cmd.side_effect = [{"return": {"cpus": 8, "maxcpus": 9}},
                                  {"return": [{"cpu-index": i, "thread-id": i+1} for i in range(9)]}]
        api = self.api = Mock()
        api.GetActiveProcessorGroupCount.return_value = 1
        api.OpenProcess.return_value = 42
        api.OpenThread.side_effect = lambda access, inherit, tid: tid
        api.GetProcessIdOfThread.return_value = 7

        def process_mask(handle, saved, system):
            saved._obj.value = self.allowed
            system._obj.value = self.system
            return True

        def assign(tid, mask):
            previous, self.cpu[tid] = self.cpu[tid], mask
            return previous

        api.GetProcessAffinityMask.side_effect = process_mask
        api.SetThreadAffinityMask.side_effect = assign
        for mock in (patch.object(placement, "topology", return_value=groups),
                     patch.object(placement.c, "windll", Mock(kernel32=api), create=True),
                     patch.object(placement.c, "WinDLL", return_value=api, create=True)):
            mock.start()
            self.addCleanup(mock.stop)

    def test_only_vcpus_restricted_and_restored_on_failure(self):
        initial = self.cpu.copy()
        with self.assertRaisesRegex(RuntimeError, "stopped"):
            with placement.trial_placement(7, "4", self.q):
                self.assertEqual([self.cpu[n] for n in range(1, 10)], [0xffff]*8 + [0xffffffff])
                raise RuntimeError("stopped")
        self.assertEqual(self.cpu, initial)
        self.api.SetProcessAffinityMask.assert_not_called()
        self.assertEqual(self.api.CloseHandle.call_count, 9)

    def test_preexisting_affinity_preserved_on_partial_setup(self):
        self.cpu[4] = 0xff
        initial = self.cpu.copy()
        with self.assertRaisesRegex(RuntimeError, "Existing thread"):
            with placement.trial_placement(7, "4", self.q):
                self.fail()
        self.assertEqual(self.cpu, initial)
        self.assertEqual(self.api.CloseHandle.call_count, 5)

    def test_wrong_thread_owner_stops_before_assignment(self):
        self.api.GetProcessIdOfThread.return_value = 22
        with self.assertRaisesRegex(RuntimeError, "owner"):
            with placement.trial_placement(7, "4", self.q):
                self.fail()
        self.api.SetThreadAffinityMask.assert_not_called()

    def test_whole_process_placement_still_restores_mask(self):
        with placement.trial_placement(7, "1", self.q):
            self.assertEqual(self.api.SetProcessAffinityMask.call_args.args[1].value, 0xffff)
        self.assertEqual(self.api.SetProcessAffinityMask.call_args.args[1].value, 0xffffffff)
        self.api.OpenThread.assert_not_called()

    def pinned(self):
        self.allowed = self.group["mask"]
        self.cpu = {n: self.allowed for n in range(1, 10)}
        return self.cpu.copy()

    def test_one_smt_changes_only_application_threads_and_restores_on_exit(self):
        initial = self.pinned()
        with placement.trial_placement(7, "5", self.q):
            self.assertEqual([self.cpu[n] for n in range(1, 10)], [0x5555]*8 + [0xffff])
        self.assertEqual(self.cpu, initial)
        self.assertEqual(self.api.CloseHandle.call_count, 9)
        self.api.SetProcessAffinityMask.assert_not_called()

    def test_one_smt_uses_reported_pairs_and_restores_after_interruption(self):
        initial = self.pinned()
        self.group["pairs"] = [0x101 << i for i in range(8)]
        with self.assertRaises(KeyboardInterrupt):
            with placement.trial_placement(7, "5", self.q):
                self.assertEqual([self.cpu[i] for i in range(1, 9)], [0xff]*8)
                raise KeyboardInterrupt
        self.assertEqual(self.cpu, initial)
        self.api.SetProcessAffinityMask.assert_not_called()

    def test_one_smt_restores_unexpected_mask_after_partial_setup(self):
        self.pinned()
        self.cpu[3] = 0xf
        initial = self.cpu.copy()
        with self.assertRaisesRegex(RuntimeError, "Existing thread"):
            with placement.trial_placement(7, "5", self.q):
                self.fail()
        self.assertEqual(self.cpu, initial)
        self.assertEqual(self.api.CloseHandle.call_count, 4)
        self.api.SetProcessAffinityMask.assert_not_called()

    def test_one_smt_requires_matching_process_and_complete_topology(self):
        for self.allowed, self.system, count in [(0xffffffff, 0xffffffff, 1),
                                                 (0xff, 0xffffffff, 1),
                                                 (0xffff, 0xffff, 1),
                                                 (0xffff, 0xffffffff, 2)]:
            self.api.GetActiveProcessorGroupCount.return_value = count
            with self.assertRaises(RuntimeError):
                with placement.trial_placement(7, "5", self.q):
                    self.fail()
        self.api.GetActiveProcessorGroupCount.return_value = 1
        for change in (dict(mib=32), dict(cores=7), dict(pairs=[3]*8), dict(mask=0xffff0000)):
            self.groups[0] = dict(self.group, **change)
            with self.assertRaises((RuntimeError, ValueError)):
                with placement.trial_placement(7, "5", self.q):
                    self.fail()
        self.api.SetProcessAffinityMask.assert_not_called()
        self.api.OpenThread.assert_not_called()


class DragTests(unittest.TestCase):
    def setUp(self):
        self.t = 1000.0
        self.waits = []
        self.events = []

    def sleep(self, delay):
        self.waits.append(delay)
        self.t += delay

    def touch(self, x, y, down=None):
        self.events.append((self.t, x, y, down))

    def test_clocked_uses_absolute_deadlines_and_holds_to_end(self):
        def delayed_touch(*args):
            self.touch(*args)
            if len(args) == 2:
                self.t += 0.003

        q = Mock()
        q.touch.side_effect = delayed_touch
        self.assertEqual(drag(q, self.t, 2, True, lambda: self.t, self.sleep), (150, 0))
        self.assertEqual(self.events[0], (1000, 0.5, 0.75, True))
        self.assertEqual(self.events[-1], (1002, 0.5, self.events[-2][2], False))
        self.assertEqual(len(self.waits), 150)
        for i, (t, x, y, _) in enumerate(self.events[1:-1]):
            self.assertAlmostEqual(t, 1000 + i / 75)
            phase = (i % 75) / 75
            self.assertAlmostEqual(y, 0.75 - phase if phase < 0.5 else phase - 0.25)

    def test_position_resets_then_moves_without_a_fling(self):
        position_list(self, "resume", self.sleep)
        self.assertEqual(self.events, [])
        position_list(self, "inset", self.sleep)
        self.assertEqual([v[3] for v in self.events if v[3] is not None], [True, False, True, False])
        self.assertEqual(self.events[-1][2], self.events[-2][2])
        self.assertAlmostEqual(self.events[-1][2], 0.35)
        self.assertGreater(self.events[-1][0] - self.events[-2][0], 0.3)

    def test_clocked_changes_speed_without_changing_input_rate(self):
        self.assertEqual(drag(self, self.t, 2, True, lambda: self.t, self.sleep, 800), (150, 0))
        self.assertAlmostEqual(self.events[61][2], 0.25)
        self.assertAlmostEqual(self.events[121][2], 0.75)

    def test_clocked_skips_missed_targets_and_resumes_on_original_schedule(self):
        def oversleep(delay):
            self.sleep(delay)
            if len(self.waits) == 1:
                self.t = 1000.5

        self.assertEqual(drag(self, self.t, 1, True, lambda: self.t, oversleep), (39, 36))
        self.assertEqual(self.events[2], (1000.5, 0.5, 0.25, None))
        self.assertAlmostEqual(self.events[3][0], 1000 + 38 / 75)
        self.assertEqual(self.events[-1], (1001, 0.5, self.events[-2][2], False))

    def test_clocked_stall_past_end_does_not_send_more_moves(self):
        def stall(delay):
            self.t += 1.5

        self.assertEqual(drag(self, self.t, 1, True, lambda: self.t, stall), (1, 74))
        self.assertEqual(self.events[-1], (1001.5, 0.5, 0.75, False))

    def test_clocked_late_reply_exactly_on_deadline_sends_one_move(self):
        def delayed_touch(*args):
            self.touch(*args)
            if len(self.events) == 2:
                self.t = 1000 + 3 / 75

        q = Mock()
        q.touch.side_effect = delayed_touch
        self.assertEqual(drag(q, self.t, 1, True, lambda: self.t, self.sleep), (73, 2))
        self.assertAlmostEqual(self.events[3][0], 1000 + 4 / 75)

    def test_legacy_keeps_relative_waits_and_forty_move_legs(self):
        self.assertEqual(drag(self, self.t, 1, now=lambda: self.t, sleep=self.sleep), (84, 0))
        self.assertEqual(self.waits, [0.012] * 84)
        self.assertEqual([self.events[i][2] for i in (1, 41, 81)], [0.75, 0.25, 0.75])

    def test_failed_move_still_releases(self):
        q = Mock()
        q.touch.side_effect = [None, RuntimeError("lost reply"), None]
        with self.assertRaisesRegex(RuntimeError, "lost reply"):
            drag(q, self.t, 1, True, lambda: self.t, self.sleep)
        q.touch.assert_called_with(0.5, 0.75, False)

    def test_private_clock_anchor_and_move_times_only_when_enabled(self):
        def gesture(q, *args, **kwargs):
            q.touch(0.5, 0.75, True)
            q.touch(0.5, 0.72)
            q.touch(0.5, 0.72, False)
            return 1, 449

        log = Mock()
        log.open.side_effect = lambda *args: io.BytesIO()
        for enabled in (False, True):
            ticks = [9000, 9001, 9002, 15000, 15001] if enabled else [9000, 15001]
            # The mocked drag returns immediately, even on a coarse host clock.
            with patch("measure.time.monotonic", side_effect=[8.9, 9, 15.001]), \
                 patch("measure.drag", side_effect=gesture), \
                 patch("measure.active_scroll", return_value={"guest": {"samples": 6}}), \
                 patch("presents.ticks", side_effect=ticks), patch("presents.snapshot"), \
                 patch("presents.header", return_value=(1000, 3)), patch("presents.summarize"):
                bench = Mock()
                bench.cpu_seconds.side_effect = [2, 3]
                result = scroll(bench, None, self, 1, log, 6, True, True, hid=enabled)
                self.assertEqual(result["cores"], 0.167)
            if enabled:
                self.assertEqual(result["hid"], dict(begin_ns=9000000000, end_ns=15001000000,
                                                     release_us=6000000, moves_us=[[1000, 2000]]))
            else:
                self.assertNotIn("hid", result)


class Helpers(unittest.TestCase):
    def test_sep_processor_excluded_by_index(self):
        replies = [{"return": {"cpus": 8, "maxcpus": 9}},
                   {"return": [{"cpu-index": i, "thread-id": i+50} for i in reversed(range(9))]}]
        q = Mock()
        q.cmd.side_effect = replies
        self.assertEqual(sorted(v["thread-id"] for v in application_cpus(q)), list(range(50, 58)))
        replies[0]["return"]["cpus"] = 9
        q.cmd.side_effect = replies
        with self.assertRaises(ValueError):
            application_cpus(q)

    def test_storage_ignores_backing_layers_and_detects_resets(self):
        q = Mock()
        stats = dict(rd_bytes=42, wr_bytes=0, rd_operations=1, wr_operations=0, flush_operations=0,
                     rd_total_time_ns=45000, wr_total_time_ns=0, flush_total_time_ns=0)
        device = {"stats": stats, "parent": {"stats": stats}, "device": "private"}
        q.cmd.return_value = {"return": [device, device]}
        totals = storage_counts(q)
        self.assertEqual(totals["rd_bytes"], 84)
        self.assertEqual(storage_delta(stats, totals), stats)
        self.assertIsNone(storage_delta(totals, stats))
        self.assertIsNone(storage_delta(None, totals))

    def test_qmp_error_cannot_reuse_a_stale_image(self):
        class Fake:
            def __init__(self, port):
                pass

            def cmd(self, name, **args):
                return {"return": {}} if name == "ok" else {"error": {}}

        q = checked_qmp(Fake, 1)
        self.assertIn("return", q.cmd("ok"))
        with self.assertRaisesRegex(RuntimeError, "screendump"):
            q.cmd("screendump", filename="example")
        with self.assertRaisesRegex(RuntimeError, "input-send-event"):
            q.cmd("input-send-event", events=[])

    def test_failed_termination_cannot_count_as_fast_launch(self):
        samples = [dict(app="a", appeared=t, settled=t, cpu_s=t, terminate_error=failed)
                   for t, failed in [(0.1, True), (1.5, False)]]
        row = dict(mode="stock", launch=samples, scroll=dict(input_events=40, guest=None, window=None))
        out = summary([row])["stock"]
        self.assertEqual(out["apps"]["a"], {"appearances": 1, "median_s": 1.5})
        self.assertEqual(out["appeared"], 1.5)
        self.assertEqual(out["terminate_errors"], 1)
        self.assertEqual(out["scroll_events"], 40)

    def test_scrolling_excludes_idle_carry_but_keeps_real_stalls(self):
        report = module("report", HERE.parent / "graphics" / "report.py")
        def interval(rate, gap):
            return (f"reims-vgpu stats: port 0: guest {rate}.0/s, max gap {gap}.0 ms; "
                    f"window {rate}.0/s, max gap {gap}.0 ms; window GPU -\r\n").encode()
        raw = interval(0, 6201) + interval(54, 6314) + interval(60, 50) + interval(0, 1040)
        data = active_scroll(report, io.BytesIO(raw), 0, len(raw))
        self.assertEqual(data["window"]["samples"], 2)
        self.assertEqual(data["window"]["mean_fps"], 30)
        self.assertEqual(data["window"]["longest_gap_ms"], 1040)
        with self.assertRaises(RuntimeError):
            active_scroll(report, io.BytesIO(raw), 0, len(interval(0, 6201)))

    def test_summary_exposes_long_tail_even_with_few_complete_gaps(self):
        def drag(tail):
            return dict(mode="original", launch=[], scroll=dict(
                guest=None, window=None, presents=dict(first_ms=15, tail_ms=tail)))
        result = summary([drag(8), drag(5618.055), drag(12)])["original"]
        self.assertEqual(result["presentation_boundaries"],
                         dict(max_first_ms=15, max_tail_ms=5618.055,
                              first_at_least_50ms=0, tail_at_least_50ms=1))

    def test_translation_counts(self):
        q = Mock()
        q.cmd.return_value = {"return": "gen code size   3111222333/4294967296\r\n"
                              "TB count     5300123\r\nTB flush count  2\r\n"}
        self.assertEqual(translation_stats(q),
                         dict(used_bytes=3111222333, capacity=4294967296, blocks=5300123, flushes=2))
        q.cmd.return_value = {"error": "unavailable"}
        with self.assertRaises(RuntimeError):
            translation_stats(q)

    def test_record_stride(self):
        q = Mock()
        q.cmd.return_value = {"return": "gen code size 123/268430336\r\nTB count 2\r\n"
                              "TB record stride    256 bytes\r\nTB flush count 0\r\n"}
        self.assertEqual(translation_stats(q)["record_stride"], 256)
        self.assertNotIn("side_limit", translation_stats(q))
        for ending in ("\n", "\r\n"):
            q.cmd.return_value["return"] += "Lite side limit     5" + ending
            self.assertEqual(translation_stats(q)["side_limit"], 5)
            self.assertNotIn("linked_exits", translation_stats(q))
            enabled = int(ending == "\r\n")
            q.cmd.return_value["return"] += f"Lite linked exits   {enabled}" + ending
            self.assertEqual(translation_stats(q)["linked_exits"], enabled)
            self.assertNotIn("page_pc", translation_stats(q))
            q.cmd.return_value["return"] += f"Lite page PC        {enabled}" + ending
            self.assertEqual(translation_stats(q)["page_pc"], enabled)
            q.cmd.return_value["return"] = q.cmd.return_value["return"].split("Lite side")[0]

    def test_packed_pc_counts(self):
        q = Mock()
        q.cmd.return_value = {"return": "gen code size 123/268430336\r\nTB count 20\r\n"
                              "TB flush count 0\r\nLite page PC 2\r\nLite page blocks 16\r\n"
                              "Lite packed blocks 12\r\n"}
        stats = translation_stats(q)
        self.assertEqual((stats["page_pc"], stats["page_blocks"], stats["packed_blocks"]), (2, 16, 12))

        self.assertNotIn("direct_blocks", stats)
        q.cmd.return_value["return"] += "Lite direct blocks 5\r\nLite direct sites 13\r\n"
        stats = translation_stats(q)
        self.assertEqual((stats["direct_blocks"], stats["direct_sites"]), (5, 13))

    def test_arena_identification(self):
        records = module("records", HERE.parent / "tcg" / "records.py")
        capacity = 268430336
        pair = (201326592, 84148224)
        self.assertEqual(records.arena_totals(capacity, [(123, 100), pair]),
                         dict(reserved=pair[0], committed=pair[1]))
        for regions in ([], [pair, pair], [(pair[0], 0)], [(pair[0], pair[1]+1)],
                        [(pair[0], pair[0]+records.CHUNK)]):
            with self.assertRaises(RuntimeError):
                records.arena_totals(capacity, regions)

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
        self.assertEqual(candidate(rows, 0xffffffff, True), 0xffff0000)
        threads = [{"cpu-index": i, "thread-id": 1000 + i} for i in reversed(range(8))]
        self.assertEqual(placements(rows[0], threads), [(1000+i, 3 << (i*2)) for i in range(8)])
        with self.assertRaises(ValueError):
            placements(rows[0], threads[:-1])
        with self.assertRaises(ValueError):
            placements(dict(rows[0], pairs=[3]*8), threads)
        with self.assertRaises(ValueError):
            placements(rows[0], [dict(v, **{"thread-id": 1000}) for v in threads])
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
