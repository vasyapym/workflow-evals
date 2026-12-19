#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEVAL = ROOT / "weval"


class HuntingBreakTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.config = self.dir / "config" / "config.toml"
        self.data = self.dir / "data"
        self.hunting = self.dir / "hunting"
        batch = self.dir / "batch.md"
        batch.write_text("batch")
        self.batch = batch
        self.env = dict(os.environ)
        self.env["WEVAL_CONFIG"] = str(self.config)
        self.env["WEVAL_DATA_DIR"] = str(self.data)
        self.env["WEVAL_OPENCODE_DB"] = str(self.dir / "no-opencode.db")
        self.env["HUNTING_ROOT"] = str(self.hunting)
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

    def open_run(self, purpose: str = "apply", extra=()) -> str:
        self.run_json("enable", "hunting")
        return self.run_json("hunting", "open", "--session", "s1", "--purpose", purpose, *extra)["run_id"]

    def target(self, run: str, ref: str | None = None, purpose: str | None = None, extra=(), session: str = "s1") -> str:
        args = ["hunting", "target", "--run", run, "--session", session]
        if ref is not None:
            args += ["--reference", ref]
        if purpose is not None:
            args += ["--purpose", purpose]
        return self.run_json(*args, *extra)["cycle_id"]

    def result(self, cycle: str, selection: str, execution: str, *extra: str, sync: str = "not_applicable") -> dict:
        return self.run_json(
            "hunting", "result", "--cycle", cycle, "--session", "s1",
            "--selection", selection, "--execution", execution, "--sync", sync, *extra,
        )

    def make_record(self, name: str = "2026-12-19-acme-deadbeef.md", *, note_row: bool = False,
                    mutate_row=None, create_artifact: bool = True) -> str:
        artifact = self.hunting / "state" / "records" / name
        if create_artifact:
            artifact.parent.mkdir(parents=True, exist_ok=True)
            artifact.write_text("record")
        pointer = f"artifact:state/records/{name}"
        cells = [
            "NOTE scope" if note_row else "Acme", "vacancy 1", "2026-12-19", "PHP", "—",
            pointer + "#letter", "220000", "—", "нет", "нет", "нет", "нет", "chat",
            "[active] sent; " + pointer + "#details",
        ]
        if mutate_row:
            cells = mutate_row(cells, pointer)
        ledger = self.hunting / "state" / "claims-log.md"
        ledger.parent.mkdir(parents=True, exist_ok=True)
        existing = ledger.read_text(encoding="utf-8") if ledger.exists() else (
            "# Claims log\nFormat: organisation | ref | date | track | résumé/profile | letter | salary | grade | "
            "S-tags | INV | stories | codeword | surfaces | outcome\n"
        )
        ledger.write_text(existing + " | ".join(cells) + "\n", encoding="utf-8")
        return pointer

    def test_measures_scope_purpose_validation_and_unfinished(self) -> None:
        # new-send requires apply + proceed
        run_bad = self.open_run()
        cb = self.target(run_bad, "bad")
        bad_skip = self.run_cli(
            "--json", "hunting", "result", "--cycle", cb, "--session", "s1",
            "--selection", "skip", "--execution", "submitted_confirmed",
            "--confirmation-basis", "observed_submission_confirmation", "--sync", "ok",
        )
        self.assertNotEqual(bad_skip.returncode, 0)
        follow_run = self.open_run("follow_up")
        cf = self.target(follow_run, "f1")
        bad_follow = self.run_cli(
            "--json", "hunting", "result", "--cycle", cf, "--session", "s1",
            "--selection", "proceed", "--execution", "submitted_confirmed",
            "--confirmation-basis", "observed_submission_confirmation", "--sync", "ok",
        )
        self.assertNotEqual(bad_follow.returncode, 0)
        self.result(cf, "not_applicable", "follow_up_done", sync="ok")
        closed_follow = self.run_json("hunting", "close", "--run", follow_run, "--session", "s1", "--outcome", "completed")
        mf = closed_follow["receipt"]["measures"]
        self.assertEqual(mf["purposes"], {"follow_up": 1})
        self.assertIsNone(mf["execution_rate"])
        self.assertIsNone(mf["operational_yield"])
        # mixed dry + apply: application rates scoped to apply cycles
        mixed = self.open_run("mixed")
        cd = self.target(mixed, "d1", purpose="dry")
        self.result(cd, "proceed", "draft_ready", sync="ok")
        ca = self.target(mixed, "a1", purpose="apply")
        self.result(
            ca, "proceed", "submitted_confirmed",
            "--confirmation-basis", "observed_submission_confirmation",
            "--record-status", "missing", sync="ok",
        )
        closed_mixed = self.run_json("hunting", "close", "--run", mixed, "--session", "s1", "--outcome", "completed")
        mm = closed_mixed["receipt"]["measures"]
        self.assertEqual(mm["purposes"], {"dry": 1, "apply": 1})
        self.assertEqual(mm["application_proceed_cycles"], 1)
        self.assertEqual(mm["all_proceed_cycles"], 2)
        self.assertEqual(mm["execution_rate"], 1.0)
        self.assertEqual(mm["operational_yield"], 1.0)
        self.assertEqual(mm["by_purpose"]["dry"]["started"], 1)
        self.assertEqual(mm["by_purpose"]["apply"]["confirmed_new_sends"], 1)
        # dry-only and unfinished targets keep workload visible and rates null/defined
        dry = self.open_run("dry")
        cdy = self.target(dry, "only-dry")
        self.result(cdy, "proceed", "draft_ready")
        closed_dry = self.run_json("hunting", "close", "--run", dry, "--session", "s1", "--outcome", "completed")
        md = closed_dry["receipt"]["measures"]
        self.assertEqual(md["purposes"], {"dry": 1})
        self.assertIsNone(md["execution_rate"])
        self.assertIsNone(md["operational_yield"])
        unfinished = self.open_run()
        cu = self.target(unfinished, "unfinished")
        closed_u = self.run_json("hunting", "close", "--run", unfinished, "--session", "s1", "--outcome", "partial")
        mu = closed_u["receipt"]["measures"]
        self.assertEqual(mu["purposes"], {"apply": 1})
        self.assertEqual(mu["targets_unresolved"], 1)
        self.assertEqual(mu["by_purpose"]["apply"]["unresolved"], 1)
        self.assertIsNone(mu["execution_rate"])
        self.assertEqual(mu["operational_yield"], 0.0)

    def test_record_verification_exact_pointer_and_replay_dedupe(self) -> None:
        pointer = self.make_record()
        run = self.open_run()
        c1 = self.target(run, "acme|1")
        ok = self.result(
            c1, "proceed", "submitted_confirmed",
            "--confirmation-basis", "observed_submission_confirmation",
            "--record-artifact", pointer + "#details", sync="ok",
        )
        self.assertEqual(ok["receipt"]["record"], "linked")
        # manual linked without artifact is rejected
        bad_manual = self.run_cli(
            "--json", "hunting", "result", "--cycle", self.target(run, "manual"), "--session", "s1",
            "--selection", "proceed", "--execution", "submitted_confirmed",
            "--confirmation-basis", "observed_submission_confirmation",
            "--record-status", "linked", "--sync", "ok",
        )
        self.assertNotEqual(bad_manual.returncode, 0)
        self.assertIn("verified --record-artifact", bad_manual.stderr)
        # a mention in another cell or prose is not a real link
        self.make_record("2026-12-19-mention-deadbeef.md", mutate_row=lambda cells, p: [
            cells[0], cells[1], cells[2], cells[3], cells[4], "—", cells[6], cells[7], p + "#details",
            cells[9], cells[10], cells[11], cells[12], "[active] see " + p + "#details for details",
        ])
        c_mention = self.target(run, "mention")
        rm = self.result(
            c_mention, "proceed", "submitted_confirmed",
            "--confirmation-basis", "observed_submission_confirmation",
            "--record-artifact", "artifact:state/records/2026-12-19-mention-deadbeef.md#details", sync="ok",
        )
        self.assertEqual(rm["receipt"]["record"], "missing")
        # longer pointer fragment is rejected
        self.make_record("2026-12-19-long-deadbeef.md", mutate_row=lambda cells, p: [
            cells[0], cells[1], cells[2], cells[3], cells[4], p + "#letter", cells[6], cells[7], cells[8],
            cells[9], cells[10], cells[11], cells[12], "[active] sent; " + p + "#details-extra",
        ])
        cl = self.target(run, "long")
        rl = self.result(
            cl, "proceed", "submitted_confirmed",
            "--confirmation-basis", "observed_submission_confirmation",
            "--record-artifact", "artifact:state/records/2026-12-19-long-deadbeef.md#details-extra", sync="ok",
        )
        self.assertEqual(rl["receipt"]["record"], "missing")
        # NOTE row and missing artifact do not link
        self.make_record("2026-12-19-note-deadbeef.md", note_row=True)
        cn = self.target(run, "note")
        rn = self.result(
            cn, "proceed", "submitted_confirmed",
            "--confirmation-basis", "observed_submission_confirmation",
            "--record-artifact", "artifact:state/records/2026-12-19-note-deadbeef.md#details", sync="ok",
        )
        self.assertEqual(rn["receipt"]["record"], "missing")
        self.make_record("2026-12-19-absent-deadbeef.md", create_artifact=False)
        cm = self.target(run, "absent")
        rabs = self.result(
            cm, "proceed", "submitted_confirmed",
            "--confirmation-basis", "observed_submission_confirmation",
            "--record-artifact", "artifact:state/records/2026-12-19-absent-deadbeef.md#details", sync="ok",
        )
        self.assertEqual(rabs["receipt"]["record"], "missing")
        # replay same confirmed record against a new cycle counts one new send
        c2 = self.target(run, "acme|1")
        self.assertNotEqual(c2, c1)
        r2 = self.result(
            c2, "proceed", "submitted_confirmed",
            "--confirmation-basis", "observed_submission_confirmation",
            "--record-artifact", pointer + "#details", sync="ok",
        )
        self.assertEqual(r2["receipt"]["facts"].get("record_replay_of"), c1)
        closed = self.run_json("hunting", "close", "--run", run, "--session", "s1", "--outcome", "completed")
        m = closed["receipt"]["measures"]
        self.assertEqual(m["confirmed_new_sends"], 5)
        self.assertEqual(m["confirmed_record_replays"], 1)
        self.assertEqual(m["targets_started"], 7)
        # distinct record for same company counts as a distinct evidenced send
        run2 = self.open_run()
        p2 = self.make_record("2026-12-19-acme-other.md")
        c3 = self.target(run2, "acme|2")
        self.result(c3, "proceed", "submitted_confirmed",
                    "--confirmation-basis", "observed_submission_confirmation",
                    "--record-artifact", pointer + "#details", sync="ok")
        c4 = self.target(run2, "acme|3")
        self.result(c4, "proceed", "submitted_confirmed",
                    "--confirmation-basis", "observed_submission_confirmation",
                    "--record-artifact", p2 + "#details", sync="ok")
        closed2 = self.run_json("hunting", "close", "--run", run2, "--session", "s1", "--outcome", "completed")
        self.assertEqual(closed2["receipt"]["measures"]["confirmed_new_sends"], 2)

    def test_target_resume_matches_purpose_and_late_child_rejected(self) -> None:
        run = self.open_run()
        c1 = self.target(run, "vac|1", purpose="apply")
        again = self.run_json("hunting", "target", "--run", run, "--session", "s1", "--reference", "vac|1", "--purpose", "apply")
        self.assertEqual(again["cycle_id"], c1)
        self.assertEqual(again["action"], "attached")
        c2 = self.target(run, "vac|1", purpose="follow_up")
        self.assertNotEqual(c2, c1)
        res = self.result(c2, "not_applicable", "follow_up_done", sync="ok")
        self.assertEqual(res["receipt"]["outcome"], "follow_up_done")
        # omitting reference starts fresh cycle
        n1 = self.target(run, None)
        n2 = self.target(run, None)
        self.assertNotEqual(n1, n2)
        closed = self.run_json("hunting", "close", "--run", run, "--session", "s1", "--outcome", "partial")
        self.assertEqual(closed["receipt"]["measures"]["purposes"], {"apply": 3, "follow_up": 1})
        late = self.run_cli(
            "--json", "hunting", "result", "--cycle", c1, "--session", "s1",
            "--selection", "skip", "--execution", "not_attempted", "--sync", "ok",
        )
        self.assertNotEqual(late.returncode, 0)
        self.assertIn("parent run already closed", late.stderr)

    def test_timed_locator_canonical_existing_file_and_off_stops_live(self) -> None:
        link = self.dir / "batch-link.md"
        link.symlink_to(self.batch)
        first = self.run_json(
            "hunting", "open", "--session", "s1", "--purpose", "apply",
            "--locator", str(link), "--on",
        )
        run = first["run_id"]
        self.assertEqual(first["action"], "opened")
        self.run_json("hunting", "suspend", "--run", run, "--session", "s1")
        cont = self.run_json(
            "hunting", "open", "--session", "s2", "--purpose", "apply", "--locator", str(self.batch),
        )
        self.assertEqual(cont["run_id"], run)
        self.assertEqual(cont["reason"], "live_continuation")
        self.assertEqual(cont["action"], "resumed")
        # non-existent path locator cannot create a timed run
        missing = self.run_cli(
            "--json", "hunting", "open", "--session", "s3", "--purpose", "apply",
            "--locator", str(self.dir / "absent.md"), "--on",
        )
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("does not exist", missing.stderr)
        # explicit --off on a live continuation stops/releases it; later default-off open does not revive it
        stopped = self.run_json(
            "hunting", "open", "--session", "s4", "--purpose", "apply",
            "--locator", str(self.batch), "--off",
        )
        self.assertFalse(stopped["enabled"])
        self.assertEqual(stopped["reason"], "explicit_off")
        self.assertEqual(stopped["previous_continuation_stopped"], run)
        later = self.run_json(
            "hunting", "open", "--session", "s5", "--purpose", "apply", "--locator", str(self.batch),
        )
        self.assertFalse(later["enabled"])
        historic = self.run_json("history", "--workflow", "hunting")
        receipt = next(r for r in historic["items"] if r["unit_id"] == run)
        self.assertEqual(receipt["status"], "abandoned")
        self.assertTrue(receipt["partial_observation"])


if __name__ == "__main__":
    unittest.main()
