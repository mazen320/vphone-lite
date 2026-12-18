"""Read aggregate branch counters on a selected developer VM, outside timed intervals."""
import argparse
import hashlib
import json
from pathlib import Path
import re

import boot_state
import measure


STATES = ("disabled", "running", "busy", "exhausted", "baseline", "flushed", "empty", "train", "score")
FIELDS = ("rows", "flushes", "entries", "forward", "active", "top", "trained", "predicted", "hits", "mark")
LINE = re.compile(r"Lite edges state=([a-z]+)" + "".join(fr" {k}=([0-9]{{1,20}})" for k in FIELDS)
                  + r"(?:\r?\n)?")


def validate(row):
    state = row.get("state")
    if (state not in STATES or any(type(row.get(k)) is not int or not 0 <= row[k] < 1 << 64
                                   for k in FIELDS)):
        raise ValueError("Unknown edge state or invalid unsigned counters")
    if state in ("disabled", "running", "busy") and any(row[k] for k in FIELDS):
        raise ValueError("Unexpected counters without a paused snapshot")
    if (max(row["rows"], row["flushes"]) >= 1 << 32
            or (state == "exhausted") != (row["rows"] > 16384)):
        raise ValueError("Invalid edge capacity or flush count")
    n = row["entries"]
    if ((state not in ("train", "score") and n)
            or row["hits"] > min(row["predicted"], row["forward"])
            or max(row["forward"], row["predicted"], row["top"]) > n
            or not row["trained"] <= row["active"] <= min(row["rows"], n)):
        raise ValueError("Inconsistent edge counters")
    if ((state == "baseline" and row["mark"] != 1)
            or (state in ("flushed", "train") and row["mark"] < 2)
            or (state == "score" and row["mark"] < 3)):
        raise ValueError("Invalid edge mark number")
    if state in ("train", "score"):
        if (not n or not row["active"] or not row["top"]
                or row["top"] * row["active"] < n or row["top"] + row["active"] - 1 > n
                or row["trained"] * 32 > n or (state == "train" and row["predicted"])):
            raise ValueError("Inconsistent edge window")


def parse(text):
    """Accept the complete info lite-edges line. Never echo arbitrary monitor output."""
    match = LINE.fullmatch(text) if isinstance(text, str) else None
    if not match:
        raise ValueError("Missing or malformed info lite-edges response")
    row = dict(zip(FIELDS, map(int, match.groups()[1:])), state=match[1])
    validate(row)
    return row


CENSUS_PATHS = ("taken", "fallthrough", "side", "backward", "other")
CENSUS_FIELDS = ("flushes", "entries", *CENSUS_PATHS, "mark")
CENSUS_LINE = re.compile(r"Lite census state=([a-z]+)" +
                          "".join(fr" {k}=([0-9]{{1,20}})" for k in CENSUS_FIELDS) + r"(?:\r?\n)?")


SHORT_PATHS = ("taken32", "pass32", "taken64", "pass64", "other")
SHORT_FIELDS = ("flushes", "entries", *SHORT_PATHS, "mark")
SHORT_LINE = re.compile(r"Lite short state=([a-z]+)" +
                        "".join(fr" {k}=([0-9]{{1,20}})" for k in SHORT_FIELDS) + r"(?:\r?\n)?")


def validate_census(row, *, short=False):
    fields, paths = (SHORT_FIELDS, SHORT_PATHS) if short else (CENSUS_FIELDS, CENSUS_PATHS)
    state = row.get("state")
    if (state not in ("disabled", "running", "busy", "baseline", "flushed", "empty", "count", "invalid")
            or any(type(row.get(k)) is not int or not 0 <= row[k] < 1 << 64 for k in fields)
            or row["flushes"] >= 1 << 32):
        raise ValueError("Invalid census counters")
    if (row["entries"] != sum(row[k] for k in paths)
            or (state == "count") != bool(row["entries"])
            or (state in ("disabled", "running", "busy") and (row["flushes"] or row["mark"]))
            or (state == "baseline" and row["mark"] != 1)
            or (state in ("flushed", "count") and row["mark"] < 2)):
        raise ValueError("Inconsistent census window")


