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

    def tool(mid: str, ran: int, completed: int | None, status: str, call: str, command: str) -> None:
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
            (mid, "s1", 1, "tool", call, ran, completed or ran, json.dumps(data)),
        )

    tool("m_o", 1000, None, "running", "open", "weval orchestrate open --session s1 --kind design")
    tool("m_h", 1500, None, "running", "handover", "weval orchestrate handover --round u --session s1")
    tool("m_b", 1800, 2000, "completed", "biz", "python3 check.py brief brief.md")
    tool("m_c", 3000, None, "running", "close", "weval orchestrate close --round u --session s1")
    con.commit()
    con.close()


class OrchestrateAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.config = self.dir / "config" / "config.toml"
        self.data = self.dir / "data"
        self.round_dir = self.dir / "round-folder"
        (self.round_dir / "replies").mkdir(parents=True)
        self.env = dict(os.environ)
        self.env["WEVAL_CONFIG"] = str(self.config)
        self.env["WEVAL_DATA_DIR"] = str(self.data)
        self.env["WEVAL_OPENCODE_DB"] = str(self.dir / "no-opencode.db")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(WEVAL), *args], text=True, capture_output=True, env=self.env)

    def run_json(self, *args: str) -> dict:
        res = self.run_cli("--json", *args)
        if res.returncode != 0:
            self.fail(f"weval {' '.join(args)} failed rc={res.returncode}: {res.stderr}\n{res.stdout}")
        return json.loads(res.stdout)

    def make_brief(self, name: str, *, profile: bool = True) -> Path:
        brief = self.round_dir / name
        brief.write_text("brief")
        if profile:
            p = self.round_dir / "replies" / (name + ".profile.json")
            p.write_text(json.dumps({
                "required_lines": ["=== begin read ===", "=== end read ==="],
                "terminal_line": "COMPLETE",
                "version": 1,
            }))
        return brief

    def make_reply_files(self, stem: str, *, valid: bool = True, mode: str = "profile", checks_pass: bool = True,
                         message_id: str = "msg_1") -> tuple[Path, Path]:
        reply = self.round_dir / "replies" / (stem + ".md")
        if valid:
            reply.write_text("=== begin read ===\nhello\n=== end read ===\nCOMPLETE\n")
        else:
            reply.write_text("raw damaged paste without markers")
        receipt = self.round_dir / "replies" / (stem + ".md.source.json")
        obj = {
            "schema": 1,
            "mode": mode,
            "byte_length": reply.stat().st_size,
            "sha256": hashlib.sha256(reply.read_bytes()).hexdigest(),
            "message_id": message_id,
            "message_time": "2026-12-19T10:00:00Z",
            "extracted_at": "2026-12-19T10:00:05Z",
            "session_id": "s1",
        }
        if checks_pass is not None:
            obj["checks"] = {
                "required_lines": [
                    {"index": 0, "matches": 1 if checks_pass else 0, "pass": checks_pass},
                    {"index": 1, "matches": 1 if checks_pass else 0, "pass": checks_pass},
                ],
                "terminal_line": {"pass": checks_pass},
            }
        receipt.write_text(json.dumps(obj))
        return reply, receipt

    def handover(self, round_id: str, brief: Path, key: str | None = None) -> str:
        args = ["orchestrate", "handover", "--round", round_id, "--session", "s1", "--brief", str(brief),
                "--role", "thinker", "--model", "Astra-6.3-medium", "--purpose", "consultation"]
        if key:
            args += ["--key", key]
        return self.run_json(*args)["delivery_id"]

    def test_default_off_writes_nothing(self) -> None:
        out = self.run_json(
            "orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "none",
            "--locator", str(self.round_dir),
        )
        self.assertFalse(out["enabled"])
        self.assertEqual(out["action"], "disabled")
        self.assertFalse(self.config.exists())
        self.assertFalse(self.data.exists())

    def test_normal_saved_capture_repaired_refinement_lost_withdrawn(self) -> None:
        self.run_json("enable", "orchestrate")
        opened = self.run_json(
            "orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "required",
            "--locator", str(self.round_dir),
        )
        self.assertEqual(opened["action"], "opened")
        self.assertTrue(opened["anchor_captured"] is False)
        rid = opened["round_id"]
        b1 = self.make_brief("1-brief.md")
        d1 = self.handover(rid, b1)
        reply1, receipt1 = self.make_reply_files("1-reply")
        r1 = self.run_json(
            "orchestrate", "receive", "--delivery", d1, "--session", "s1",
            "--file", str(reply1), "--receipt", str(receipt1),
        )
        self.assertEqual(r1["observation"]["arrival"], "paste")
        self.assertEqual(r1["observation"]["acquisition"], "acquired")
        self.assertEqual(r1["observation"]["contract"], "satisfied")
        self.assertEqual(r1["observation"]["recovery"], "none")
        self.assertEqual(r1["observation"]["authority"], "candidate")
        self.assertEqual(r1["delivery_outcome_so_far"], "unresolved")
        auth1 = self.run_json(
            "orchestrate", "authority", "--delivery", d1, "--session", "s1",
            "--observation", r1["observation_id"], "--authority", "accepted",
        )
        self.assertEqual(auth1["delivery_outcome_so_far"], "clean")
        dis1 = self.run_json(
            "orchestrate", "dispose", "--delivery", d1, "--session", "s1", "--disposition", "used_as_is"
        )
        self.assertEqual(dis1["acquisition_outcome"], "clean")
        self.assertTrue(dis1["receipt"]["usable"])

        # saved file + voluntary refinement remains clean
        b2 = self.make_brief("2-brief.md")
        d2 = self.handover(rid, b2)
        saved_reply, _ = self.make_reply_files("2-saved")
        rs = self.run_json(
            "orchestrate", "receive", "--delivery", d2, "--session", "s1",
            "--file", str(saved_reply), "--arrival", "owner_file", "--recovery", "none",
        )
        self.assertEqual(rs["observation"]["acquisition"], "acquired")
        self.assertEqual(rs["observation"]["contract"], "satisfied")
        self.assertEqual(rs["observation"]["authority"], "candidate")
        self.run_json(
            "orchestrate", "authority", "--delivery", d2, "--session", "s1",
            "--observation", rs["observation_id"], "--authority", "accepted",
        )
        refined_reply, refined_receipt = self.make_reply_files(
            "2-refined", mode="refinement-diff-applied", checks_pass=None, message_id="msg_2"
        )
        rr = self.run_json(
            "orchestrate", "receive", "--delivery", d2, "--session", "s1",
            "--file", str(refined_reply), "--receipt", str(refined_receipt),
        )
        self.assertEqual(rr["observations_count"], 2)
        self.assertEqual(rr["delivery_outcome_so_far"], "clean")
        self.run_json("orchestrate", "dispose", "--delivery", d2, "--session", "s1", "--disposition", "used_with_changes")

        # capture-only then repaired marker restoration -> recovered
        b3 = self.make_brief("3-brief.md")
        d3 = self.handover(rid, b3)
        cap_reply, cap_receipt = self.make_reply_files(
            "3-capture", valid=False, mode="capture-only", checks_pass=False, message_id="msg_3"
        )
        rc = self.run_json(
            "orchestrate", "receive", "--delivery", d3, "--session", "s1",
            "--file", str(cap_reply), "--receipt", str(cap_receipt),
        )
        self.assertEqual(rc["observation"]["acquisition"], "capture_only")
        self.assertEqual(rc["observation"]["contract"], "not_satisfied")
        self.assertEqual(rc["delivery_outcome_so_far"], "unresolved")
        self.run_json(
            "orchestrate", "authority", "--delivery", d3, "--session", "s1",
            "--observation", rc["observation_id"], "--authority", "accepted",
        )
        rep_reply, rep_receipt = self.make_reply_files(
            "3-repaired", mode="capture-only+marker-restored", checks_pass=True, message_id="msg_4"
        )
        rrep = self.run_json(
            "orchestrate", "receive", "--delivery", d3, "--session", "s1",
            "--file", str(rep_reply), "--receipt", str(rep_receipt),
            "--acquisition", "acquired", "--contract", "satisfied", "--recovery", "marker_restore",
            "--authority", "accepted",
        )
        self.assertEqual(rrep["delivery_outcome_so_far"], "recovered")
        dis3 = self.run_json("orchestrate", "dispose", "--delivery", d3, "--session", "s1", "--disposition", "used_as_is")
        self.assertEqual(dis3["acquisition_outcome"], "recovered")

        # lost arrival and withdrawn delivery
        b4 = self.make_brief("4-brief.md")
        d4 = self.handover(rid, b4)
        rlost = self.run_json(
            "orchestrate", "receive", "--delivery", d4, "--session", "s1",
            "--arrival", "none", "--acquisition", "failed",
        )
        self.assertEqual(rlost["delivery_outcome_so_far"], "unresolved")
        dis4 = self.run_json("orchestrate", "dispose", "--delivery", d4, "--session", "s1", "--disposition", "not_used")
        self.assertEqual(dis4["acquisition_outcome"], "lost")

        b5 = self.make_brief("5-brief.md")
        d5 = self.handover(rid, b5)
        dis5 = self.run_json(
            "orchestrate", "dispose", "--delivery", d5, "--session", "s1",
            "--disposition", "not_used", "--withdrawn",
        )
        self.assertEqual(dis5["acquisition_outcome"], "withdrawn")

        human = self.run_cli(
            "orchestrate", "close", "--round", rid, "--session", "s1",
            "--outcome", "delivered", "--gate-result", "passed",
        )
        self.assertEqual(human.returncode, 0, human.stderr)
        self.assertIn("3/5 usable", human.stdout)
        closed = self.run_json(
            "orchestrate", "close", "--round", rid, "--session", "s1",
            "--outcome", "delivered", "--gate-result", "passed",
        )
        receipt = closed["receipt"]
        self.assertEqual(receipt["gate_result"], "passed")
        self.assertEqual(receipt["status"], "closed")
        m = receipt["measures"]
        self.assertEqual(m["handed_over"], 5)
        self.assertEqual(m["by_outcome"], {"clean": 2, "recovered": 1, "partial": 0, "lost": 1, "unresolved": 0, "withdrawn": 1})
        self.assertEqual(m["usable"], 3)
        self.assertEqual(m["resolved"], 4)
        self.assertEqual(m["clean"], 2)
        self.assertEqual(m["recovered"], 1)
        self.assertEqual(m["lost"], 1)
        self.assertEqual(m["open_deliveries"], 0)
        self.assertEqual(m["contributing_deliveries"], 3)
        self.assertEqual(m["dispositions"], {"used_as_is": 2, "used_with_changes": 1, "not_used": 2})
        self.assertEqual(m["usable_rate_of_handed_over"], 0.6)
        self.assertEqual(m["clean_first_pass_rate"], 0.4)
        self.assertEqual(m["usable_rate_of_resolved"], 0.75)
        self.assertEqual(m["recovery_causes"], {"marker_restore": 1})
        self.assertIsNone(m["business_tools_per_contributing_delivery"])
        rep = self.run_json("report", rid)
        self.assertEqual(rep["view"], "close_snapshot")

    def test_round_handoff_continuation_and_unresolved_child(self) -> None:
        first = self.run_json(
            "orchestrate", "open", "--session", "s1", "--kind", "implementation", "--gates", "none",
            "--locator", str(self.round_dir), "--on",
        )
        rid = first["round_id"]
        sus = self.run_json("orchestrate", "suspend", "--round", rid, "--session", "s1")
        self.assertEqual(sus["status"], "suspended")
        # default config remains off; same locator in the fresh handoff session resumes
        cont = self.run_json(
            "orchestrate", "open", "--session", "s2", "--kind", "implementation",
            "--locator", str(self.round_dir),
        )
        self.assertTrue(cont["enabled"])
        self.assertEqual(cont["reason"], "live_continuation")
        self.assertEqual(cont["round_id"], rid)
        self.assertEqual(cont["action"], "resumed")
        # open delivery left unresolved is flagged at close
        b = self.make_brief("6-brief.md")
        d = self.run_json(
            "orchestrate", "handover", "--round", rid, "--session", "s2", "--brief", str(b)
        )["delivery_id"]
        closed = self.run_json(
            "orchestrate", "close", "--round", rid, "--session", "s2", "--outcome", "partial",
        )
        self.assertEqual(closed["receipt"]["gate_result"], "not_applicable")
        self.assertEqual(closed["receipt"]["children"]["unresolved"], [d])
        self.assertEqual(closed["receipt"]["measures"]["open_deliveries"], 1)
        self.assertEqual(closed["receipt"]["measures"]["handed_over"], 1)
        # a late child write against an already-closed parent is rejected explicitly
        late = self.run_cli(
            "--json", "orchestrate", "dispose", "--delivery", d, "--session", "s2", "--disposition", "used_as_is"
        )
        self.assertNotEqual(late.returncode, 0)
        self.assertIn("parent round already closed", late.stderr)

    def test_receive_duplicate_and_profile_missing(self) -> None:
        self.run_json("enable", "orchestrate")
        rid = self.run_json(
            "orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "none",
            "--locator", str(self.round_dir),
        )["round_id"]
        b = self.make_brief("7-brief.md", profile=False)
        h = self.run_json(
            "orchestrate", "handover", "--round", rid, "--session", "s1", "--brief", str(b),
            "--key", "handover-7",
        )
        self.assertFalse(h["profile_present"])
        dup = self.run_json(
            "orchestrate", "handover", "--round", rid, "--session", "s1", "--brief", str(b),
            "--key", "handover-7",
        )
        self.assertEqual(dup["action"], "duplicate_handover_noop")
        reply, receipt = self.make_reply_files("7-reply")
        args = [
            "orchestrate", "receive", "--delivery", h["delivery_id"], "--session", "s1",
            "--file", str(reply), "--receipt", str(receipt), "--contract", "satisfied", "--key", "obs-7",
        ]
        first = self.run_json(*args)
        second = self.run_json(*args)
        self.assertEqual(first["action"], "received")
        self.assertEqual(second["action"], "duplicate_receive_noop")
        self.assertEqual(second["observations_count"], 1)

    def test_execution_capture_for_round_is_read_only(self) -> None:
        oc = self.dir / "opencode.db"
        make_opencode_db(oc)
        before = hashlib.sha256(oc.read_bytes()).hexdigest()
        self.run_json("enable", "orchestrate")
        opened = self.run_json(
            "orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "required",
            "--locator", str(self.round_dir), "--opencode-db", str(oc),
        )
        self.assertTrue(opened["anchor_captured"])
        rid = opened["round_id"]
        b = self.make_brief("8-brief.md")
        d = self.run_json(
            "orchestrate", "handover", "--round", rid, "--session", "s1", "--brief", str(b)
        )["delivery_id"]
        reply, receipt = self.make_reply_files("8-reply")
        self.run_json(
            "orchestrate", "receive", "--delivery", d, "--session", "s1",
            "--file", str(reply), "--receipt", str(receipt),
        )
        self.run_json("orchestrate", "dispose", "--delivery", d, "--session", "s1", "--disposition", "used_as_is")
        closed = self.run_json(
            "orchestrate", "close", "--round", rid, "--session", "s1",
            "--outcome", "delivered", "--gate-result", "passed", "--opencode-db", str(oc),
        )
        effort = closed["receipt"]["effort"]
        self.assertEqual(effort["coverage"], "exact_scoped")
        self.assertEqual(effort["business_tools"], 1)
        self.assertEqual(effort["measurement_calls"], 2)
        self.assertEqual(effort["elapsed_ms"], 2000)
        measures = closed["receipt"]["measures"]
        self.assertEqual(measures["business_tools_per_contributing_delivery"], 1.0)
        self.assertGreater(measures["agent_active_s_per_contributing_delivery"], 0)
        self.assertEqual(hashlib.sha256(oc.read_bytes()).hexdigest(), before)


if __name__ == "__main__":
    unittest.main()
