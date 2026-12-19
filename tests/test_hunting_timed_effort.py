#!/usr/bin/env python3
from __future__ import annotations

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


def make_two_session_db(path: Path) -> None:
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
    con.executemany("INSERT INTO session_v2 VALUES (?)", [("s1",), ("s2",)])

    def tool(session: str, mid: str, ran: int, completed: int | None, status: str, call: str, command: str) -> None:
        data = {
            "name": "shell",
            "executed": False,
            "state": {"status": status, "input": {"command": command}},
            "time": {"created": ran, "ran": ran},
        }
        if completed is not None:
            data["time"]["completed"] = completed
        con.execute(
            "INSERT INTO session_part VALUES (?,?,?,?,?,?,?,?)",
            (mid, session, 1, "tool", call, ran, completed or ran, json.dumps(data)),
        )

    tool("s1", "m_o1", 1000, None, "running", "open1", "weval hunting open --session s1 --purpose apply")
    tool("s1", "m_s1", 2000, None, "running", "suspend1", "weval hunting suspend --run u --session s1")
    tool("s2", "m_o2", 5000, None, "running", "open2", "weval hunting open --session s2 --purpose apply")
    tool("s2", "m_b2", 5500, 5700, "completed", "biz2", "python3 tools/hunting_state.py record")
    tool("s2", "m_c2", 6000, None, "running", "close2", "weval hunting close --run u --session s2 --outcome completed")
    con.commit()
    con.close()


class HuntingTimedEffortTests(unittest.TestCase):
    def test_suspend_and_resume_aggregate_slices_across_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            oc = d / "opencode.db"
            make_two_session_db(oc)
            batch = d / "batch-timed.md"
            batch.write_text("batch")
            env = dict(os.environ)
            env["WEVAL_CONFIG"] = str(d / "config" / "config.toml")
            env["WEVAL_DATA_DIR"] = str(d / "data")
            env["WEVAL_OPENCODE_DB"] = str(d / "missing.db")
            env["HUNTING_ROOT"] = str(d / "hunting")

            def run(*args: str) -> dict:
                res = subprocess.run([sys.executable, str(WEVAL), "--json", *args], text=True, capture_output=True, env=env)
                if res.returncode != 0:
                    self.fail(f"weval {' '.join(args)} failed: {res.stderr}\n{res.stdout}")
                return json.loads(res.stdout)

            run("enable", "hunting")
            opened = run(
                "hunting", "open", "--session", "s1", "--purpose", "apply",
                "--locator", str(batch), "--opencode-db", str(oc),
            )
            run_id = opened["run_id"]
            self.assertTrue(opened["anchor_captured"])
            suspended = run("hunting", "suspend", "--run", run_id, "--session", "s1", "--opencode-db", str(oc))
            self.assertTrue(suspended["slice_captured"])
            self.assertEqual(suspended["effort"]["business_tools"], 0)
            self.assertEqual(suspended["effort"]["measurement_calls"], 1)
            resumed = run(
                "hunting", "open", "--session", "s2", "--purpose", "apply",
                "--locator", str(batch), "--opencode-db", str(oc),
            )
            self.assertEqual(resumed["run_id"], run_id)
            self.assertEqual(resumed["action"], "resumed")
            closed = run(
                "hunting", "close", "--run", run_id, "--session", "s2", "--outcome", "completed",
                "--opencode-db", str(oc),
            )
            effort = closed["receipt"]["effort"]
            self.assertEqual(effort["slices"], 2)
            self.assertEqual(effort["business_tools"], 1)
            self.assertEqual(effort["measurement_calls"], 2)
            self.assertEqual(effort["elapsed_ms"], 5000)
            self.assertTrue(effort["elapsed_includes_slice_gaps"])


if __name__ == "__main__":
    unittest.main()
