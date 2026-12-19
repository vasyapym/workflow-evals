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
    con.execute("INSERT INTO session_v2 VALUES ('s1')")

    def assistant(mid: str, created: int, completed: int | None) -> None:
        t = {"created": created}
        if completed is not None:
            t["completed"] = completed
        con.execute(
            "INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
            (mid, "s1", "assistant", 1, created, completed or created + 1, json.dumps({"time": t})),
        )

    def tool(mid: str, ordinal: int, ran: int, completed: int | None, status: str, call_id: str, command: str) -> None:
        data = {
            "name": "shell",
            "executed": False,
            "state": {"status": status, "input": {"command": command}},
            "time": {"created": ran},
        }
        data["time"]["ran"] = ran
        if completed is not None:
            data["time"]["completed"] = completed
        con.execute(
            "INSERT INTO session_part VALUES (?,?,?,?,?,?,?,?)",
            (mid, "s1", ordinal, "tool", call_id, ran, completed or ran, json.dumps(data)),
        )

    assistant("a0", 900, 1400)
    assistant("a1", 2900, None)
    tool("m_open", 1, 1000, None, "running", "call_open", "weval hunting open --session s1 --purpose apply")
    tool("m_target", 1, 1500, None, "running", "call_target", "weval hunting target --run u --session s1")
    tool("m_biz", 1, 1700, 1900, "completed", "call_biz", "python3 tools/hunting_state.py record")
    tool("m_result", 1, 2000, None, "running", "call_result", "weval hunting result --cycle c --session s1")
    tool("m_close", 1, 3000, None, "running", "call_close", "weval hunting close --run u --session s1")
    con.commit()
    con.close()


class HuntingAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.config = self.dir / "config" / "config.toml"
        self.data = self.dir / "data"
        self.hunting = self.dir / "hunting"
        self.env = dict(os.environ)
        self.env["WEVAL_CONFIG"] = str(self.config)
        self.env["WEVAL_DATA_DIR"] = str(self.data)
        self.env["WEVAL_OPENCODE_DB"] = str(self.dir / "no-opencode.db")
        self.env["HUNTING_ROOT"] = str(self.hunting)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(WEVAL), *args], text=True, capture_output=True, env=self.env)

    def run_json(self, *args: str) -> dict:
        res = self.run_cli("--json", *args)
        if res.returncode != 0:
            self.fail(f"weval {' '.join(args)} failed rc={res.returncode}: {res.stderr}\n{res.stdout}")
        return json.loads(res.stdout)

    def open_run(self, extra=()) -> str:
        out = self.run_json("hunting", "open", "--session", "s1", "--purpose", "apply", *extra)
        self.assertTrue(out["enabled"])
        return out["run_id"]

    def add_target(self, run: str, ref: str, purpose: str | None = None) -> str:
        args = ["hunting", "target", "--run", run, "--session", "s1", "--reference", ref]
        if purpose:
            args += ["--purpose", purpose]
        return self.run_json(*args)["cycle_id"]

    def add_result(self, cycle: str, selection: str, execution: str, extra=()) -> dict:
        return self.run_json(
            "hunting", "result", "--cycle", cycle, "--session", "s1",
            "--selection", selection, "--execution", execution, "--sync", "not_applicable", *extra,
        )

    def test_default_off_writes_nothing(self) -> None:
        out = self.run_json("hunting", "open", "--session", "s1", "--purpose", "apply")
        self.assertFalse(out["enabled"])
        self.assertEqual(out["action"], "disabled")
        self.assertFalse(self.config.exists())
        self.assertFalse(self.data.exists())

    def test_end_to_end_outcomes_measures_and_receipt(self) -> None:
        self.run_json("enable", "hunting")
        artifact = self.hunting / "state" / "records" / "2026-12-19-acme-deadbeef.md"
        artifact.parent.mkdir(parents=True)
        artifact.write_text("record artifact")
        ledger = self.hunting / "state" / "claims-log.md"
        ledger.write_text(
            "# Claims log\n"
            "Acme | vacancy 1 | 2026-12-19 | PHP | — | artifact:state/records/2026-12-19-acme-deadbeef.md#letter "
            "| 220000 | — | нет | нет | нет | нет | letter | [active] sent; "
            "artifact:state/records/2026-12-19-acme-deadbeef.md#details\n"
        )
        run = self.open_run(("--locator", "batch-1"))
        c1 = self.add_target(run, "acme|vacancy 1")
        c2 = self.add_target(run, "beta")
        c3 = self.add_target(run, "gamma")
        r1 = self.run_json(
            "hunting", "result", "--cycle", c1, "--session", "s1", "--selection", "proceed",
            "--execution", "submitted_confirmed", "--confirmation-basis", "observed_submission_confirmation",
            "--record-artifact", "artifact:state/records/2026-12-19-acme-deadbeef.md#details",
            "--sync", "ok",
        )
        self.assertEqual(r1["receipt"]["selection"], "proceed")
        self.assertEqual(r1["receipt"]["record"], "linked")
        self.assertEqual(r1["receipt"]["sync"], "ok")
        self.assertEqual(r1["receipt"]["effort"]["coverage"], "unavailable")
        r2 = self.add_result(c2, "skip", "not_attempted")
        self.assertEqual(r2["receipt"]["facts"]["record"], "not_applicable")
        self.add_result(c3, "proceed", "blocked", ("--cause", "login wall"))
        human = self.run_cli("hunting", "close", "--run", run, "--session", "s1", "--outcome", "completed")
        self.assertEqual(human.returncode, 0, human.stderr)
        self.assertIn("1 sent from 3 targets", human.stdout)
        closed = self.run_json("hunting", "close", "--run", run, "--session", "s1", "--outcome", "completed")
        receipt = closed["receipt"]
        self.assertEqual(receipt["status"], "closed")
        self.assertEqual(receipt["children"]["total"], 3)
        self.assertEqual(receipt["children"]["unresolved"], [])
        m = receipt["measures"]
        self.assertEqual(m["targets_started"], 3)
        self.assertEqual(m["targets_terminal"], 3)
        self.assertEqual(m["targets_unresolved"], 0)
        self.assertEqual(m["selection"], {"proceed": 2, "skip": 1})
        self.assertEqual(m["execution"], {"submitted_confirmed": 1, "not_attempted": 1, "blocked": 1})
        self.assertEqual(m["record"], {"linked": 1, "not_applicable": 2})
        self.assertEqual(m["sync"], {"ok": 1, "not_applicable": 2})
        self.assertEqual(m["confirmed_new_sends"], 1)
        self.assertEqual(m["assertion_only_sends"], 0)
        self.assertEqual(m["confirmed_unrecorded"], 0)
        self.assertEqual(m["uncertain_submissions"], 0)
        self.assertEqual(m["proceed_cycles"], 2)
        self.assertEqual(m["execution_rate"], 0.5)
        self.assertEqual(m["operational_yield"], round(1 / 3, 4))
        rep = self.run_json("report", run)
        self.assertEqual(rep["view"], "close_snapshot")
        hist = self.run_json("history", "--workflow", "hunting")
        self.assertIn(run, [x["unit_id"] for x in hist["items"]])

    def test_assertion_only_dry_and_missing_record(self) -> None:
        self.run_json("enable", "hunting")
        run = self.open_run()
        c1 = self.add_target(run, "one")
        r1 = self.run_json(
            "hunting", "result", "--cycle", c1, "--session", "s1", "--selection", "proceed",
            "--execution", "submitted_confirmed", "--confirmation-basis", "workflow_assertion_only",
            "--record-status", "missing", "--sync", "ok",
        )
        self.assertEqual(r1["receipt"]["confirmation_basis"], "workflow_assertion_only")
        self.assertEqual(r1["receipt"]["record"], "missing")
        closed = self.run_json("hunting", "close", "--run", run, "--session", "s1", "--outcome", "completed")
        m = closed["receipt"]["measures"]
        self.assertEqual(m["confirmed_new_sends"], 0)
        self.assertEqual(m["assertion_only_sends"], 1)
        self.assertEqual(m["execution_rate"], 0.0)
        dry_run = self.run_json("hunting", "open", "--session", "s1", "--purpose", "dry")["run_id"]
        c2 = self.add_target(dry_run, "draft-target", "dry")
        r2 = self.add_result(c2, "proceed", "draft_ready")
        self.assertEqual(r2["receipt"]["facts"]["execution"], "draft_ready")
        dry_closed = self.run_json("hunting", "close", "--run", dry_run, "--session", "s1", "--outcome", "completed")
        self.assertEqual(dry_closed["receipt"]["measures"]["confirmed_new_sends"], 0)
        self.assertEqual(dry_closed["receipt"]["measures"]["execution"], {"draft_ready": 1})
        # missing record artifact is detected mechanically
        run3 = self.open_run()
        c3 = self.add_target(run3, "three")
        r3 = self.run_json(
            "hunting", "result", "--cycle", c3, "--session", "s1", "--selection", "proceed",
            "--execution", "submitted_confirmed", "--confirmation-basis", "observed_submission_confirmation",
            "--record-artifact", "state/records/nope.md", "--sync", "ok",
        )
        self.assertEqual(r3["receipt"]["record"], "missing")
        closed3 = self.run_json("hunting", "close", "--run", run3, "--session", "s1", "--outcome", "completed")
        self.assertEqual(closed3["receipt"]["measures"]["confirmed_unrecorded"], 1)

    def test_target_reference_resume_and_timed_continuation(self) -> None:
        # Enable via explicit --on while the persistent default stays off.
        batch_file = self.dir / "batch-file-hunting-test.md"
        batch_file.write_text("batch")
        first = self.run_json(
            "hunting", "open", "--session", "s1", "--purpose", "apply",
            "--locator", str(batch_file), "--on",
        )
        run = first["run_id"]
        self.assertEqual(first["action"], "opened")
        t1 = self.add_target(run, "same-target")
        again = self.run_json(
            "hunting", "target", "--run", run, "--session", "s1", "--reference", "same-target"
        )
        self.assertEqual(again["cycle_id"], t1)
        self.assertEqual(again["action"], "attached")
        r1 = self.run_json(
            "hunting", "result", "--cycle", t1, "--session", "s1", "--selection", "proceed",
            "--execution", "submitted_confirmed", "--confirmation-basis", "observed_submission_confirmation",
            "--sync", "ok",
        )
        self.assertEqual(r1["receipt"]["outcome"], "submitted_confirmed")
        sus = self.run_json("hunting", "suspend", "--run", run, "--session", "s1")
        self.assertEqual(sus["status"], "suspended")
        self.assertFalse(sus["slice_captured"])
        # default config is still off; same locator in a new timer session resumes the run
        cont = self.run_json(
            "hunting", "open", "--session", "s2", "--purpose", "apply",
            "--locator", str(batch_file),
        )
        self.assertTrue(cont["enabled"])
        self.assertEqual(cont["reason"], "live_continuation")
        self.assertEqual(cont["run_id"], run)
        self.assertEqual(cont["action"], "resumed")
        c2 = self.run_json(
            "hunting", "target", "--run", run, "--session", "s2", "--reference", "second-target"
        )["cycle_id"]
        self.run_json(
            "hunting", "result", "--cycle", c2, "--session", "s2", "--selection", "skip",
            "--execution", "not_attempted", "--sync", "not_applicable",
        )
        closed = self.run_json("hunting", "close", "--run", run, "--session", "s2", "--outcome", "completed")
        self.assertEqual(closed["receipt"]["measures"]["targets_started"], 2)
        self.assertEqual(closed["receipt"]["measures"]["confirmed_new_sends"], 1)
        # explicit off on a fresh locator stays off and writes nothing new
        off = self.run_json(
            "hunting", "open", "--session", "s3", "--purpose", "apply",
            "--locator", "/tmp/another-locator.md", "--off",
        )
        self.assertFalse(off["enabled"])
        runs = [r for r in self.run_json("history", "--workflow", "hunting")["items"] if r["kind"] == "run"]
        self.assertEqual(len(runs), 1)

    def test_execution_capture_for_target_and_run_is_read_only(self) -> None:
        oc = self.dir / "opencode.db"
        make_opencode_db(oc)
        before = hashlib.sha256(oc.read_bytes()).hexdigest()
        self.run_json("enable", "hunting")
        opened = self.run_json(
            "hunting", "open", "--session", "s1", "--purpose", "apply", "--opencode-db", str(oc)
        )
        run = opened["run_id"]
        self.assertTrue(opened["anchor_captured"])
        target = self.run_json(
            "hunting", "target", "--run", run, "--session", "s1", "--opencode-db", str(oc)
        )
        self.assertTrue(target["anchor_captured"])
        result = self.run_json(
            "hunting", "result", "--cycle", target["cycle_id"], "--session", "s1",
            "--selection", "proceed", "--execution", "submitted_confirmed",
            "--confirmation-basis", "observed_submission_confirmation", "--record-status", "missing",
            "--sync", "ok", "--opencode-db", str(oc),
        )
        effort = result["receipt"]["effort"]
        self.assertEqual(effort["coverage"], "exact_scoped")
        self.assertEqual(effort["business_tools"], 1)
        self.assertEqual(effort["measurement_calls"], 1)
        self.assertEqual(effort["elapsed_ms"], 500)
        closed = self.run_json(
            "hunting", "close", "--run", run, "--session", "s1", "--outcome", "completed",
            "--opencode-db", str(oc),
        )
        run_effort = closed["receipt"]["effort"]
        self.assertEqual(run_effort["business_tools"], 1)
        self.assertEqual(run_effort["measurement_calls"], 3)
        self.assertEqual(run_effort["elapsed_ms"], 2000)
        self.assertEqual(hashlib.sha256(oc.read_bytes()).hexdigest(), before)


if __name__ == "__main__":
    unittest.main()