def parse_census(text):
    match = CENSUS_LINE.fullmatch(text) if isinstance(text, str) else None
    if not match:
        raise ValueError("Missing or malformed info lite-census response")
    row = dict(zip(CENSUS_FIELDS, map(int, match.groups()[1:])), state=match[1])
    validate_census(row)
    return row


def parse_short(text):
    match = SHORT_LINE.fullmatch(text) if isinstance(text, str) else None
    if not match:
        raise ValueError("Missing or malformed short guard report")
    row = dict(zip(SHORT_FIELDS, map(int, match.groups()[1:])), state=match[1])
    validate_census(row, short=True)
    return row


def census_cycles(marks, *, short=False):
    """One row per complete interval. Only numeric aggregate data leave the private report."""
    out = []
    fields = SHORT_FIELDS if short else CENSUS_FIELDS
    for i, row in enumerate(marks):
        validate_census(row, short=short)
        if (set(row) != {*fields, "state", "session"} or not isinstance(row["session"], str)
                or not re.fullmatch("[0-9a-f]{32}", row["session"])
                or row["state"] not in ("baseline", "flushed", "count")
                or row["session"] != marks[0]["session"] or row["mark"] != marks[0]["mark"] + i):
            raise ValueError("Expected consecutive marks from the same phone")
        if not i:
            continue
        if row["state"] == "flushed":
            if row["flushes"] <= marks[i-1]["flushes"]:
                raise ValueError("Unexpected flush mark")
            out.append(dict(trial=i, excluded="cache flush"))
            continue
        if row["flushes"] != marks[i-1]["flushes"]:
            raise ValueError("Cache changed between consecutive census marks")
        n = row["entries"]
        if short:
            out.append(dict(trial=i, entries=n, **{k: row[k] for k in SHORT_PATHS},
                            eligible_pct=round(100 * (n - row["other"]) / n, 5)))
            continue
        forward = row["taken"] + row["fallthrough"] + row["side"]
        out.append(dict(trial=i, entries=n, **{k: row[k] for k in CENSUS_PATHS},
                        forward_pct=round(100 * forward / n, 4)))
    return out


def _status(q, running):
    status = q.cmd("query-status")["return"]
    expected = "running" if running else "paused"
    if status.get("running") is not running or status.get("status") != expected:
        raise RuntimeError(f"Expected a {expected} test phone")


def mark(q, *, census=False):
    """Only a paused read advances the probe. Resume before parsing its reply."""
    command = "info lite-census" if census else "info lite-edges"
    decode = parse_short if census == "short" else parse_census if census else parse

    def read():
        return q.cmd("human-monitor-command", **{"command-line": command})["return"]

    _status(q, True)
    if decode(read())["state"] != "running":
        raise RuntimeError("The selected edge probe is not running")
    _status(q, True)
    try:
        q.cmd("stop")
        _status(q, False)
        text = read()
    finally:
        q.cmd("cont")
    _status(q, True)
    row = decode(text)
    if row["state"] not in ("baseline", "flushed", "train", "score", "count") or not row["mark"]:
        raise RuntimeError(f"Edge mark unavailable ({row['state']})")
    return row


def capture(vm, checkout):
    state = measure.session(vm)
    pid, port, vsock = (int(state[k]) for k in ("Pid", "Qmp", "Vsock"))
    if not (0 < pid < 1 << 32 and 0 < port <= 65535 and 0 < vsock <= 65535 and port != vsock):
        raise ValueError("Invalid test phone identifiers")
    # boot_state verifies both pinned helpers and uses measure.checked_qmp.
    q = boot_state.connect(checkout, port)
    try:
        return session_mark(vm, state, q)
    finally:
        q.f.close()


def session_mark(vm, state, q, *, census=False):
    if measure.session(vm) != state:
        raise RuntimeError("Test phone session changed")
    row = mark(q, census=census)
    if measure.session(vm) != state:
        raise RuntimeError("Test phone session changed")
    # Keep the session tag only in the private local files for matching marks.
    tag = hashlib.sha256(f"{int(state['Pid'])}:{state['Started']}".encode()).hexdigest()[:32]
    return dict(row, session=tag)


