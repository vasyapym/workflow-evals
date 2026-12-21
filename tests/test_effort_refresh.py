#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_effort_breaks import OpenCodeFixture  # noqa: E402
from v2_helpers import V2Base  # noqa: E402


class EffortRefreshTests(V2Base):
    def make_provisional_round(self, oc: Path):
        fx = OpenCodeFixture(oc)
        fx.add_assistant("s1", "a0", 900, 1400)
        fx.tool("s1", "m_open", 1, 1000, None, "running", "c_open",
                "weval orchestrate open --session s1 --kind design")
        fx.tool("s1", "m_biz", 1, 1200, 1300, "completed", "c_biz", "python3 check.py brief")
        fx.add_assistant("s1", "m_close", 1900, None)
        fx.tool("s1", "m_close", 1, 2000, None, "running", "c_close",
                "weval orchestrate close --round r --session s1")
        self.env["WEVAL_OPENCODE_DB"] = str(oc)
        self.enable()
        opened = self.run_json(
            "orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "none",
            "--locator", str(self.dir / "round-effort"), "--opencode-db", str(oc),
        )
        self.assertTrue(opened["anchor_captured"])
        rid = opened["round_id"]
        d = self.handover(rid, self.make_brief("1-brief.md"))
        p, _ = self.make_reply("1-reply")
        self.resolve(d, "--file", str(p), "--stage", "first")
        closed = self.run_json(
            "orchestrate", "close", "--round", rid, "--session", "s1",
            "--outcome", "delivered", "--gate-result", "not_applicable", "--opencode-db", str(oc),
        )
        return fx, rid, d, closed

    def store_snapshot(self) -> dict:
        db = self.data / "evals.db"
        con = sqlite3.connect(db)
        try:
            ev = con.execute("SELECT COUNT(*), MAX(seq) FROM events").fetchone()
            facts = con.execute("SELECT COUNT(*) FROM execution_facts").fetchall()
            binds = con.execute("SELECT workflow, locator_key, unit_id, active, released_at FROM bindings ORDER BY workflow, locator_key").fetchall()
        finally:
            con.close()
        return {"sha": hashlib.sha256(db.read_bytes()).hexdigest(), "events": ev, "facts": facts, "bindings": binds}

    def test_refresh_settles_crossing_assistant_late_inside_tool_and_ignores_outside(self) -> None:
        oc = self.dir / "opencode.db"
        fx, rid, delivery, closed = self.make_provisional_round(oc)
        eff = closed["receipt"]["effort"]
        self.assertTrue(eff["provisional"])
        self.assertEqual(eff["scope"], "direct_sessions")
        self.assertEqual(eff["agent_active_ms"], 500)
        self.assertEqual(eff["business_tools"], 1)
        self.assertEqual(eff["measurement_calls"], 1)
        self.assertEqual(eff["captured_slices"], 1)
        self.assertEqual(eff["expected_slices"], 1)
        self.assertEqual(closed["notice"], None)
        snap_before = self.store_snapshot()

        # Later source changes: complete the crossing close turn, add a late tool
        # inside the original slice, and add later/out-of-slice activity.
        fx.add_assistant("s1", "a_late", 2500, None)
        fx.tool("s1", "m_biz2", 1, 1500, 1700, "completed", "c_biz2", "late business inside")
        fx.tool("s1", "m_biz3", 1, 2500, 2600, "completed", "c_biz3", "later business outside")
        con = sqlite3.connect(oc)
        data = json.loads(con.execute("SELECT data FROM session_message WHERE id='m_close'").fetchone()[0])
        data["time"]["completed"] = 2500
        con.execute("UPDATE session_message SET data=? WHERE id='m_close'", (json.dumps(data),))
        con.commit()
        con.close()

        rep = self.run_json("report", rid, "--opencode-db", str(oc))
        self.assertEqual(rep["view"], "close_snapshot")
        self.assertEqual(rep["receipt"], closed["receipt"])
        self.assertEqual(rep["receipt"]["effort"]["agent_active_ms"], 500)
        self.assertTrue(rep["receipt"]["effort"]["provisional"])
        refresh = rep["effort_refresh"]
        self.assertEqual(refresh["status"], "settled")
        fresh = refresh["effort"]
        self.assertEqual(fresh["scope"], "direct_sessions")
        self.assertFalse(fresh["provisional"])
        self.assertEqual(fresh["coverage"], "exact_scoped")
        self.assertEqual(fresh["agent_active_ms"], 700)
        self.assertEqual(fresh["agent_active_s"], 0.7)
        self.assertEqual(fresh["business_tools"], 2)
        self.assertEqual(fresh["measurement_calls"], 1)
        self.assertEqual(fresh["captured_slices"], 1)
        self.assertEqual(fresh["expected_slices"], 1)
        self.assertEqual(fresh["missing_slices"], 0)
        self.assertEqual(fresh["anchors"], "exact_scoped")
        # Refresh never writes store rows, execution facts or bindings.
        self.assertEqual(self.store_snapshot(), snap_before)
        # No automatic refresh without the explicit flag, including delivery reports.
        rep_plain = self.run_json("report", rid)
        self.assertNotIn("effort_refresh", rep_plain)
        rep_delivery = self.run_json("report", delivery, "--opencode-db", str(oc))
        self.assertNotIn("effort_refresh", rep_delivery)
        human = self.run_cli("report", rid, "--opencode-db", str(oc))
        self.assertIn("close snapshot direct", human.stdout)
        self.assertIn("refreshed direct (settled; original close was provisional)", human.stdout)
        self.assertIn("0.7s active", human.stdout)
        self.assertIn("2 business tools", human.stdout)
        # History/friction/compare/export do not attempt a reread.
        hist = self.run_json("history", "--workflow", "orchestrate")
        self.assertNotIn("effort_refresh", json.dumps(hist))
        fr = self.run_json("friction", "--workflow", "orchestrate")
        self.assertNotIn("effort_refresh", json.dumps(fr))
        out = self.dir / "exp"
        ex = self.run_json("export", "--workflow", "orchestrate", "--out", str(out))
        self.assertNotIn("effort_refresh", Path(ex["json"]).read_text())

    def test_refresh_remains_provisional_while_interval_settles_later(self) -> None:
        oc = self.dir / "opencode.db"
        fx, rid, _, closed = self.make_provisional_round(oc)
        rep = self.run_json("report", rid, "--opencode-db", str(oc))
        self.assertEqual(rep["receipt"], closed["receipt"])
        self.assertEqual(rep["effort_refresh"]["status"], "provisional")
        self.assertTrue(rep["effort_refresh"]["effort"]["provisional"])
        self.assertEqual(rep["effort_refresh"]["effort"]["agent_active_ms"], 500)
        # An unrelated later running message does not contaminate the envelope.
        fx.add_assistant("s1", "a_later_running", 2600, None)
        rep2 = self.run_json("report", rid, "--opencode-db", str(oc))
        self.assertEqual(rep2["effort_refresh"]["status"], "provisional")
        self.assertEqual(rep2["effort_refresh"]["effort"]["agent_active_ms"], 500)

    def test_refresh_unavailable_preserves_original_snapshot(self) -> None:
        oc = self.dir / "opencode.db"
        fx, rid, _, closed = self.make_provisional_round(oc)
        # Remove an originally observed executed business tool: losing evidence must not shrink envelope.
        con = sqlite3.connect(oc)
        con.execute("DELETE FROM session_part WHERE message_id = 'm_biz'")
        con.commit()
        con.close()
        rep = self.run_json("report", rid, "--opencode-db", str(oc))
        self.assertEqual(rep["receipt"], closed["receipt"])
        self.assertEqual(rep["effort_refresh"], {"status": "unavailable", "effort": None})
        human = self.run_cli("report", rid, "--opencode-db", str(oc))
        self.assertIn("refreshed effort unavailable", human.stdout)
        self.assertIn("original close snapshot was provisional", human.stdout)
        self.assertIn("close snapshot direct", human.stdout)
        # Deleted source DB also keeps the stored immutable receipt.
        oc.unlink()
        rep2 = self.run_json("report", rid, "--opencode-db", str(oc))
        self.assertEqual(rep2["receipt"], closed["receipt"])
        self.assertEqual(rep2["effort_refresh"], {"status": "unavailable", "effort": None})
        # Non-provisional v2 round omits effort_refresh entirely.
        rid2 = self.open_round(locator=self.dir / "round-noprovisional")["round_id"]
        d2 = self.handover(rid2, self.make_brief("2-brief.md"))
        p, _ = self.make_reply("2-reply")
        self.resolve(d2, "--file", str(p), "--stage", "first")
        self.close_round(rid2, outcome="delivered", gate_result="not_applicable")
        rep3 = self.run_json("report", rid2, "--opencode-db", str(oc))
        self.assertNotIn("effort_refresh", rep3)

    def test_missing_slices_preserved_by_refresh(self) -> None:
        oc = self.dir / "opencode.db"
        fx = OpenCodeFixture(oc)
        fx.tool("s1", "m_open", 1, 1000, None, "running", "c_open",
                "weval orchestrate open --session s1 --kind design")
        fx.tool("s1", "m_biz", 1, 1200, 1300, "completed", "c_biz", "business")
        fx.add_assistant("s1", "m_sus", 1900, None)
        fx.tool("s1", "m_sus", 1, 2000, None, "running", "c_sus",
                "weval orchestrate suspend --round r --session s1")
        fx.tool("s2", "m_close2", 1, 4000, None, "running", "c_close2",
                "weval orchestrate close --round r --session s2")
        self.env["WEVAL_OPENCODE_DB"] = str(oc)
        self.enable()
        rid = self.run_json(
            "orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "none",
            "--locator", str(self.dir / "round-slices"), "--opencode-db", str(oc),
        )["round_id"]
        d = self.handover(rid, self.make_brief("1-brief.md"))
        p, _ = self.make_reply("1-reply")
        self.resolve(d, "--file", str(p), "--stage", "first")
        sus = self.run_json("orchestrate", "suspend", "--round", rid, "--session", "s1")
        self.assertTrue(sus["slice_captured"])
        cont = self.run_json("orchestrate", "open", "--session", "s2", "--locator", str(self.dir / "round-slices"))
        self.assertEqual(cont["round_id"], rid)
        self.assertFalse(cont["anchor_captured"])
        closed = self.run_json(
            "orchestrate", "close", "--round", rid, "--session", "s2",
            "--outcome", "delivered", "--gate-result", "not_applicable", "--opencode-db", str(oc),
        )
        eff = closed["receipt"]["effort"]
        self.assertEqual(eff["captured_slices"], 1)
        self.assertEqual(eff["expected_slices"], 2)
        self.assertEqual(eff["missing_slices"], 1)
        self.assertTrue(eff["provisional"])
        # Settle the captured slice; the missing slice is still preserved, not fabricated.
        con = sqlite3.connect(oc)
        data = json.loads(con.execute("SELECT data FROM session_message WHERE id='m_sus'").fetchone()[0])
        data["time"]["completed"] = 2300
        con.execute("UPDATE session_message SET data=? WHERE id='m_sus'", (json.dumps(data),))
        con.commit()
        con.close()
        rep = self.run_json("report", rid, "--opencode-db", str(oc))
        self.assertEqual(rep["receipt"], closed["receipt"])
        refresh = rep["effort_refresh"]
        self.assertEqual(refresh["status"], "settled")
        fresh = refresh["effort"]
        self.assertEqual(fresh["captured_slices"], 1)
        self.assertEqual(fresh["expected_slices"], 2)
        self.assertEqual(fresh["missing_slices"], 1)
        self.assertEqual(fresh["coverage"], "partial")
        self.assertEqual(fresh["provisional"], False)

    def test_overlapping_captured_slices_yield_null_active_and_partial_coverage(self) -> None:
        oc = self.dir / "opencode.db"
        fx = OpenCodeFixture(oc)
        fx.tool("s1", "m_open", 1, 1000, None, "running", "c_open",
                "weval orchestrate open --session s1 --kind design")
        fx.tool("s1", "m_biz", 1, 1200, 1300, "completed", "c_biz", "business")
        fx.tool("s1", "m_sus", 1, 2000, None, "running", "c_sus",
                "weval orchestrate suspend --round r --session s1")
        fx.tool("s2", "m_open2", 1, 1500, None, "running", "c_open2",
                "weval orchestrate open --session s2 --kind design")
        fx.tool("s2", "m_close2", 1, 3000, None, "running", "c_close2",
                "weval orchestrate close --round r --session s2")
        self.env["WEVAL_OPENCODE_DB"] = str(oc)
        self.enable()
        rid = self.run_json(
            "orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "none",
            "--locator", str(self.dir / "round-overlap"), "--opencode-db", str(oc),
        )["round_id"]
        d = self.handover(rid, self.make_brief("1-brief.md"))
        p, _ = self.make_reply("1-reply")
        self.resolve(d, "--file", str(p), "--stage", "first")
        self.assertTrue(self.run_json("orchestrate", "suspend", "--round", rid, "--session", "s1")["slice_captured"])
        cont = self.run_json("orchestrate", "open", "--session", "s2", "--locator", str(self.dir / "round-overlap"))
        self.assertEqual(cont["round_id"], rid)
        closed = self.run_json(
            "orchestrate", "close", "--round", rid, "--session", "s2",
            "--outcome", "delivered", "--gate-result", "not_applicable", "--opencode-db", str(oc),
        )
        eff = closed["receipt"]["effort"]
        self.assertEqual(eff["captured_slices"], 2)
        self.assertEqual(eff["expected_slices"], 2)
        self.assertIsNone(eff["agent_active_ms"])
        self.assertIsNone(eff["agent_active_s"])
        self.assertEqual(eff["coverage"], "partial")
        self.assertEqual(eff["scope"], "direct_sessions")


if __name__ == "__main__":
    unittest.main()
