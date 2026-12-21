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


class OpenCodeFixture:
    def __init__(self, path: Path):
        self.path = path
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
        self.sessions = set()
        con.commit()
        con.close()

    def add_session(self, sid: str) -> None:
        con = sqlite3.connect(self.path)
        if sid not in self.sessions:
            con.execute("INSERT INTO session_v2 VALUES (?)", (sid,))
            self.sessions.add(sid)
        con.commit()
        con.close()

    def add_assistant(self, sid: str, mid: str, created: int, completed: int | None) -> None:
        self.add_session(sid)
        t = {"created": created}
        if completed is not None:
            t["completed"] = completed
        con = sqlite3.connect(self.path)
        con.execute(
            "INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
            (mid, sid, "assistant", 1, created, completed or created + 1, json.dumps({"time": t})),
        )
        con.commit()
        con.close()

    def tool(self, sid: str, mid: str, ordinal: int, ran: int, completed: int | None,
             status: str, call: str, command: str, tool_name: str = "shell",
             input_obj: dict | None = None) -> None:
        self.add_session(sid)
        inp = {"command": command} if input_obj is None else input_obj
        data = {
            "name": tool_name,
            "executed": False,
            "state": {"status": status, "input": inp},
            "time": {"created": ran},
        }
        if ran is not None:
            data["time"]["ran"] = ran
        if completed is not None:
            data["time"]["completed"] = completed
        con = sqlite3.connect(self.path)
        con.execute(
            "INSERT INTO session_part VALUES (?,?,?,?,?,?,?,?)",
            (mid, sid, ordinal, "tool", call, ran, completed or ran, json.dumps(data)),
        )
        con.commit()
        con.close()

    def set_tool_status(self, mid: str, status: str, completed: int | None = None, ordinal: int = 1) -> None:
        con = sqlite3.connect(self.path)
        payload = json.loads(con.execute(
            "SELECT data FROM session_part WHERE message_id = ? AND ordinal = ?", (mid, ordinal)
        ).fetchone()[0])
        payload["state"]["status"] = status
        if completed is not None:
            payload["time"]["completed"] = completed
            con.execute(
                "UPDATE session_part SET time_updated = ?, data = ? WHERE message_id = ? AND ordinal = ?",
                (completed, json.dumps(payload), mid, ordinal),
            )
        else:
            con.execute(
                "UPDATE session_part SET data = ? WHERE message_id = ? AND ordinal = ?",
                (json.dumps(payload), mid, ordinal),
            )
        con.commit()
        con.close()


class EffortBreakTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.config = self.dir / "config" / "config.toml"
        self.data = self.dir / "data"
        self.oc = self.dir / "opencode.db"
        self.fixture = OpenCodeFixture(self.oc)
        self.batch = self.dir / "batch.md"
        self.batch.write_text("batch")
        self.env = dict(os.environ)
        self.env["WEVAL_CONFIG"] = str(self.config)
        self.env["WEVAL_DATA_DIR"] = str(self.data)
        self.env["WEVAL_OPENCODE_DB"] = str(self.oc)
        self.env["HUNTING_ROOT"] = str(self.dir / "hunting")
        self._n = 0

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(WEVAL), *args], text=True, capture_output=True, env=self.env)

    def run_json(self, *args: str) -> dict:
        res = self.run_cli("--json", *args)
        if res.returncode != 0:
            self.fail(f"weval {' '.join(args)} failed rc={res.returncode}: {res.stderr}\n{res.stdout}")
        return json.loads(res.stdout)

    def test_orchestrate_missing_invocation_reported_and_ratio_withheld(self) -> None:
        round_dir = self.dir / "round"
        (round_dir / "replies").mkdir(parents=True)
        brief = round_dir / "1-brief.md"
        brief.write_text("brief")
        (round_dir / "replies" / "1-brief.md.profile.json").write_text(json.dumps({
            "required_lines": [], "terminal_line": "COMPLETE", "version": 1,
        }))
        self.fixture.tool("s1", "m_open", 1, 1000, None, "running", "c_open", "weval orchestrate open --session s1 --kind design")
        self.fixture.tool("s1", "m_biz", 1, 1200, 1300, "completed", "c_biz", "python3 check.py brief")
        self.fixture.tool("s1", "m_sus", 1, 2000, None, "running", "c_sus", "weval orchestrate suspend --round r --session s1")
        self.run_json("enable", "orchestrate")
        opened = self.run_json(
            "orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "required",
            "--locator", str(round_dir),
        )
        rid = opened["round_id"]
        self.assertTrue(opened["anchor_captured"])
        d = self.run_json(
            "orchestrate", "handover", "--round", rid, "--session", "s1", "--brief", str(brief)
        )["delivery_id"]
        reply = round_dir / "replies" / "1-reply.md"
        reply.write_text("COMPLETE\n")
        r = self.run_json(
            "orchestrate", "resolve", "--delivery", d, "--session", "s1",
            "--file", str(reply), "--route", "owner_file", "--stage", "first",
        )
        self.assertEqual(r["acquisition_outcome"], "clean")
        sus = self.run_json("orchestrate", "suspend", "--round", rid, "--session", "s1")
        self.assertTrue(sus["slice_captured"])
        # resume in s2 with no captured open boundary (no open tool in db for s2)
        cont = self.run_json("orchestrate", "open", "--session", "s2", "--locator", str(round_dir))
        self.assertEqual(cont["round_id"], rid)
        self.assertFalse(cont["anchor_captured"])
        self.fixture.tool("s2", "m_close", 1, 5000, None, "running", "c_close", "weval orchestrate close --round r --session s2")
        closed = self.run_json(
            "orchestrate", "close", "--round", rid, "--session", "s2",
            "--outcome", "delivered", "--gate-result", "passed",
        )
        effort = closed["receipt"]["effort"]
        self.assertEqual(effort["captured_slices"], 1)
        self.assertEqual(effort["expected_slices"], 2)
        self.assertEqual(effort["missing_slices"], 1)
        self.assertEqual(effort["coverage"], "partial")
        self.assertEqual(effort["scope"], "direct_sessions")
        measures = closed["receipt"]["measures"]
        self.assertEqual(measures["handed_over"], 1)
        self.assertEqual(measures["by_outcome"]["clean"], 1)
        self.assertNotIn("contributing_deliveries", measures)
        self.assertNotIn("business_tools_per_contributing_delivery", measures)
        self.assertNotIn("agent_active_s_per_contributing_delivery", measures)

    def test_missing_middle_and_first_slices_and_unavailable_preserved(self) -> None:
        # first invocation suspend missing anchors, second closes successfully -> missing boundary exposed
        self.fixture.tool("s1", "m_open1", 1, 1000, None, "running", "c_open1", "weval hunting open --session s1 --purpose apply")
        self.run_json("enable", "hunting")
        first = self.run_json(
            "hunting", "open", "--session", "s1", "--purpose", "apply", "--locator", str(self.batch),
        )
        run = first["run_id"]
        self.assertEqual(first["action"], "opened")
        self.assertTrue(first["anchor_captured"])
        failed_sus = self.run_json("hunting", "suspend", "--run", run, "--session", "s1")
        self.assertFalse(failed_sus["slice_captured"])
        self.fixture.tool("s2", "m_open2", 1, 3000, None, "running", "c_open2", "weval hunting open --session s2 --purpose apply")
        resumed = self.run_json(
            "hunting", "open", "--session", "s2", "--purpose", "apply", "--locator", str(self.batch),
        )
        self.assertEqual(resumed["run_id"], run)
        self.fixture.tool("s2", "m_biz", 1, 3300, 3500, "completed", "c_biz", "python3 tools/hunting_state.py record")
        self.fixture.tool("s2", "m_close", 1, 4000, None, "running", "c_close", "weval hunting close --run r --session s2")
        closed = self.run_json("hunting", "close", "--run", run, "--session", "s2", "--outcome", "completed")
        effort = closed["receipt"]["effort"]
        self.assertEqual(effort["captured_slices"], 1)
        self.assertEqual(effort["expected_slices"], 2)
        self.assertEqual(effort["missing_slices"], 1)
        self.assertEqual(effort["coverage"], "partial")
        self.assertEqual(effort["business_tools"], 1)

        # failed middle invocation between two successful ones is counted missing
        self.fixture.tool("t1", "m_o", 1, 1000, None, "running", "o1", "weval hunting open --session t1 --purpose apply")
        self.fixture.tool("t1", "m_sus", 1, 1500, None, "running", "s1", "weval hunting suspend --run x --session t1")
        self.fixture.tool("t2", "m_o2", 1, 3000, None, "running", "o2", "weval hunting open --session t2 --purpose apply")
        # t2 has open tool but no suspend tool -> failed middle suspend
        self.fixture.tool("t3", "m_o3", 1, 5000, None, "running", "o3", "weval hunting open --session t3 --purpose apply")
        self.fixture.tool("t3", "m_biz3", 1, 5200, 5300, "completed", "b3", "python3 tools/hunting_state.py record")
        self.fixture.tool("t3", "m_close3", 1, 6000, None, "running", "c3", "weval hunting close --run r --session t3")
        batch2 = self.dir / "batch2.md"; batch2.write_text("batch")
        run2 = self.run_json("hunting", "open", "--session", "t1", "--purpose", "apply", "--locator", str(batch2))["run_id"]
        self.assertTrue(self.run_json("hunting", "suspend", "--run", run2, "--session", "t1")["slice_captured"])
        self.run_json("hunting", "open", "--session", "t2", "--purpose", "apply", "--locator", str(batch2))
        self.assertFalse(self.run_json("hunting", "suspend", "--run", run2, "--session", "t2")["slice_captured"])
        self.run_json("hunting", "open", "--session", "t3", "--purpose", "apply", "--locator", str(batch2))
        closed2 = self.run_json("hunting", "close", "--run", run2, "--session", "t3", "--outcome", "completed")
        ef2 = closed2["receipt"]["effort"]
        self.assertEqual(ef2["captured_slices"], 2)
        self.assertEqual(ef2["expected_slices"], 3)
        self.assertEqual(ef2["missing_slices"], 1)
        self.assertEqual(ef2["business_tools"], 1)

        # no captured slices at all -> unavailable preserved with slice counts
        self.fixture.tool("u1", "m_uo", 1, 1000, None, "running", "uopen", "weval hunting open --session u1 --purpose apply")
        batch3 = self.dir / "batch3.md"; batch3.write_text("batch")
        run3 = self.run_json("hunting", "open", "--session", "u1", "--purpose", "apply", "--locator", str(batch3))["run_id"]
        self.fixture.tool("u2", "m_uc", 1, 3000, None, "running", "uclose", "weval hunting close --run r --session u2")
        closed3 = self.run_json("hunting", "close", "--run", run3, "--session", "u2", "--outcome", "completed")
        ef3 = closed3["receipt"]["effort"]
        self.assertEqual(ef3["coverage"], "unavailable")
        self.assertEqual(ef3["captured_slices"], 0)
        self.assertEqual(ef3["expected_slices"], 1)
        self.assertEqual(ef3["missing_slices"], 1)

    def test_open_reentry_preserves_start_and_session_change_exposes_gap(self) -> None:
        self.fixture.tool("s1", "m_open1", 1, 1000, None, "running", "c_open1", "weval hunting open --session s1 --purpose apply")
        self.run_json("enable", "hunting")
        opened = self.run_json(
            "hunting", "open", "--session", "s1", "--purpose", "apply", "--locator", str(self.batch),
        )
        run = opened["run_id"]
        # first open command finished; record business work and a second open on the same session/locator
        self.fixture.set_tool_status("m_open1", "completed", 1050)
        self.fixture.tool("s1", "m_biz1", 1, 1200, 1300, "completed", "c_biz1", "business one")
        self.fixture.tool("s1", "m_open2", 1, 1600, None, "running", "c_open2", "weval hunting open --session s1 --purpose apply")
        attached = self.run_json(
            "hunting", "open", "--session", "s1", "--purpose", "apply", "--locator", str(self.batch),
        )
        self.assertEqual(attached["run_id"], run)
        self.assertEqual(attached["action"], "attached")
        self.fixture.set_tool_status("m_open2", "completed", 1650)
        self.fixture.tool("s1", "m_biz2", 1, 2000, 2100, "completed", "c_biz2", "business two")
        self.fixture.tool("s1", "m_close", 1, 3000, None, "running", "c_close", "weval hunting close --run r --session s1")
        closed = self.run_json("hunting", "close", "--run", run, "--session", "s1", "--outcome", "completed")
        effort = closed["receipt"]["effort"]
        self.assertEqual(effort["business_tools"], 2)
        self.assertEqual(effort["elapsed_ms"], 2000)
        self.assertEqual(effort["missing_slices"], 0)

        # genuine unsuspended session change exposes missing prior coverage instead of silently restarting
        self.fixture.tool("a1", "m_a_open", 1, 1000, None, "running", "ca", "weval hunting open --session a1 --purpose apply")
        self.fixture.tool("a2", "m_b_open", 1, 4000, None, "running", "cb", "weval hunting open --session a2 --purpose apply")
        batch2 = self.dir / "batch-gap.md"; batch2.write_text("batch")
        run_gap = self.run_json("hunting", "open", "--session", "a1", "--purpose", "apply", "--locator", str(batch2))["run_id"]
        self.fixture.set_tool_status("m_a_open", "completed", 1050)
        self.fixture.tool("a1", "m_a_biz", 1, 1200, 1300, "completed", "c_abiz", "business before handoff")
        self.fixture.tool("a2", "m_b_biz", 1, 4200, 4300, "completed", "c_bbiz", "business after handoff")
        resume = self.run_json("hunting", "open", "--session", "a2", "--purpose", "apply", "--locator", str(batch2))
        self.assertEqual(resume["run_id"], run_gap)
        self.assertEqual(resume["action"], "resumed")
        self.assertTrue(resume["prior_slice_missing"])
        self.fixture.set_tool_status("m_b_open", "completed", 4050)
        self.fixture.tool("a2", "m_b_close", 1, 5000, None, "running", "c_bclose", "weval hunting close --run r --session a2")
        closed_gap = self.run_json("hunting", "close", "--run", run_gap, "--session", "a2", "--outcome", "completed")
        eg = closed_gap["receipt"]["effort"]
        self.assertEqual(eg["captured_slices"], 1)
        self.assertEqual(eg["expected_slices"], 2)
        self.assertEqual(eg["missing_slices"], 1)
        self.assertEqual(eg["business_tools"], 1)
        self.assertEqual(eg["elapsed_ms"], 1000)

    def test_result_no_cross_session_fallback_and_resumed_child_missing(self) -> None:
        # target opened in A, result in B without valid new anchor -> unavailable, not cross-session query
        self.fixture.tool("b1", "m_ro", 1, 1000, None, "running", "bro", "weval hunting open --session b1 --purpose apply")
        self.run_json("enable", "hunting")
        run = self.run_json("hunting", "open", "--session", "b1", "--purpose", "apply")["run_id"]
        self.fixture.tool("b1", "m_t", 1, 1500, None, "running", "bt", "weval hunting target --run u --session b1")
        c1 = self.run_json("hunting", "target", "--run", run, "--session", "b1", "--reference", "ref1")["cycle_id"]
        # unrelated business work in B2 must not be pulled into the target via A's old anchor
        self.fixture.tool("b2", "m_unrelated", 1, 1800, 1900, "completed", "b2biz", "unrelated earlier business work")
        self.fixture.tool("b2", "m_res", 1, 2500, None, "running", "bres", "weval hunting result --cycle c --session b2")
        res = self.run_json(
            "hunting", "result", "--cycle", c1, "--session", "b2",
            "--selection", "skip", "--execution", "not_attempted", "--sync", "ok",
        )
        effort = res["receipt"]["effort"]
        self.assertEqual(effort["coverage"], "unavailable")
        self.assertEqual(effort["captured_slices"], 0)
        self.assertEqual(effort["expected_slices"], 1)
        self.assertEqual(effort["missing_slices"], 1)
        self.assertNotIn("business_tools", effort)

        # resumed unfinished target exposes missing earlier slice and does not sum parent effort
        self.fixture.tool("r1", "m_r_open", 1, 1000, None, "running", "ropen", "weval hunting open --session r1 --purpose apply")
        batch = self.dir / "batch-resume.md"; batch.write_text("batch")
        run_p = self.run_json("hunting", "open", "--session", "r1", "--purpose", "apply", "--locator", str(batch))["run_id"]
        self.fixture.tool("r1", "m_r_target", 1, 1500, None, "running", "rt", "weval hunting target --run u --session r1")
        cp = self.run_json("hunting", "target", "--run", run_p, "--session", "r1", "--reference", "refX")["cycle_id"]
        self.fixture.tool("r1", "m_r_sus", 1, 2000, None, "running", "rsus", "weval hunting suspend --run u --session r1")
        self.run_json("hunting", "suspend", "--run", run_p, "--session", "r1")
        self.fixture.tool("r2", "m_r_open2", 1, 2500, None, "running", "ropen2", "weval hunting open --session r2 --purpose apply")
        self.run_json("hunting", "open", "--session", "r2", "--purpose", "apply", "--locator", str(batch))
        self.fixture.tool("r2", "m_r_target2", 1, 3000, None, "running", "rt2", "weval hunting target --run u --session r2")
        again = self.run_json("hunting", "target", "--run", run_p, "--session", "r2", "--reference", "refX")
        self.assertEqual(again["cycle_id"], cp)
        self.assertEqual(again["action"], "resumed")
        self.fixture.tool("r2", "m_r_biz", 1, 3200, 3300, "completed", "rbiz", "business after resume")
        self.fixture.tool("r2", "m_r_res", 1, 4000, None, "running", "rres", "weval hunting result --cycle c --session r2")
        out = self.run_json(
            "hunting", "result", "--cycle", cp, "--session", "r2",
            "--selection", "skip", "--execution", "not_attempted", "--sync", "ok",
        )
        pe = out["receipt"]["effort"]
        self.assertEqual(pe["captured_slices"], 1)
        self.assertEqual(pe["expected_slices"], 2)
        self.assertEqual(pe["missing_slices"], 1)
        self.assertEqual(pe["business_tools"], 1)
        self.assertEqual(pe["coverage"], "partial")


if __name__ == "__main__":
    unittest.main()
