#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEVAL = ROOT / "weval"


class HistoryViewTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.round_dir = self.dir / "round"
        (self.round_dir / "replies").mkdir(parents=True)
        self.env = dict(os.environ)
        self.env["WEVAL_CONFIG"] = str(self.dir / "config" / "config.toml")
        self.env["WEVAL_DATA_DIR"] = str(self.dir / "data")
        self.env["WEVAL_OPENCODE_DB"] = str(self.dir / "missing.db")
        self.env["HUNTING_ROOT"] = str(self.dir / "hunting")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(WEVAL), *args], text=True, capture_output=True, env=self.env)

    def run_json(self, *args: str) -> dict:
        res = self.run_cli("--json", *args)
        if res.returncode != 0:
            self.fail(f"weval {' '.join(args)} failed rc={res.returncode}: {res.stderr}\n{res.stdout}")
        return json.loads(res.stdout)

    def make_hunting_run(self, results: list[tuple[str, str, tuple[str, ...]]]) -> tuple[str, dict]:
        run = self.run_json("hunting", "open", "--session", "s1", "--purpose", "apply")["run_id"]
        for i, (selection, execution, extra) in enumerate(results):
            cycle = self.run_json(
                "hunting", "target", "--run", run, "--session", "s1", "--reference", f"r-{i}-{run}"
            )["cycle_id"]
            args = ["hunting", "result", "--cycle", cycle, "--session", "s1",
                    "--selection", selection, "--execution", execution, "--sync", "not_applicable"]
            if execution == "submitted_confirmed":
                args += ["--confirmation-basis", "observed_submission_confirmation", "--sync", "ok"]
            if execution == "blocked":
                args += ["--sync", "failed"]
            self.run_json(*args, *extra)
        return run, self.run_json("hunting", "close", "--run", run, "--session", "s1", "--outcome", "completed")["receipt"]

    def test_hunting_friction_counts_units_and_parents(self) -> None:
        self.run_json("enable", "hunting")
        _, r1 = self.make_hunting_run([
            ("proceed", "blocked", ()),
            ("proceed", "submitted_confirmed", ("--record-status", "missing",)),
            ("skip", "not_attempted", ()),
        ])
        _, r2 = self.make_hunting_run([
            ("proceed", "blocked", ()),
            ("proceed", "submission_uncertain", ()),
        ])
        out = self.run_json("friction", "--workflow", "hunting")
        self.assertEqual(out["population"]["units"], 5)
        self.assertEqual(out["population"]["parents"], 2)
        causes = {c["cause"]: c for c in out["causes"]}
        self.assertEqual(causes["blocked_after_selection"]["affected_units"], 2)
        self.assertEqual(causes["blocked_after_selection"]["distinct_parents"], 2)
        self.assertEqual(causes["blocked_after_selection"]["population_parents"], 2)
        self.assertEqual(causes["sync_failed"]["affected_units"], 2)
        self.assertEqual(causes["confirmed_unrecorded"]["affected_units"], 1)
        self.assertEqual(causes["submission_uncertain"]["affected_units"], 1)
        self.assertEqual(causes["blocked_after_selection"]["unit_ids"], sorted(causes["blocked_after_selection"]["unit_ids"]))
        human = self.run_cli("friction", "--workflow", "hunting")
        self.assertEqual(human.returncode, 0)
        self.assertIn("blocked after selection: 2/5 target_cycle", human.stdout)

    def test_orchestrate_friction_and_compare(self) -> None:
        self.run_json("enable", "orchestrate")
        (self.round_dir / "replies").mkdir(exist_ok=True)
        brief = self.round_dir / "1-brief.md"
        brief.write_text("brief")
        (self.round_dir / "replies" / "1-brief.md.profile.json").write_text(json.dumps({
            "required_lines": [], "terminal_line": "COMPLETE", "version": 1,
        }))

        def make_reply(stem: str, valid: bool = True):
            reply = self.round_dir / "replies" / f"{stem}.md"
            reply.write_text("COMPLETE\n" if valid else "damaged")
            receipt = self.round_dir / "replies" / f"{stem}.md.source.json"
            receipt.write_text(json.dumps({
                "schema": 1, "mode": "profile",
                "sha256": hashlib.sha256(reply.read_bytes()).hexdigest(),
                "message_time": "2026-12-19T10:00:00Z",
            }))
            return reply, receipt

        def make_round(results: list[tuple[str, str]]) -> dict:
            rid = self.run_json(
                "orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "none",
                "--locator", str(self.round_dir),
            )["round_id"]
            for i, (mode, disposition) in enumerate(results):
                b = brief if i == 0 else self.round_dir / f"{i+1}-brief.md"
                if i > 0:
                    b.write_text("brief")
                    (self.round_dir / "replies" / f"{b.name}.profile.json").write_text(json.dumps({
                        "required_lines": [], "terminal_line": "COMPLETE", "version": 1,
                    }))
                d = self.run_json(
                    "orchestrate", "handover", "--round", rid, "--session", "s1",
                    "--brief", str(b), "--key", f"h-{rid}-{i}",
                )["delivery_id"]
                if mode == "recovered":
                    cap_r, cap_s = make_reply(f"cap-{rid}-{i}", valid=False)
                    cap_s_obj = json.loads(cap_s.read_text())
                    cap_s_obj["mode"] = "capture-only"
                    cap_s.write_text(json.dumps(cap_s_obj))
                    self.run_json(
                        "orchestrate", "receive", "--delivery", d, "--session", "s1",
                        "--file", str(cap_r), "--receipt", str(cap_s),
                        "--acquisition", "capture_only", "--contract", "not_satisfied",
                    )
                    rep_r, rep_s = make_reply(f"rep-{rid}-{i}")
                    self.run_json(
                        "orchestrate", "receive", "--delivery", d, "--session", "s1",
                        "--file", str(rep_r), "--receipt", str(rep_s),
                        "--acquisition", "acquired", "--contract", "satisfied",
                        "--recovery", "marker_restore", "--authority", "accepted",
                    )
                elif mode == "lost":
                    self.run_json(
                        "orchestrate", "receive", "--delivery", d, "--session", "s1",
                        "--arrival", "none", "--acquisition", "failed",
                    )
                else:
                    rep_r, rep_s = make_reply(f"ok-{rid}-{i}")
                    self.run_json(
                        "orchestrate", "receive", "--delivery", d, "--session", "s1",
                        "--file", str(rep_r), "--receipt", str(rep_s),
                        "--contract", "satisfied",
                    )
                self.run_json(
                    "orchestrate", "dispose", "--delivery", d, "--session", "s1",
                    "--disposition", disposition,
                )
            return self.run_json(
                "orchestrate", "close", "--round", rid, "--session", "s1",
                "--outcome", "delivered", "--gate-result", "passed",
            )["receipt"]

        time.sleep(0.01)
        r1 = make_round([("recovered", "used_as_is"), ("lost", "not_used")])
        time.sleep(0.01)
        r2 = make_round([("ok", "used_with_changes"), ("recovered", "used_as_is")])
        fr = self.run_json("friction", "--workflow", "orchestrate")
        causes = {c["cause"]: c for c in fr["causes"]}
        self.assertEqual(causes["marker_restore"]["affected_units"], 2)
        self.assertEqual(causes["marker_restore"]["distinct_parents"], 2)
        self.assertEqual(causes["lost_delivery"]["affected_units"], 1)
        self.assertEqual(fr["population"]["units"], 4)
        cmp = self.run_json(
            "compare", "--workflow", "orchestrate", "--purpose", "design",
            "--boundary", r2["closed_at"], "--expectation", "fewer lost deliveries",
            "--counter-metric", "clean",
        )
        self.assertEqual(cmp["before"]["sample_size"], 1)
        self.assertEqual(cmp["after"]["sample_size"], 1)
        self.assertEqual(cmp["before"]["usable"], 1)
        self.assertEqual(cmp["after"]["usable"], 2)
        self.assertEqual(cmp["countermeasure"], {"metric": "clean", "before": 0, "after": 1})
        self.assertIn("no significance", cmp["note"])
        self.assertIn("usable_rate_of_handed_over", cmp["definitions"])
        human = self.run_cli("compare", "--workflow", "orchestrate", "--boundary", r2["closed_at"])
        self.assertEqual(human.returncode, 0)
        self.assertIn("before (n=1)", human.stdout)
        self.assertIn("after (n=1)", human.stdout)

    def test_hunting_compare_pooled_before_after(self) -> None:
        self.run_json("enable", "hunting")
        time.sleep(0.01)
        _, r1 = self.make_hunting_run([("proceed", "submitted_confirmed", ("--record-status", "missing",))])
        time.sleep(0.01)
        _, r2 = self.make_hunting_run([("skip", "not_attempted", ())])
        cmp = self.run_json(
            "compare", "--workflow", "hunting", "--purpose", "apply",
            "--boundary", r2["closed_at"], "--counter-metric", "selection.skip",
        )
        self.assertEqual(cmp["before"]["sample_size"], 1)
        self.assertEqual(cmp["after"]["sample_size"], 1)
        self.assertEqual(cmp["before"]["confirmed_new_sends"], 1)
        self.assertEqual(cmp["before"]["execution_rate"], 1.0)
        self.assertEqual(cmp["after"]["confirmed_new_sends"], 0)
        self.assertEqual(cmp["after"]["operational_yield"], 0.0)
        self.assertEqual(cmp["countermeasure"]["before"], 0)
        self.assertEqual(cmp["countermeasure"]["after"], 1)
        self.assertIsNone(cmp["before"]["business_tools_per_confirmed_send"])


if __name__ == "__main__":
    unittest.main()
