#!/usr/bin/env python3
from __future__ import annotations
import contextlib
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import probe  # noqa: E402

SID = "ses_test"


def create_db(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(
        """
        CREATE TABLE session_v2 (id text PRIMARY KEY);
        CREATE TABLE session_message (
            id text PRIMARY KEY, session_id text, type text, seq integer,
            time_created integer, time_updated integer, data text
        );
        CREATE TABLE session_part (
            message_id text, session_id text, ordinal integer, type text,
            call_id text, time_created integer, time_updated integer, data text,
            PRIMARY KEY (message_id, ordinal)
        );
        """
    )
    con.execute("INSERT INTO session_v2 VALUES (?)", (SID,))
    return con


def add_tool(
    con: sqlite3.Connection,
    message_id: str,
    ordinal: int,
    ran: int | None,
    completed: int | None,
    status: str = "completed",
    call_id: str | None = None,
    command: str | None = None,
    created: int | None = None,
) -> None:
    created = created if created is not None else (ran if ran is not None else 0)
    data = {
        "name": "shell",
        "executed": False,
        "state": {"status": status, "input": {"command": command}},
        "time": {},
    }
    if ran is not None:
        data["time"]["ran"] = ran
    if completed is not None:
        data["time"]["completed"] = completed
    if created is not None:
        data["time"]["created"] = created
    con.execute(
        "INSERT INTO session_part VALUES (?,?,?,?,?,?,?,?)",
        (message_id, SID, ordinal, "tool", call_id, created, completed or created, json.dumps(data)),
    )


def add_assistant(con: sqlite3.Connection, message_id: str, created: int, completed: int | None) -> None:
    time_obj = {"created": created}
    if completed is not None:
        time_obj["completed"] = completed
    con.execute(
        "INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
        (message_id, SID, "assistant", 1, created, completed or created, json.dumps({"time": time_obj})),
    )


def anchor(key: str, ran: int, call_id: str | None = None) -> dict:
    return {
        "message_id": key,
        "ordinal": 1,
        "call_id": call_id,
        "tool_name": "shell",
        "status": "running",
        "part_created_ms": ran - 10,
        "ran_ms": ran,
        "completed_ms": None,
        "key": f"call:{call_id}" if call_id else f"row:{key}:1",
        "source": "test",
    }


class ProbeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "opencode.db"
        self.con = create_db(self.db)

    def tearDown(self) -> None:
        self.con.close()
        self.tmp.cleanup()

    def test_find_anchor_unique_and_ambiguous(self) -> None:
        add_tool(self.con, "m1", 1, 1000, None, status="running", call_id="c1", command="run X-MARK-X now")
        self.con.commit()
        a = probe.find_anchor(self.con, SID, "X-MARK-X")
        self.assertEqual(a["ran_ms"], 1000)
        with self.assertRaises(SystemExit):
            probe.find_anchor(self.con, SID, "MISSING")
        add_tool(self.con, "m2", 1, 1100, None, status="running", call_id="c2", command="again X-MARK-X")
        self.con.commit()
        with self.assertRaises(SystemExit):
            probe.find_anchor(self.con, SID, "X-MARK-X")

    def test_slice_counts_excludes_collector_and_separates_unstarted(self) -> None:
        open_a = anchor("m0", 1000, "open")
        close_a = anchor("m9", 5000, "close")
        # collector opening call (excluded from business, shown as measurement)
        add_tool(self.con, "m0", 1, 1000, 1050, "completed", "open", "probe open MARK")
        # executed business calls, including error and deduplicated call_id
        add_tool(self.con, "m1", 1, 1200, 1500, "completed", "c1", "work 1")
        add_tool(self.con, "m1", 2, 1200, 1600, "completed", "c1", "work 1 update")
        add_tool(self.con, "m2", 1, 1600, 1700, "error", "c2", "work 2")
        # error with no ran: attempted but not executed
        add_tool(self.con, "m3", 1, None, 1800, "error", "c3", "broken args", created=1800)
        # streaming/unstarted part
        add_tool(self.con, "m4", 1, None, None, "streaming", "c4", "streaming", created=1900)
        # close marker starts at right boundary
        add_tool(self.con, "m9", 1, 5000, None, "running", "close", "probe close MARK")
        self.con.commit()
        state = {"session_id": SID, "left_ms": 1000, "open_anchor": open_a}
        report = probe.compute_slice(self.con, state, close_a)
        self.assertEqual(report["elapsed_ms"], 4000)
        self.assertEqual(report["business_tools"], 2)
        self.assertEqual(report["business_tool_statuses"], {"completed": 1, "error": 1})
        self.assertEqual(report["measurement_calls_in_slice"], 1)
        self.assertEqual(report["attempted_error_no_run"], 1)
        self.assertEqual(report["streaming_unstarted"], 1)

    def test_active_span_union_clips_and_merges(self) -> None:
        open_a = anchor("m0", 1000, "open")
        close_a = anchor("m3", 3000, "close")
        add_tool(self.con, "m0", 1, 1000, 1200, "completed", "open", "probe open")
        add_assistant(self.con, "a0", 900, 1300)   # overlaps left boundary, clipped to 1000..1300
        add_assistant(self.con, "a1", 1250, 2200)  # overlaps previous assistant; union continues
        add_tool(self.con, "m1", 1, 1800, 2400, "completed", "c1", "work")
        add_assistant(self.con, "m3", 2900, None)  # enclosing close turn still streaming; clipped to right 3000
        add_tool(self.con, "m3", 1, 3000, None, "running", "close", "probe close")
        self.con.commit()
        state = {"session_id": SID, "left_ms": 1000, "open_anchor": open_a}
        report = probe.compute_slice(self.con, state, close_a)
        # union: [1000,2400] (assistant+tool) and [2900,3000] => 1400 + 100 ms
        self.assertEqual(report["agent_active_ms"], 1500)
        self.assertTrue(report["coverage"]["provisional"])
        self.assertEqual(len(report["coverage"]["assistant_in_progress_clipped"]), 1)

    def test_ro_connection_rejects_writes(self) -> None:
        con = probe.connect_ro(self.db)
        try:
            with self.assertRaises(sqlite3.Error):
                con.execute("INSERT INTO session_v2 VALUES ('x')")
        finally:
            con.close()

    def test_cli_open_close_roundtrip(self) -> None:
        open_marker = "MARK-OPEN-1"
        close_marker = "MARK-CLOSE-2"
        add_tool(self.con, "m0", 1, 1000, 1100, "completed", "open", f"probe open {open_marker}")
        add_tool(self.con, "m1", 1, 1200, 1500, "completed", "c1", "business work")
        add_assistant(self.con, "a1", 1150, 1600)
        add_tool(self.con, "m2", 1, 2000, None, "running", "close", f"probe close {close_marker}")
        self.con.commit()
        state_path = Path(self.tmp.name) / "state.json"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = probe.main(
                ["open", "--db", str(self.db), "--session", SID, "--marker", open_marker, "--state", str(state_path)]
            )
        self.assertEqual(rc, 0)
        self.assertIn('"event": "open"', out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = probe.main(
                ["close", "--db", str(self.db), "--state", str(state_path), "--marker", close_marker]
            )
        self.assertEqual(rc, 0)
        report = json.loads(out.getvalue())
        self.assertEqual(report["business_tools"], 1)
        self.assertEqual(report["agent_active_ms"], 550)  # [1000,1100] + [1150,1600]
        self.assertEqual(report["anchors"]["open"]["ran_ms"], 1000)
        self.assertEqual(report["anchors"]["close"]["ran_ms"], 2000)


if __name__ == "__main__":
    unittest.main()
