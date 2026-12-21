#!/usr/bin/env python3
from __future__ import annotations

import argparse
import contextlib
import importlib.machinery
import importlib.util
import io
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
sys.path.insert(0, str(ROOT))
import probe  # noqa: E402


def load_weval_module():
    loader = importlib.machinery.SourceFileLoader("weval_review_mod", str(WEVAL))
    spec = importlib.util.spec_from_loader("weval_review_mod", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class ProbeBreakTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.db = self.dir / "opencode.db"
        self.con = sqlite3.connect(self.db)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(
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
        self.con.execute("INSERT INTO session_v2 VALUES ('s1')")
        self.con.commit()

    def tearDown(self) -> None:
        self.con.close()
        self.tmp.cleanup()

    def tool(self, mid: str, ordinal: int, ran: int | None, completed: int | None,
             status: str, call: str, command: str | None = None,
             tool_name: str = "shell", input_obj: dict | None = None,
             created: int | None = None) -> None:
        if input_obj is None:
            input_obj = {"command": command} if command is not None else {}
        created = created if created is not None else (ran if ran is not None else 0)
        data = {
            "name": tool_name,
            "executed": False,
            "state": {"status": status, "input": input_obj},
            "time": {"created": created},
        }
        if ran is not None:
            data["time"]["ran"] = ran
        if completed is not None:
            data["time"]["completed"] = completed
        self.con.execute(
            "INSERT INTO session_part VALUES (?,?,?,?,?,?,?,?)",
            (mid, "s1", ordinal, "tool", call, created, completed or created, json.dumps(data)),
        )
        self.con.commit()

    def assistant(self, mid: str, created: int, completed: int | None) -> None:
        t = {"created": created}
        if completed is not None:
            t["completed"] = completed
        self.con.execute(
            "INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
            (mid, "s1", "assistant", 1, created, completed or created, json.dumps({"time": t})),
        )
        self.con.commit()

    def anchor(self, key: str, ran: int, mid: str = "m_anchor") -> dict:
        return {
            "message_id": mid,
            "ordinal": 1,
            "call_id": key,
            "tool_name": "shell",
            "status": "running",
            "part_created_ms": ran - 10,
            "ran_ms": ran,
            "completed_ms": None,
            "key": f"call:{key}",
            "source": "test",
        }

    def test_narrow_collector_match_and_adapter_setup_reads(self) -> None:
        open_a = self.anchor("open", 1000, "m_open")
        close_a = self.anchor("close", 5000, "m_close")
        self.tool("m_open", 1, 1000, 1050, "completed", "open", "weval hunting open --session s1 --purpose apply")
        self.tool("b1", 1, 1100, 1150, "completed", "b1", "grep -n weval probe.py")
        self.tool("b2", 1, 1200, 1250, "completed", "b2", "python3 -c 'print(\"weval\")'")
        self.tool("b3", 1, 1300, 1350, "completed", "b3", "cat ~/Documents/workflow-evals/docs/adapters/hunting.md")
        self.tool("b4", 1, 1400, 1450, "completed", "b4", "weval hunting result --cycle c --session s1")
        self.tool("b5", 1, 1500, 1550, "completed", "b5", "cat ~/Documents/workflow-evals/weval")
        self.tool("b6", 1, 1600, 1650, "completed", "b6", "cat /tmp/workflow-evals/docs/adapters/hunting.md",
                  tool_name="read", input_obj={"filePath": "/tmp/workflow-evals/docs/adapters/hunting.md"})
        self.tool("m_close", 1, 5000, None, "running", "close", "weval hunting close --run r --session s1")
        state = {"session_id": "s1", "left_ms": 1000, "open_anchor": open_a}
        report = probe.compute_slice(self.con, state, close_a, collector_phrases=("weval",))
        # grep weval, python weval, reading weval source, and the non-shell read tool? read of adapter sheet is setup -> excluded
        self.assertEqual(report["business_tools"], 3)
        # collector + adapter sheet read are measurement, not business
        self.assertGreaterEqual(report["measurement_calls_in_slice"], 3)
        self.assertIn("exclusion", report["coverage"])
        self.assertIn("other measurement overhead is not excluded", " ".join(report["notes"]))

    def test_stale_intervals_do_not_cover_or_mark_later_slice(self) -> None:
        open_a = self.anchor("open", 1000, "m_open")
        close_a = self.anchor("close", 3000, "m_close")
        # old interrupted assistant and stale running/completed-missing tool predate the slice
        self.assistant("a_old", 500, None)
        self.tool("t_old_run", 1, 500, None, "running", "old1", "old work")
        self.tool("t_old_done", 1, 500, None, "completed", "old2", "old other work")
        self.tool("biz", 1, 1200, 1500, "completed", "biz", "business work")
        self.assistant("a_cur", 1100, 1600)
        state = {"session_id": "s1", "left_ms": 1000, "open_anchor": open_a}
        report = probe.compute_slice(self.con, state, close_a, collector_phrases=("weval",))
        self.assertEqual(report["business_tools"], 1)
        self.assertEqual(report["coverage"]["intervals"], "exact_scoped")
        self.assertFalse(report["coverage"]["provisional"])
        self.assertEqual(report["agent_active_ms"], 500)
        self.assertNotIn("still streaming", " ".join(report["notes"]))
        # current close turn continuation is clipped and reported
        self.assistant("m_close", 2900, None)
        report2 = probe.compute_slice(self.con, state, close_a, collector_phrases=("weval",))
        self.assertTrue(report2["coverage"]["provisional"])
        self.assertEqual(len(report2["coverage"]["assistant_in_progress_clipped"]), 1)
        self.assertIn("still streaming", " ".join(report2["notes"]))


class MiscBreakTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.config = self.dir / "config" / "config.toml"
        self.data = self.dir / "data"
        self.round_dir = self.dir / "round-unique"
        (self.round_dir / "replies").mkdir(parents=True)
        self.env = dict(os.environ)
        self.env["WEVAL_CONFIG"] = str(self.config)
        self.env["WEVAL_DATA_DIR"] = str(self.data)
        self.env["WEVAL_OPENCODE_DB"] = str(self.dir / "no-opencode.db")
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

    def open_round(self, locator: Path | None = None, session: str = "s1") -> dict:
        self.run_json("enable", "orchestrate")
        return self.run_json(
            "orchestrate", "open", "--session", session, "--kind", "design", "--gates", "none",
            "--locator", str(locator or self.round_dir),
        )

    def brief(self, name: str) -> Path:
        path = self.round_dir / name
        path.write_text("brief")
        return path

    def test_non_object_profile_non_utf8_reply_and_ledger_fail_locally(self) -> None:
        opened = self.open_round()
        rid = opened["round_id"]
        brief = self.brief("1-brief.md")
        profile = self.round_dir / "replies" / "1-brief.md.profile.json"
        for bad in ("[]", '"text"', "42"):
            profile.write_text(bad)
            h = self.run_json(
                "orchestrate", "handover", "--round", rid, "--session", "s1", "--brief", str(brief), "--key", f"h-{bad}",
            )
            self.assertFalse(h["profile_present"])
        # non-UTF-8 profile is unreadable, not a crash
        profile.write_bytes(b"\xff\xfe\x00")
        h = self.run_json(
            "orchestrate", "handover", "--round", rid, "--session", "s1", "--brief", str(brief), "--key", "h-bin",
        )
        self.assertFalse(h["profile_present"])
        # non-UTF-8 saved reply does not crash resolve or block the business file
        profile.write_text(json.dumps({"required_lines": [], "terminal_line": "COMPLETE", "version": 1}))
        reply = self.round_dir / "replies" / "1-reply.md"
        reply.write_bytes(b"\xff\xfe\x00not utf8")
        res = self.run_json(
            "orchestrate", "resolve", "--delivery", h["delivery_id"], "--session", "s1",
            "--file", str(reply), "--route", "owner_file", "--stage", "first",
        )
        ev = res["receipt"]["evidence"][0]
        self.assertEqual(ev["contract"], "unknown")
        self.assertEqual(res["acquisition_outcome"], "unresolved")
        self.assertIsNone(res["receipt"]["usable"])
        self.assertIn("insufficient_evidence", json.dumps(self.run_json("report", h["delivery_id"])))
        # non-UTF-8 ledger causes locally unavailable verification, not a crash
        self.run_json("enable", "hunting")
        run = self.run_json("hunting", "open", "--session", "s1", "--purpose", "apply")["run_id"]
        cycle = self.run_json(
            "hunting", "target", "--run", run, "--session", "s1", "--reference", "ref-bin",
        )["cycle_id"]
        hunting = self.dir / "hunting"
        (hunting / "state" / "records").mkdir(parents=True)
        (hunting / "state" / "records" / "x.md").write_text("record")
        (hunting / "state" / "claims-log.md").write_bytes(b"\xff\xfe\n")
        result = self.run_json(
            "hunting", "result", "--cycle", cycle, "--session", "s1",
            "--selection", "proceed", "--execution", "submitted_confirmed",
            "--confirmation-basis", "observed_submission_confirmation",
            "--record-artifact", "state/records/x.md#details", "--sync", "ok",
        )
        self.assertEqual(result["receipt"]["record"], "missing")

    def test_vanished_continuation_not_promoted_and_anchor_flag_on_resume(self) -> None:
        # end-to-end anchor_captured false stays enabled and is reported on both first open and resume
        self.run_json("enable", "orchestrate")
        first = self.run_json(
            "orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "none",
            "--locator", str(self.round_dir), "--opencode-db", str(self.dir / "missing.db"),
        )
        self.assertTrue(first["enabled"])
        self.assertFalse(first["anchor_captured"])
        sus = self.run_json("orchestrate", "suspend", "--round", first["round_id"], "--session", "s1")
        resumed = self.run_json(
            "orchestrate", "open", "--session", "s2", "--locator", str(self.round_dir),
            "--opencode-db", str(self.dir / "missing.db"),
        )
        self.assertEqual(resumed["round_id"], first["round_id"])
        self.assertIn("anchor_captured", resumed)
        self.assertFalse(resumed["anchor_captured"])
        before_items = self.run_json("open-items")["items"]
        # race simulation: continuation disappears between resolution and transaction
        module = load_weval_module()
        old_resolve = module.resolve_activation
        saved_env = {key: os.environ.get(key) for key in ("WEVAL_CONFIG", "WEVAL_DATA_DIR", "WEVAL_OPENCODE_DB")}
        try:
            os.environ["WEVAL_CONFIG"] = str(self.dir / "missing-config.toml")
            os.environ["WEVAL_DATA_DIR"] = self.env["WEVAL_DATA_DIR"]
            os.environ["WEVAL_OPENCODE_DB"] = self.env["WEVAL_OPENCODE_DB"]
            module.resolve_activation = lambda workflow, on, off, loc: (True, "live_continuation")
            hunt_args = argparse.Namespace(
                session="s9", purpose="apply", locator=None, key=None, on=False, off=False,
                opencode_db=str(self.dir / "missing.db"),
            )
            out_h = module.cmd_hunting_open(hunt_args)
            self.assertFalse(out_h["enabled"])
            self.assertEqual(out_h["reason"], "default_off")
            orch_args = argparse.Namespace(
                session="s9", kind="design", gates="none", locator=None, key=None,
                on=False, off=False, opencode_db=str(self.dir / "missing.db"),
            )
            out_o = module.cmd_orchestrate_open(orch_args)
            self.assertFalse(out_o["enabled"])
            self.assertEqual(out_o["reason"], "default_off")
        finally:
            module.resolve_activation = old_resolve
            for key, value in saved_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        # no live units were created by the vanished continuation
        items = self.run_json("open-items")["items"]
        self.assertEqual(items, before_items)

    def test_orchestrate_path_locator_symlink_resolves_same_round(self) -> None:
        alias = self.dir / "round-alias"
        alias.symlink_to(self.round_dir)
        self.run_json("enable", "orchestrate")
        first = self.run_json(
            "orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "none",
            "--locator", str(alias),
        )
        self.run_json("orchestrate", "suspend", "--round", first["round_id"], "--session", "s1")
        resumed = self.run_json(
            "orchestrate", "open", "--session", "s2", "--locator", str(self.round_dir),
        )
        self.assertEqual(resumed["round_id"], first["round_id"])
        self.assertEqual(resumed["reason"], "live_continuation")


if __name__ == "__main__":
    unittest.main()
