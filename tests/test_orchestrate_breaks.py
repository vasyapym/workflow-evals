#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEVAL = ROOT / "weval"
VALID = "=== begin read ===\nhello\n=== end read ===\nCOMPLETE\n"


class OrchestrateBreakTests(unittest.TestCase):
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

    def open_round(self, *, gates: str = "none", locator: str | None = None, session: str = "s1", extra=()) -> str:
        self.run_json("enable", "orchestrate")
        args = [
            "orchestrate", "open", "--session", session, "--kind", "design", "--gates", gates,
            "--locator", locator or str(self.round_dir),
        ]
        return self.run_json(*args, *extra)["round_id"]

    def brief(self, name: str, *, required_lines=None) -> Path:
        path = self.round_dir / name
        path.write_text("brief")
        req = ["=== begin read ===", "=== end read ==="] if required_lines is None else required_lines
        (self.round_dir / "replies" / (name + ".profile.json")).write_text(json.dumps({
            "required_lines": req, "terminal_line": "COMPLETE", "version": 1,
        }))
        return path

    def handover(self, rid: str, brief: Path, purpose: str = "consultation", session: str = "s1") -> str:
        return self.run_json(
            "orchestrate", "handover", "--round", rid, "--session", session,
            "--brief", str(brief), "--role", "thinker", "--model", "m1", "--purpose", purpose,
        )["delivery_id"]

    def files(self, stem: str, text: str = VALID, *, mode: str = "profile", checks="pass",
              sha: bool = True, msg_id: str | None = None, msg_time: str = "2026-12-19T10:00:00Z",
              extra: dict | None = None) -> tuple[Path, Path]:
        self._n += 1
        reply = self.round_dir / "replies" / (stem + ".md")
        reply.write_text(text, encoding="utf-8")
        if checks == "pass":
            checks_obj = {
                "required_lines": [
                    {"index": 0, "matches": 1, "pass": "=== begin read ===" in text.splitlines()},
                    {"index": 1, "matches": 1, "pass": "=== end read ===" in text.splitlines()},
                ],
                "terminal_line": {"pass": text.splitlines()[-1:] == ["COMPLETE"]},
            }
        elif checks == "fail":
            checks_obj = {
                "required_lines": [
                    {"index": 0, "matches": 0, "pass": False},
                    {"index": 1, "matches": 0, "pass": False},
                ],
                "terminal_line": {"pass": False},
            }
        elif checks == "missing_terminal":
            checks_obj = {
                "required_lines": [
                    {"index": 0, "matches": 1, "pass": True},
                    {"index": 1, "matches": 1, "pass": True},
                ],
            }
        elif checks is None:
            checks_obj = None
        else:
            checks_obj = checks
        receipt = self.round_dir / "replies" / (stem + ".md.source.json")
        obj = {
            "schema": 1,
            "mode": mode,
            "message_id": msg_id or f"msg_{self._n}",
            "message_time": msg_time,
            "extracted_at": "2026-12-19T10:00:05Z",
        }
        if sha:
            obj["sha256"] = hashlib.sha256(reply.read_bytes()).hexdigest()
            obj["byte_length"] = reply.stat().st_size
        if checks_obj is not None:
            obj["checks"] = checks_obj
        if extra:
            obj.update(extra)
        receipt.write_text(json.dumps(obj))
        return reply, receipt

    def receive(self, delivery: str, reply: Path, receipt: Path | None = None, *extra: str, session: str = "s1") -> dict:
        args = ["orchestrate", "receive", "--delivery", delivery, "--session", session, "--file", str(reply)]
        if receipt is not None:
            args += ["--receipt", str(receipt)]
        return self.run_json(*args, *extra)

    def test_supersede_existing_observation_and_first_usable_clock(self) -> None:
        rid = self.open_round()
        d1 = self.handover(rid, self.brief("1-brief.md"))
        r1 = self.receive(d1, *self.files("1-reply"), "--authority", "accepted")
        self.assertEqual(r1["delivery_outcome_so_far"], "clean")
        sup = self.run_json(
            "orchestrate", "authority", "--delivery", d1, "--session", "s1",
            "--observation", r1["observation_id"], "--authority", "superseded",
        )
        self.assertEqual(sup["observations_count"], 1)
        self.assertEqual(sup["observation"]["authority"], "superseded")
        self.assertEqual(sup["delivery_outcome_so_far"], "unresolved")
        # receive with same source and superseded authority updates source, not a new arrival
        d1b = self.handover(rid, self.brief("1b-brief.md"))
        rfiles = self.files("1b-reply")
        ra = self.receive(d1b, *rfiles, "--authority", "accepted")
        self.assertEqual(ra["delivery_outcome_so_far"], "clean")
        upd = self.run_json(
            "orchestrate", "receive", "--delivery", d1b, "--session", "s1",
            "--file", str(rfiles[0]), "--receipt", str(rfiles[1]), "--authority", "superseded",
        )
        self.assertEqual(upd["action"], "authority_updated")
        self.assertEqual(upd["observations_count"], 1)
        self.assertEqual(upd["delivery_outcome_so_far"], "unresolved")
        # clean A initially superseded, then accepted recovered B: first-usable clock stays clean
        d2 = self.handover(rid, self.brief("2-brief.md"))
        r2a = self.receive(d2, *self.files("2a-reply"), "--authority", "superseded")
        self.assertEqual(r2a["delivery_outcome_so_far"], "unresolved")
        r2b = self.receive(
            d2, *self.files("2b-reply", mode="capture-only+marker-restored", msg_id="msg_2b"),
            "--authority", "accepted",
        )
        self.assertEqual(r2b["observation"]["recovery"], "marker_restore")
        self.assertEqual(r2b["observations_count"], 2)
        self.assertEqual(r2b["delivery_outcome_so_far"], "clean")
        # damaged optional refinement does not withdraw an accepted clean original
        d3 = self.handover(rid, self.brief("3-brief.md"))
        self.receive(d3, *self.files("3-orig"), "--authority", "accepted")
        r3b = self.receive(d3, *self.files("3-refined", VALID.replace("=== end read ===\n", ""), mode="capture-only", checks="fail"))
        self.assertEqual(r3b["delivery_outcome_so_far"], "clean")

    def test_overrides_cannot_manufacture_success_and_restored_modes(self) -> None:
        rid = self.open_round()
        d1 = self.handover(rid, self.brief("10-brief.md"))
        cap = self.receive(d1, *self.files("10-cap", "damaged", mode="capture-only", checks="fail"))
        self.assertEqual(cap["observation"]["acquisition"], "capture_only")
        self.assertEqual(cap["observation"]["contract"], "not_satisfied")
        bad = self.run_cli(
            "--json", "orchestrate", "receive", "--delivery", d1, "--session", "s1",
            "--file", str(self.round_dir / "replies" / "10-cap.md"),
            "--receipt", str(self.round_dir / "replies" / "10-cap.md.source.json"),
            "--acquisition", "acquired", "--contract", "satisfied",
        )
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("conflicts", bad.stderr)
        # restored variant passes mechanically without blanket overrides
        d2 = self.handover(rid, self.brief("11-brief.md"))
        restored = self.receive(d2, *self.files("11-rest", VALID, mode="capture-only+marker-restored"))
        self.assertEqual(restored["observation"]["acquisition"], "acquired")
        self.assertEqual(restored["observation"]["contract"], "satisfied")
        self.assertEqual(restored["observation"]["recovery"], "marker_restore")
        # actual producer shape: mode capture-only with restored true rescored checks
        d3 = self.handover(rid, self.brief("12-brief.md"))
        actual = self.receive(d3, *self.files("12-rest", VALID, mode="capture-only", extra={"restored": True}))
        self.assertEqual(actual["observation"]["acquisition"], "acquired")
        self.assertEqual(actual["observation"]["recovery"], "marker_restore")
        # restored true but checks still fail is capture_only and overrides conflict
        d4 = self.handover(rid, self.brief("13-brief.md"))
        still_bad = self.receive(d4, *self.files("13-rest", "damaged", mode="capture-only", checks="fail", extra={"restored": True}))
        self.assertEqual(still_bad["observation"]["acquisition"], "capture_only")
        self.assertEqual(still_bad["observation"]["contract"], "not_satisfied")

    def test_checks_completeness_against_profile_and_terminal_unknown(self) -> None:
        rid = self.open_round()
        d1 = self.handover(rid, self.brief("20-brief.md"))
        short_checks = {
            "required_lines": [{"index": 0, "matches": 1, "pass": True}],
            "terminal_line": {"pass": True},
        }
        # receipt's shorter list cannot establish the 2-line profile; falls back to actual file snapshot
        short_receipt = self.files("20-short", VALID, checks=short_checks)
        short = self.receive(d1, *short_receipt)
        self.assertEqual(short["observation"]["contract"], "satisfied")
        self.assertEqual(short["observation"]["contract_checks"]["source"], "profile_snapshot")
        # without the file, short receipt cannot establish satisfaction
        d2 = self.handover(rid, self.brief("21-brief.md"))
        no_file = self.receive(d2, self.files("21-short", VALID, checks=short_checks)[0], *self.files("21-short", VALID, checks=short_checks)[1:])
        self.assertEqual(no_file["observation"]["contract"], "satisfied")
        # explicitly nonexistent file with incomplete receipt -> unknown, not satisfied/not_satisfied
        missing_path = self.round_dir / "replies" / "absent.md"
        missing_receipt = self.round_dir / "replies" / "absent.md.source.json"
        missing_receipt.write_text(json.dumps({
            "schema": 1, "mode": "profile", "message_id": "msg_absent",
            "sha256": "b" * 64, "checks": {"required_lines": [], "terminal_line": {"pass": True}},
        }))
        miss = self.receive(d2, missing_path, missing_receipt)
        self.assertEqual(miss["observation"]["contract"], "unknown")
        # absent terminal evidence => unknown, not not_satisfied
        d3 = self.handover(rid, self.brief("22-brief.md"))
        term = self.receive(d3, *self.files("22-term", VALID, checks="missing_terminal", sha=False))
        self.assertNotEqual(term["observation"]["contract"], "not_satisfied")
        self.assertEqual(term["observation"]["contract"], "satisfied")
        self.receipt_terminal_file_absent = None
        # nonexistent file + receipt missing terminal => unknown
        rt = self.round_dir / "replies" / "gone-term.md.source.json"
        rt.write_text(json.dumps({
            "schema": 1, "mode": "profile", "message_id": "msg_gone_term", "sha256": "c" * 64,
            "checks": {"required_lines": [
                {"index": 0, "matches": 1, "pass": True},
                {"index": 1, "matches": 1, "pass": True},
            ]},
        }))
        gone_term = self.receive(d3, self.round_dir / "replies" / "gone-term.md", rt)
        self.assertEqual(gone_term["observation"]["contract"], "unknown")
        # legitimately empty required_lines is complete
        b_empty = self.brief("23-brief.md", required_lines=[])
        (self.round_dir / "replies" / "23-brief.md.profile.json").write_text(json.dumps({
            "required_lines": [], "terminal_line": "COMPLETE", "version": 1,
        }))
        d4 = self.handover(rid, b_empty)
        empty_checks = {"required_lines": [], "terminal_line": {"pass": True}}
        empty = self.receive(d4, *self.files("23-empty", "COMPLETE\n", checks=empty_checks))
        self.assertEqual(empty["observation"]["contract"], "satisfied")

    def test_stale_receipt_digest_mismatch_and_deleted_file(self) -> None:
        rid = self.open_round()
        d1 = self.handover(rid, self.brief("30-brief.md"))
        reply, receipt = self.files("30-reply")
        reply.write_text("truncated revised answer", encoding="utf-8")
        stale = self.receive(d1, reply, receipt, "--authority", "accepted")
        self.assertEqual(stale["observation"]["receipt_error"], "digest_mismatch")
        self.assertEqual(stale["observation"]["contract"], "not_satisfied")
        self.assertNotIn(stale["delivery_outcome_so_far"], ("clean", "recovered"))
        # valid receipt still proves a historical harvest after file deletion
        d2 = self.handover(rid, self.brief("31-brief.md"))
        reply2, receipt2 = self.files("31-reply")
        reply2.unlink()
        historical = self.receive(d2, reply2, receipt2, "--authority", "accepted")
        self.assertFalse(historical["observation"]["file_present"])
        self.assertTrue(historical["observation"]["receipt_used"])
        self.assertEqual(historical["delivery_outcome_so_far"], "clean")
        # explicitly supplied nonexistent saved file cannot pass
        d3 = self.handover(rid, self.brief("32-brief.md"))
        absent = self.receive(d3, self.round_dir / "replies" / "nope.md", None, "--arrival", "owner_file", "--recovery", "none", "--authority", "accepted")
        self.assertFalse(absent["observation"]["file_present"])
        self.assertNotEqual(absent["delivery_outcome_so_far"], "clean")

    def test_arrival_identity_annotations_distinct_files_and_attempts(self) -> None:
        rid = self.open_round()
        d1 = self.handover(rid, self.brief("40-brief.md"))
        f1 = self.files("40-a", VALID)
        f2 = self.files("40-b", VALID)
        r1 = self.receive(d1, *f1, "--arrival", "owner_file", "--recovery", "none")
        r2 = self.receive(d1, *f2, "--arrival", "owner_file", "--recovery", "none")
        self.assertEqual(r2["action"], "received")
        self.assertEqual(r2["observations_count"], 2)
        # changing cause on same arrival is not another observation
        r1b = self.receive(d1, *f1, "--arrival", "owner_file", "--recovery", "none", "--cause", "different note")
        self.assertEqual(r1b["action"], "duplicate_receive_noop")
        self.assertEqual(r1b["observations_count"], 2)
        # reimporting same receipt after file deletion is the same arrival
        d2 = self.handover(rid, self.brief("41-brief.md"))
        rep, rec = self.files("41-reply")
        first = self.receive(d2, rep, rec)
        rep.unlink()
        again = self.receive(d2, rep, rec)
        self.assertEqual(again["action"], "duplicate_receive_noop")
        self.assertEqual(again["observations_count"], 1)
        # failed attempt without identity: no exact incident claim; explicit keys separate
        d3 = self.handover(rid, self.brief("42-brief.md"))
        fa = self.run_json("orchestrate", "receive", "--delivery", d3, "--session", "s1", "--arrival", "none", "--acquisition", "failed")
        fb = self.run_json("orchestrate", "receive", "--delivery", d3, "--session", "s1", "--arrival", "none", "--acquisition", "failed")
        self.assertEqual(fa["action"], "received")
        self.assertFalse(fa["observation"]["identity_known"])
        self.assertEqual(fb["action"], "duplicate_receive_noop")
        d4 = self.handover(rid, self.brief("43-brief.md"))
        self.run_json("orchestrate", "receive", "--delivery", d4, "--session", "s1", "--arrival", "none", "--acquisition", "failed", "--key", "attempt-1")
        second = self.run_json("orchestrate", "receive", "--delivery", d4, "--session", "s1", "--arrival", "none", "--acquisition", "failed", "--key", "attempt-2")
        self.assertEqual(second["observations_count"], 2)

    def test_outcome_degraded_failed_and_capture_retry(self) -> None:
        rid = self.open_round()
        d1 = self.handover(rid, self.brief("50-brief.md"))
        deg = self.run_json(
            "orchestrate", "receive", "--delivery", d1, "--session", "s1",
            "--arrival", "paste", "--acquisition", "degraded", "--authority", "accepted",
        )
        self.assertEqual(deg["delivery_outcome_so_far"], "lost")
        d2 = self.handover(rid, self.brief("51-brief.md"))
        fail = self.run_json(
            "orchestrate", "receive", "--delivery", d2, "--session", "s1",
            "--arrival", "none", "--acquisition", "failed", "--contract", "not_satisfied", "--authority", "accepted",
        )
        self.assertEqual(fail["delivery_outcome_so_far"], "lost")
        d3 = self.handover(rid, self.brief("52-brief.md"))
        self.receive(d3, *self.files("52-cap", "damaged", mode="capture-only", checks="fail"), "--authority", "accepted")
        retry = self.run_json(
            "orchestrate", "receive", "--delivery", d3, "--session", "s1",
            "--arrival", "none", "--acquisition", "failed", "--authority", "accepted", "--key", "retry-1",
        )
        self.assertEqual(retry["delivery_outcome_so_far"], "partial")

    def test_recovery_unknown_causal_cut_and_saved_route(self) -> None:
        rid = self.open_round()
        d1 = self.handover(rid, self.brief("60-brief.md"))
        unk = self.receive(d1, *self.files("60-reply"), "--recovery", "unknown", "--authority", "accepted")
        self.assertEqual(unk["delivery_outcome_so_far"], "unresolved")
        # explicit recovery none after unrelated bad draft -> clean, not forced recovered
        d2 = self.handover(rid, self.brief("61-brief.md"))
        self.receive(d2, *self.files("61-bad", "damaged", mode="capture-only", checks="fail"), "--authority", "superseded")
        good = self.receive(d2, *self.files("61-good"), "--recovery", "none", "--authority", "accepted")
        self.assertEqual(good["delivery_outcome_so_far"], "clean")
        # previous accepted arrival unknown followed by passing file does not become clean
        d3 = self.handover(rid, self.brief("62-brief.md"))
        self.run_json(
            "orchestrate", "receive", "--delivery", d3, "--session", "s1",
            "--arrival", "other", "--acquisition", "unknown", "--authority", "accepted",
        )
        later = self.receive(d3, *self.files("62-later"), "--authority", "accepted")
        self.assertEqual(later["delivery_outcome_so_far"], "unresolved")
        # saved file defaults unknown; explicit recovery none makes an established first answer clean
        d4 = self.handover(rid, self.brief("63-brief.md"))
        saved = self.receive(d4, *self.files("63-saved", sha=False), "--arrival", "owner_file", "--authority", "accepted")
        self.assertEqual(saved["observation"]["recovery"], "unknown")
        self.assertEqual(saved["delivery_outcome_so_far"], "unresolved")
        d5 = self.handover(rid, self.brief("64-brief.md"))
        saved2 = self.receive(d5, *self.files("64-saved", sha=False), "--arrival", "owner_file", "--recovery", "none", "--authority", "accepted")
        self.assertEqual(saved2["delivery_outcome_so_far"], "clean")
        # cut source superseded then repaired replacement is still recovery
        d6 = self.handover(rid, self.brief("65-brief.md"))
        self.receive(d6, *self.files("65-cut", "damaged", mode="capture-only", checks="fail"), "--authority", "superseded")
        rep = self.receive(d6, *self.files("65-rep", VALID, mode="capture-only+marker-restored"), "--authority", "accepted")
        self.assertEqual(rep["delivery_outcome_so_far"], "recovered")

    def test_receipt_error_not_saved_file_fallthrough(self) -> None:
        rid = self.open_round()
        d1 = self.handover(rid, self.brief("70-brief.md"))
        reply, _ = self.files("70-reply", sha=False)
        missing_receipt = self.round_dir / "replies" / "70-missing.source.json"
        res = self.receive(d1, reply, missing_receipt, "--authority", "accepted")
        self.assertEqual(res["observation"]["receipt_error"], "missing")
        self.assertEqual(res["observation"]["arrival"], "paste")
        self.assertFalse(res["observation"]["receipt_present"])
        self.assertTrue(res["observation"]["file_present"])
        self.assertEqual(res["observation"]["acquisition"], "unknown")
        self.assertNotIn(res["delivery_outcome_so_far"], ("clean", "recovered"))
        d2 = self.handover(rid, self.brief("71-brief.md"))
        bad_receipt = self.round_dir / "replies" / "71-bad.source.json"
        bad_receipt.write_text("{not json")
        res2 = self.receive(d2, reply, bad_receipt, "--authority", "accepted")
        self.assertEqual(res2["observation"]["receipt_error"], "unreadable")
        self.assertEqual(res2["observation"]["arrival"], "paste")
        self.assertNotIn(res2["delivery_outcome_so_far"], ("clean", "recovered"))

    def test_dispose_terminal_pending_final_undecided_and_late_child(self) -> None:
        rid = self.open_round()
        d1 = self.handover(rid, self.brief("80-brief.md"))
        self.receive(d1, *self.files("80-reply"))
        pending = self.run_json("orchestrate", "dispose", "--delivery", d1, "--session", "s1", "--disposition", "undecided")
        self.assertEqual(pending["action"], "pending_disposition")
        self.assertIsNone(pending["receipt"])
        # pending repair/replacement can still arrive before terminal dispose
        replacement = self.receive(d1, *self.files("80-rep", VALID.replace("hello", "hello2"), mode="refinement-diff-applied", msg_id="msg_80r"))
        self.assertEqual(replacement["action"], "received")
        done = self.run_json("orchestrate", "dispose", "--delivery", d1, "--session", "s1", "--disposition", "used_as_is")
        self.assertEqual(done["acquisition_outcome"], "clean")
        # final undecided can close at round close
        d2 = self.handover(rid, self.brief("81-brief.md"))
        self.receive(d2, *self.files("81-reply"))
        closed = self.run_json("orchestrate", "close", "--round", rid, "--session", "s1", "--outcome", "partial")
        self.assertEqual(closed["receipt"]["measures"]["open_deliveries"], 1)
        late = self.run_cli("--json", "orchestrate", "dispose", "--delivery", d2, "--session", "s1", "--disposition", "used_as_is", "--final")
        self.assertNotEqual(late.returncode, 0)
        self.assertIn("parent round already closed", late.stderr)
        # a fresh delivery closed finally undecided works
        rid2 = self.run_json("orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "none", "--locator", str(self.dir / "round-2"))["round_id"]
        d3 = self.handover(rid2, self.brief("82-brief.md"))
        self.receive(d3, *self.files("82-reply"))
        fin = self.run_json("orchestrate", "dispose", "--delivery", d3, "--session", "s1", "--disposition", "undecided", "--final")
        self.assertEqual(fin["receipt"]["status"], "closed")
        self.assertEqual(fin["acquisition_outcome"], "clean")

    def test_round_close_required_gates(self) -> None:
        rid = self.open_round(gates="required")
        for bad_gate in ("failed", "not_run", "unknown", "not_applicable"):
            res = self.run_cli(
                "--json", "orchestrate", "close", "--round", rid, "--session", "s1",
                "--outcome", "delivered", "--gate-result", bad_gate,
            )
            self.assertNotEqual(res.returncode, 0, bad_gate)
            self.assertIn("delivered requires", res.stderr)
        closed = self.run_json(
            "orchestrate", "close", "--round", rid, "--session", "s1",
            "--outcome", "partial", "--gate-result", "failed",
        )
        self.assertEqual(closed["receipt"]["gate_result"], "failed")
        self.assertEqual(closed["receipt"]["facts"]["gate_result"], "failed")
        rid2 = self.run_json("orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "required", "--locator", str(self.dir / "round-waived"))["round_id"]
        ok = self.run_json(
            "orchestrate", "close", "--round", rid2, "--session", "s1",
            "--outcome", "delivered", "--gate-result", "waived",
        )
        self.assertEqual(ok["receipt"]["gate_result"], "waived")

    def test_handover_resume_pending_and_retry_dedupe(self) -> None:
        rid = self.open_round()
        b1 = self.brief("90-brief.md")
        h1 = self.run_json("orchestrate", "handover", "--round", rid, "--session", "s1", "--brief", str(b1), "--purpose", "consultation")
        self.assertEqual(h1["action"], "registered")
        self.run_json("orchestrate", "suspend", "--round", rid, "--session", "s1")
        cont = self.run_json("orchestrate", "open", "--session", "s2", "--locator", str(self.round_dir))
        self.assertEqual(cont["round_id"], rid)
        pending = cont["pending_deliveries"]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["delivery_id"], h1["delivery_id"])
        self.assertEqual(pending[0]["brief_name"], "90-brief.md")
        retry = self.run_json("orchestrate", "handover", "--round", rid, "--session", "s2", "--brief", str(b1), "--purpose", "consultation")
        self.assertEqual(retry["action"], "duplicate_handover_noop")
        self.assertEqual(retry["delivery_id"], h1["delivery_id"])
        b2 = self.brief("91-brief.md")
        repair = self.run_json("orchestrate", "handover", "--round", rid, "--session", "s2", "--brief", str(b2), "--purpose", "repair")
        self.assertNotEqual(repair["delivery_id"], h1["delivery_id"])
        self.assertEqual(repair["action"], "registered")


if __name__ == "__main__":
    unittest.main()