def compare(start, train, score):
    """Check two adjacent nonempty windows before scoring the earlier prediction."""
    for row in (start, train, score):
        if (not isinstance(row, dict) or row.keys() != {*FIELDS, "state", "session"}
                or not isinstance(row["session"], str) or not re.fullmatch("[a-f0-9]{32}", row["session"])):
            raise ValueError("Expected a private edge mark")
        validate(row)
    if not start["session"] == train["session"] == score["session"]:
        raise ValueError("Marks must come from one verified phone session")
    if (not start["mark"] or train["mark"] != start["mark"] + 1
            or score["mark"] != train["mark"] + 1):
        raise ValueError("Expected three consecutive marks")
    if (not start["flushes"] == train["flushes"] == score["flushes"]
            or not start["rows"] <= train["rows"] <= score["rows"]):
        raise ValueError("Translation cache changed during the measured windows")
    if (start["state"], train["state"], score["state"]) not in (
            ("baseline", "train", "score"), ("flushed", "train", "score"),
            ("train", "score", "score"), ("score", "score", "score")):
        raise ValueError("Expected two advancing windows with no overflow or intervening flush")
    if score["predicted"] > train["trained"] * score["top"]:
        raise ValueError("Predictions exceed the available trained rows")
    n, predicted, hits = score["entries"], score["predicted"], score["hits"]
    return dict(train_entries=train["entries"], trained=train["trained"], entries=n,
                active=score["active"], forward=score["forward"], top=score["top"],
                predicted=predicted, hits=hits, coverage_pct=round(100 * predicted / n, 4),
                accuracy_pct=round(100 * hits / predicted, 4) if predicted else None,
                hit_share_pct=round(100 * hits / n, 4))


def cycles(doc):
    """Score each complete relaunch against the immediately preceding one."""
    app, rows = doc["app"], doc["rows"]
    if (app not in ("settings", "calendar", "notes") or len(rows) < 2
            or doc["order"] != "0" * len(rows) or any(r["mode"] != "original" for r in rows)):
        raise ValueError("Expected a complete original-placement tap.py --edges report")
    action = "scroll_confirmed_s" if app == "settings" else "button_confirmed_s"
    if any(r["content_s"] is None or r[action] is None for r in rows):
        raise ValueError("A relaunch or first action failed. Inspect the private report.")
    marks = [doc["edge_start"]] + [r["edge_end"] for r in rows]
    if doc.get("census") == "short":
        return dict(app=app, cycles=len(rows), census="short", results=census_cycles(marks, short=True))
    if doc.get("census") is True:
        return dict(app=app, cycles=len(rows), census=True, results=census_cycles(marks))
    results = []
    for i in range(2, len(marks)):
        window = marks[i-2:i+1]
        if "flushed" in (r["state"] for r in window[1:]):
            results.append(dict(trial=i, excluded="cache flush"))
            continue
        results.append(dict(trial=i, **compare(*window)))
    return dict(app=app, cycles=len(rows), results=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--vm", type=Path, help="explicit test phone folder, briefly pauses and resumes")
    mode.add_argument("--cycles", type=Path, help="reduce one private tap.py --edges report")
    mode.add_argument("--compare", type=Path, nargs=3, metavar=("START", "TRAIN", "SCORE"),
                      help="compare consecutive private marks offline")
    parser.add_argument("--checkout", type=Path, help="pinned vphone-windows checkout for --vm")
    parser.add_argument("--out", type=Path, help="new JSON file, keep individual marks private")
    opts = parser.parse_args()
    if bool(opts.vm) != bool(opts.checkout):
        parser.error("Specify --checkout with --vm only")
    if opts.out and (opts.out.suffix.lower() != ".json" or opts.out.exists()):
        parser.error("Choose a new output JSON path")
    if opts.cycles:
        result = cycles(json.loads(opts.cycles.read_text(encoding="utf-8")))
    elif opts.compare:
        result = compare(*(json.loads(path.read_text(encoding="utf-8")) for path in opts.compare))
    else:
        result = capture(opts.vm, opts.checkout)
    if opts.out:
        with opts.out.open("x", encoding="utf-8") as out:
            out.write(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "session"}, indent=2))


if __name__ == "__main__":
    main()
