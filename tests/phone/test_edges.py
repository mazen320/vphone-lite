"""Offline probe, session, and CLI checks. Never connects to a phone."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, call, patch

import edges


ZERO = dict(rows=0, flushes=0, entries=0, forward=0, active=0, top=0, trained=0, predicted=0, hits=0, mark=0)
BASE = dict(ZERO, state="baseline", rows=20, flushes=5, mark=1)
TRAIN = dict(BASE, state="train", entries=100, forward=90, active=3, top=50, trained=2, mark=2)
SCORE = dict(TRAIN, state="score", rows=25, trained=1, predicted=60, hits=45, mark=3)
RUN = {"running": True, "status": "running"}
PAUSE = {"running": False, "status": "paused"}


def line(**row):
    return ("Lite edges state={state} rows={rows} flushes={flushes} entries={entries} forward={forward}"
            " active={active} top={top} trained={trained} predicted={predicted} hits={hits} mark={mark}\r\n"
            ).format(**{**ZERO, **row})


def private(row):
    return dict(row, session="a" * 32)


class CounterTests(unittest.TestCase):
    def test_cycles_omit_private_fields_and_skip_windows_crossing_a_flush(self):
        def row(counter):
            return dict(mode="original", edge_end=private(counter), content_s=2, scroll_confirmed_s=3)
        after = [dict(BASE, state="flushed", mark=4, flushes=6, rows=25),
                 dict(TRAIN, mark=5, flushes=6, rows=25), dict(SCORE, mark=6, flushes=6)]
        doc = dict(app="settings", order="00000", edge_start=private(BASE),
                   rows=[row(mark) for mark in (TRAIN, SCORE, *after)])
        out = edges.cycles(doc)
        self.assertNotIn("session", json.dumps(out))
        self.assertEqual([r.get("hits") for r in out["results"]], [45, None, None, 45])
        self.assertEqual([r["trial"] for r in out["results"]], [2, 3, 4, 5])
        doc["rows"][1]["scroll_confirmed_s"] = None
        with self.assertRaises(ValueError):
            edges.cycles(doc)

    def test_strict_protocol(self):
        self.assertEqual(edges.parse(line(**BASE)), BASE)
        self.assertEqual(edges.parse(line(**SCORE).strip()), SCORE)
        bad = (dict(rows=16385), dict(forward=101), dict(active=26), dict(top=20),
               dict(predicted=101), dict(hits=61), dict(forward=40), dict(trained=4),
               dict(entries=1 << 64), dict(flushes=1 << 32), dict(mark=0), dict(state="unknown"))
        text = line(**SCORE)
        for value in [text + text, "private", None, text.replace(" hits=45", ""),
                      text.replace("hits=45", "hits=-1"), line(state="running", mark=1),
                      *(line(**dict(SCORE, **change)) for change in bad)]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                edges.parse(value)

    def test_comparison_uses_previous_training_and_omits_session(self):
        a, b, c = map(private, (BASE, TRAIN, SCORE))
        result = edges.compare(a, b, c)
        self.assertEqual(result["trained"], 2)
        self.assertEqual((result["coverage_pct"], result["accuracy_pct"], result["hit_share_pct"]),
                         (60.0, 75.0, 45.0))
        self.assertNotIn("session", result)
        fresh = edges.compare(dict(a, state="flushed", mark=8), dict(b, mark=9),
                              dict(c, mark=10, predicted=0, hits=0))
        self.assertIsNone(fresh["accuracy_pct"])
        edges.compare(b, c, dict(c, mark=4, predicted=50))

    def test_reject_mixed_sessions_gaps_flushes_empty_exhaustion_and_bad_counts(self):
        a, b, c = map(private, (BASE, TRAIN, SCORE))
        for change in (dict(session="b" * 32), dict(mark=4), dict(mark=2), dict(flushes=6),
                       dict(rows=19), dict(rows=16385), dict(hits=True), dict(raw="private"),
                       dict(state="flushed", **{k: 0 for k in ZERO if k not in ("rows", "mark", "flushes")})):
            with self.subTest(change=change), self.assertRaises(ValueError):
                edges.compare(a, b, dict(c, **change))
        for bad in (dict(b, trained=0), dict(a, state="empty", mark=2),
                    dict(a, state="exhausted", rows=16385, mark=2)):
            with self.assertRaises(ValueError):
                edges.compare(a, bad, c)


def monitor(*replies):
    q = Mock()
    q.cmd.side_effect = [v if isinstance(v, BaseException) else {"return": v} for v in replies]
    return q


def ready(reply):
    return monitor(RUN, line(state="running"), RUN, {}, PAUSE, reply, {}, RUN)


CENSUS = ("Lite census state=count flushes=1 entries=101 taken=7 fallthrough=12 "
          "side=37 backward=5 other=40 mark=2\r\n")
CENSUS_RUN = ("Lite census state=running flushes=0 entries=0 taken=0 fallthrough=0 "
              "side=0 backward=0 other=0 mark=0\n")


class ProbeTests(unittest.TestCase):
    def test_short_guards_are_separate_from_regular_census(self):
        running = ("Lite short state=running flushes=0 entries=0 taken32=0 pass32=0 "
                   "taken64=0 pass64=0 other=0 mark=0\n")
        counted = ("Lite short state=count flushes=1 entries=1000 taken32=4 pass32=3 "
                   "taken64=2 pass64=1 other=990 mark=2\r\n")
        q = monitor(RUN, running, RUN, {}, PAUSE, counted, {}, RUN)
        mark = private(edges.mark(q, census="short"))
        start = dict(private(edges.parse_short(running)), state="baseline", flushes=1, mark=1)

        def trial(row):
            return dict(mode="original", edge_end=row, content_s=2, scroll_confirmed_s=3)

        doc = dict(app="settings", order="00", census="short", edge_start=start,
                   rows=[trial(mark), trial(dict(mark, mark=3))])
        report = edges.cycles(doc)
        self.assertEqual(report["results"][0], dict(trial=1, entries=1000, taken32=4, pass32=3,
                                                     taken64=2, pass64=1, other=990, eligible_pct=1.0))
        self.assertNotIn("session", json.dumps(report))
        for bad in (counted.replace("other=990", "other=989"), CENSUS, counted + counted):
            with self.assertRaises(ValueError):
                edges.parse_short(bad)
        with self.assertRaises(ValueError):
            edges.parse_census(counted)
        with self.assertRaises(ValueError):
            edges.cycles(dict(doc, census=True))

    def test_census_protocol_requires_balanced_counts(self):
        q = monitor(RUN, CENSUS_RUN, RUN, {}, PAUSE, CENSUS, {}, RUN)
        row = edges.mark(q, census=True)
        self.assertEqual(row["entries"], 101)
        self.assertEqual(row["other"], 40)
        self.assertEqual(q.cmd.call_args_list.count(call(
            "human-monitor-command", **{"command-line": "info lite-census"})), 2)
        for bad in (CENSUS.replace("101", "100"), CENSUS.replace("mark=2", "mark=1"),
                    CENSUS.replace("count", "running"), CENSUS_RUN + CENSUS, line(**BASE)):
            with self.assertRaises(ValueError):
                edges.parse_census(bad)

    def test_census_reduction_rejects_stale_or_mixed_session(self):
        first = private(dict(edges.parse_census(CENSUS_RUN), state="baseline", flushes=1, mark=1))
        row = private(edges.parse_census(CENSUS))
        second = dict(row, mark=3)
        out = edges.census_cycles([first, row, second])
        self.assertEqual(out[0]["forward_pct"], round(5600 / 101, 4))
        self.assertNotIn("session", json.dumps(out))
        for stale in (row, dict(second, session="b"*32), dict(second, mark=4), dict(second, flushes=2)):
            with self.assertRaises(ValueError):
                edges.census_cycles([first, row, stale])
        new = dict(first, state="flushed", flushes=2, mark=3)
        self.assertEqual(edges.census_cycles([first, row, new])[-1]["excluded"], "cache flush")

    def test_no_stop_when_not_running_probe_missing_or_state_changes(self):
        for q in (monitor(PAUSE), monitor(RUN, "unknown command"), monitor(RUN, line(state="disabled")),
                  monitor(RUN, line(state="busy")), monitor(RUN, line(state="running"), PAUSE)):
            with self.assertRaises((RuntimeError, ValueError)):
                edges.mark(q)
            self.assertNotIn(call("stop"), q.cmd.call_args_list)
            self.assertNotIn(call("cont"), q.cmd.call_args_list)

    def test_always_attempt_resume_including_interruption_and_lost_acknowledgement(self):
        for failure in ((TimeoutError(),), ({}, RUN), ({}, PAUSE, KeyboardInterrupt())):
            q = monitor(RUN, line(state="running"), RUN, *failure, {})
            with self.assertRaises((RuntimeError, TimeoutError, KeyboardInterrupt)):
                edges.mark(q)
            self.assertEqual(q.cmd.call_args_list[-1], call("cont"))
        for text in ("private", line(state="busy"), line(state="empty"), line(state="exhausted", rows=16385)):
            q = ready(text)
            with self.assertRaises((RuntimeError, ValueError)):
                edges.mark(q)
            self.assertEqual(q.cmd.call_args_list[-2:], [call("cont"), call("query-status")])

    def test_pinned_helpers_and_no_leaked_identifiers(self):
        state = dict(Pid=1234, Started="private", Qmp=4567, Vsock=6789, VM="private")
        vm, checkout = Path("test-phone"), Path("pinned")
        q = ready(line(**BASE))
        with patch.object(edges.measure, "session", return_value=state) as session, \
                patch.object(edges.measure, "module") as loader, \
                patch.object(edges.measure, "checked_qmp", return_value=q) as checked:
            result = edges.capture(vm, checkout)
        self.assertEqual(session.call_args_list, [call(vm)] * 3)
        self.assertEqual(loader.call_args_list, [call(Path(f).stem, checkout / f, h)
                                                 for f, h in edges.measure.PINS.items()])
        checked.assert_called_once_with(loader.return_value.Qmp, 4567)
        self.assertRegex(result.pop("session"), "^[a-f0-9]{32}$")
        self.assertEqual(result, BASE)
        q.f.close.assert_called_once()
        info = call("human-monitor-command", **{"command-line": "info lite-edges"})
        self.assertEqual(q.cmd.call_args_list.count(info), 2)

    def test_session_change_before_pause(self):
        state = dict(Pid=1, Started="a", Qmp=2, Vsock=3)
        q = Mock()
        with patch.object(edges.measure, "session", side_effect=[state, dict(state, Started="b")]), \
                patch.object(edges.boot_state, "connect", return_value=q), self.assertRaises(RuntimeError):
            edges.capture(Path("vm"), Path("checkout"))
        q.cmd.assert_not_called()
        q.f.close.assert_called_once()

    def test_exclusive_private_files_and_offline_comparison(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(edges, "capture", side_effect=map(private, (BASE, TRAIN, SCORE))) as capture:
            files = [str(Path(folder) / f"{i}.json") for i in range(3)]
            for out in files:
                args = ["edges.py", "--vm", "vm", "--checkout", "repo", "--out", out]
                with patch("sys.argv", args), patch("sys.stdout", new=io.StringIO()) as log:
                    edges.main()
                    self.assertNotIn("session", json.loads(log.getvalue()))
                    with patch("sys.stderr", new=io.StringIO()), self.assertRaises(SystemExit):
                        edges.main()
            with patch("sys.argv", ["edges.py", "--compare", *files]), patch("sys.stdout", new=io.StringIO()) as log:
                edges.main()
                self.assertEqual(json.loads(log.getvalue()), edges.compare(*map(private, (BASE, TRAIN, SCORE))))
            self.assertEqual(capture.call_count, 3)


if __name__ == "__main__":
    unittest.main()
