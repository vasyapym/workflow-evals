#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEVAL = ROOT / "weval"
SID = "ses_test_weval"


def make_opencode_db(path: Path) -> None:
    con = sqlite3.connect(path)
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
            PRIMARY KEY(message_id, ordinal)
        );
        """
    )
    con.execute("INSERT INTO session_v2 VALUES (?)", (SID,))

    def tool(mid, ordinal, ran, completed, status, call_id, command=None):
        data = {
            "name": "shell",
            "executed": False,
            "state": {"status": status, "input": {"command": command} if command else {}},
            "time": {"created": ran if ran is not None else completed},
        }
        if ran is not None:
            data["time"]["ran"] = ran
        if completed is not None:
            data["time"]["completed"] = completed
        con.execute(
            "INSERT INTO session_part VALUES (?,?,?,?,?,?,?,?)",
            (mid, SID, ordinal, "tool", call_id, data["time"]["created"], completed or data["time"]["created"], json.dumps(data)),
        )

    def assistant(mid, created, completed=None):
        t = {"created": created}
        if completed is not None:
            t["completed"] = completed
        con.execute(
            "INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
            (mid, SID, "assistant", 1, created, completed or created + 1, json.dumps({"time": t})),
        )

    tool("m0", 1, 1000, 1100, "completed", "open", "weval open OPEN-MARK-1")
    assistant("a1", 1150, 1600)
    tool("m1", 1, 1200, 1500, "completed", "biz", "business work")
    assistant("m2", 1900, None)
    tool("m2", 1, 2000, None, "running", "close", "weval close CLOSE-MARK-2")
    con.commit()
    con.close()


class WevalCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.config = self.dir / "config" / "config.toml"
        self.data = self.dir / "data"
        self.env = dict(os.environ)
        self.env["WEVAL_CONFIG"] = str(self.config)
        self.env["WEVAL_DATA_DIR"] = str(self.data)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(WEVAL), *args],
            text=True,
            capture_output=True,
            env=self.env,
        )

    def run_json(self, *args: str) -> dict:
        res = self.run_cli("--json", *args)
        if res.returncode != 0:
            self.fail(f"weval {' '.join(args)} failed rc={res.returncode}: {res.stderr}\n{res.stdout}")
        return json.loads(res.stdout)

    def open_root(self, locator="loc-1", session="s1", extra=()) -> dict:
        return self.run_json(
            "open", "--workflow", "hunting", "--kind", "run", "--locator", locator,
            "--session", session, "--purpose", "apply", *extra,
        )

    def test_default_off_writes_nothing(self) -> None:
        out = self.open_root()
        self.assertFalse(out["enabled"])
        self.assertEqual(out["action"], "disabled")
        self.assertEqual(out["reason"], "default_off")
        self.assertFalse(self.config.exists())
        self.assertFalse(self.data.exists())

    def test_enable_open_start_finish_close_report_history(self) -> None:
        en = self.run_json("enable", "hunting")
        self.assertTrue(en["enabled"])
        opened = self.open_root()
        self.assertEqual(opened["action"], "opened")
        root = opened["unit_id"]
        child = self.run_json("start", "--parent", root, "--kind", "target_cycle", "--session", "s1", "--purpose", "apply", "--key", "start-1")
        self.assertEqual(child["action"], "started")
        self.assertEqual(child["parent_id"], root)
        fin = self.run_json("finish", "--unit", child["unit_id"], "--outcome", "submitted_confirmed", "--key", "finish-1", "--facts", '{"sent":1}')
        self.assertEqual(fin["action"], "closed")
        self.assertEqual(fin["receipt"]["outcome"], "submitted_confirmed")
        self.assertEqual(fin["receipt"]["facts"], {"sent": 1})
        self.assertEqual(fin["receipt"]["effort"]["coverage"], "unavailable")
        closed = self.run_json("close", "--unit", root, "--outcome", "completed", "--key", "close-1")
        receipt = closed["receipt"]
        self.assertEqual(receipt["status"], "closed")
        self.assertEqual(receipt["children"]["total"], 1)
        self.assertEqual(receipt["children"]["statuses"], {"closed": 1})
        self.assertEqual(receipt["children"]["outcomes"], {"submitted_confirmed": 1})
        self.assertEqual(receipt["children"]["unresolved"], [])
        rep = self.run_json("report", root)
        self.assertEqual(rep["view"], "close_snapshot")
        self.assertEqual(rep["receipt"]["outcome"], "completed")
        hist = self.run_json("history", "--workflow", "hunting")
        ids = [r["unit_id"] for r in hist["items"]]
        self.assertIn(root, ids)
        self.assertIn(child["unit_id"], ids)
        # human output is short and not empty
        human = self.run_cli("history", "--workflow", "hunting")
        self.assertEqual(human.returncode, 0)
        self.assertIn(root, human.stdout)
        # reopened after close with same locator is a new generation when still enabled
        again = self.open_root()
        self.assertEqual(again["action"], "opened")
        self.assertNotEqual(again["unit_id"], root)

    def test_duplicate_start_and_close_are_idempotent_and_conflict_surfaces(self) -> None:
        self.run_json("enable", "hunting")
        root = self.open_root()["unit_id"]
        first = self.run_json("start", "--parent", root, "--kind", "target_cycle", "--session", "s1", "--key", "same-start")
        second = self.run_json("start", "--parent", root, "--kind", "target_cycle", "--session", "s1", "--key", "same-start")
        self.assertEqual(first["unit_id"], second["unit_id"])
        self.assertEqual(second["action"], "duplicate_start_noop")
        closed = self.run_json("close", "--unit", root, "--outcome", "done", "--key", "close-key", "--facts", '{"n":1}')
        again = self.run_json("close", "--unit", root, "--outcome", "done", "--key", "another-key", "--facts", '{"n":1}')
        self.assertEqual(again["action"], "duplicate_close_noop")
        self.assertEqual(again["receipt"], closed["receipt"])
        conflict = self.run_cli("--json", "close", "--unit", root, "--outcome", "other", "--key", "third-key")
        self.assertNotEqual(conflict.returncode, 0)
        self.assertIn("already closed", conflict.stderr)

    def test_explicit_on_continuation_survives_default_off_and_disable(self) -> None:
        opened = self.open_root(locator="timed-batch", session="s1", extra=("--on",))
        self.assertEqual(opened["action"], "opened")
        self.assertEqual(opened["reason"], "explicit_on")
        uid = opened["unit_id"]
        # default is still off, but live continuation is discoverable by its locator
        cont = self.open_root(locator="timed-batch", session="s2")
        self.assertTrue(cont["enabled"])
        self.assertEqual(cont["unit_id"], uid)
        self.assertEqual(cont["reason"], "live_continuation")
        self.assertIn(cont["action"], ("attached", "resumed"))
        # explicit off on a new locator still does nothing and writes no config/data changes
        off_new = self.open_root(locator="new-locator", session="s3", extra=("--off",))
        self.assertFalse(off_new["enabled"])
        # enabling then disabling changes future default, not the live continuation
        self.run_json("enable", "hunting")
        self.run_json("disable", "hunting")
        still = self.open_root(locator="timed-batch", session="s4")
        self.assertTrue(still["enabled"])
        self.assertEqual(still["unit_id"], uid)
        fresh = self.open_root(locator="another-new", session="s5")
        self.assertFalse(fresh["enabled"])

    def test_suspend_resume_and_open_locator_continuation(self) -> None:
        self.run_json("enable", "hunting")
        root = self.open_root(locator="sus-loc", session="s1")["unit_id"]
        sus = self.run_json("suspend", "--unit", root, "--key", "sus-1", "--reason", "interrupted")
        self.assertEqual(sus["status"], "suspended")
        items = self.run_json("open-items")
        self.assertEqual([i["unit_id"] for i in items["items"]], [root])
        cont = self.open_root(locator="sus-loc", session="s2")
        self.assertEqual(cont["unit_id"], root)
        self.assertEqual(cont["action"], "resumed")
        res = self.run_json("resume", "--unit", root, "--session", "s3", "--key", "res-1")
        self.assertEqual(res["status"], "open")
        stop = self.run_json("stop", "--unit", root, "--key", "stop-1")
        self.assertEqual(stop["receipt"]["status"], "abandoned")
        self.assertTrue(stop["receipt"]["partial_observation"])
        self.assertEqual(self.run_json("open-items")["items"], [])

    def test_close_flags_unresolved_children(self) -> None:
        self.run_json("enable", "orchestrate")
        root = self.run_json(
            "open", "--workflow", "orchestrate", "--kind", "round", "--locator", "round-1", "--session", "s1"
        )["unit_id"]
        child = self.run_json("start", "--parent", root, "--kind", "delivery", "--session", "s1")
        closed = self.run_json("close", "--unit", root, "--outcome", "partial", "--key", "c1")
        self.assertEqual(closed["receipt"]["children"]["statuses"], {"open": 1})
        self.assertEqual(closed["receipt"]["children"]["unresolved"], [child["unit_id"]])

    def test_corrupt_store_fails_cleanly_without_side_effects(self) -> None:
        self.run_json("enable", "hunting")
        self.data.mkdir(parents=True)
        db = self.data / "evals.db"
        db.write_bytes(b"not a sqlite database at all")
        before = hashlib.sha256(db.read_bytes()).hexdigest()
        res = self.run_cli("--json", "open", "--workflow", "hunting", "--kind", "run", "--locator", "x", "--session", "s1")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("store unavailable", res.stderr)
        self.assertEqual(hashlib.sha256(db.read_bytes()).hexdigest(), before)
        self.assertFalse((self.data / "evals.db-wal").exists())

    def test_execution_capture_attaches_bounded_facts_and_is_read_only(self) -> None:
        oc = self.dir / "opencode.db"
        make_opencode_db(oc)
        oc_before = hashlib.sha256(oc.read_bytes()).hexdigest()
        self.run_json("enable", "hunting")
        opened = self.open_root(locator="exec-loc", session=SID, extra=("--marker", "OPEN-MARK-1"))
        uid = opened["unit_id"]
        closed = self.run_json(
            "close", "--unit", uid, "--outcome", "completed", "--key", "exec-close",
            "--close-marker", "CLOSE-MARK-2", "--opencode-db", str(oc),
        )
        effort = closed["receipt"]["effort"]
        self.assertEqual(effort["coverage"], "partial")
        self.assertTrue(effort["provisional"])
        self.assertEqual(effort["business_tools"], 1)
        self.assertEqual(effort["measurement_calls"], 1)
        self.assertEqual(effort["elapsed_ms"], 1000)
        self.assertEqual(effort["agent_active_ms"], 650)
        self.assertEqual(hashlib.sha256(oc.read_bytes()).hexdigest(), oc_before)
        # missing opencode DB still closes the business unit honestly
        self.run_json("enable", "hunting")
        root2 = self.open_root(locator="exec-loc-2", session=SID, extra=("--marker", "OPEN-MARK-1"))["unit_id"]
        closed2 = self.run_json(
            "close", "--unit", root2, "--outcome", "completed", "--key", "exec-close-2",
            "--close-marker", "CLOSE-MARK-2", "--opencode-db", str(self.dir / "missing.db"),
        )
        self.assertEqual(closed2["receipt"]["outcome"], "completed")
        self.assertEqual(closed2["receipt"]["effort"], {"coverage": "unavailable", "reason": "execution capture failed"})

    def test_help_works(self) -> None:
        res = self.run_cli("--help")
        self.assertEqual(res.returncode, 0)
        self.assertIn("weval", res.stdout)


if __name__ == "__main__":
    unittest.main()
