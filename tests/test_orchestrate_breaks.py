#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v2_helpers import DEFAULT_PROFILE, VALID, V2Base  # noqa: E402


class OrchestrateV2BreakTests(V2Base):
    def test_primary_regression_ten_deliveries_six_clean_four_recovered(self) -> None:
        rid = self.open_round()["round_id"]
        marker_ids = []
        clean_ids = []
        rebuilt_count = 0

        # Six clean originals: each final authoritative file is a receiptless
        # reconstructed refinement; one also preserves capture-only evidence.
        for i in range(1, 7):
            brief = self.make_brief(f"c{i}-brief.md")
            d = self.handover(rid, brief)
            clean_ids.append(d)
            orig, _ = self.make_reply(f"c{i}-orig", msg_id=f"m-c{i}-orig")
            final = self.make_bare_file(
                f"c{i}-final",
                text=f"=== begin read ===\nfinal {i}\n=== end read ===\nCOMPLETE\n",
            )
            rebuilt_count += 1
            if i == 6:
                saved = self.resolve(d, "--file", str(orig), "--stage", "first", "--save")
                self.assertEqual(saved["action"], "saved")
                cap, _ = self.make_reply(
                    f"c{i}-cap", text="damaged capture", mode="capture-only",
                    pass_=False, msg_id=f"m-c{i}-cap",
                )
                self.resolve(d, "--file", str(cap), "--stage", "refinement", "--save")
                res = self.resolve(
                    d, "--file", str(final), "--route", "rebuilt", "--stage", "refinement"
                )
            else:
                res = self.resolve(
                    d, "--first-file", str(orig), "--file", str(final), "--route", "rebuilt",
                    "--stage", "refinement",
                )
            self.assertEqual(res["acquisition_outcome"], "clean", res)
            self.assertEqual(res["first_pass"], "clean")
            self.assertTrue(res["usable"])

        # Four positively evidenced marker restorations.
        for j in range(1, 5):
            brief = self.make_brief(f"r{j}-brief.md")
            d = self.handover(rid, brief)
            marker_ids.append(d)
            if j in (1, 2):
                orig, _ = self.make_reply(
                    f"r{j}-restored", mode="capture-only+marker-restored", msg_id=f"m-r{j}-orig"
                )
                final = self.make_bare_file(
                    f"r{j}-final",
                    text=f"=== begin read ===\nrecovered {j}\n=== end read ===\nCOMPLETE\n",
                )
                rebuilt_count += 1
                res = self.resolve(
                    d, "--first-file", str(orig), "--file", str(final), "--route", "rebuilt",
                    "--stage", "refinement",
                )
            elif j == 3:
                orig, _ = self.make_reply(
                    f"r{j}-restored", mode="capture-only",
                    extra={"restored": True}, msg_id=f"m-r{j}-orig",
                )
                final = self.make_bare_file(
                    f"r{j}-final",
                    text=f"=== begin read ===\nrecovered {j}\n=== end read ===\nCOMPLETE\n",
                )
                rebuilt_count += 1
                res = self.resolve(
                    d, "--first-file", str(orig), "--first-repair", "marker_restore",
                    "--file", str(final), "--route", "rebuilt", "--stage", "refinement",
                )
            else:
                restored = self.make_bare_file(
                    f"r{j}-restored",
                    text="=== begin read ===\nrestored directly\n=== end read ===\nCOMPLETE\n",
                )
                res = self.resolve(
                    d, "--file", str(restored), "--route", "owner_file", "--stage", "first",
                    "--repair", "marker_restore",
                )
            self.assertEqual(res["acquisition_outcome"], "recovered", res)
            self.assertEqual(res["first_pass"], "recovered")
            self.assertTrue(res["usable"])

        self.assertEqual(rebuilt_count, 9)
        closed = self.close_round(rid, outcome="delivered", gate_result="not_applicable")
        receipt = closed["receipt"]
        m = receipt["measures"]
        self.assertEqual(m["handed_over"], 10)
        self.assertEqual(m["usable"], 10)
        self.assertEqual(m["by_outcome"]["clean"], 6)
        self.assertEqual(m["by_outcome"]["recovered"], 4)
        self.assertEqual(m["by_outcome"]["usable_unknown"], 0)
        self.assertEqual(m["repairs"]["incidents"], 4)
        self.assertEqual(m["repairs"]["affected_deliveries"], 4)
        self.assertEqual(m["repairs"]["by_cause"], {
            "marker_restore": {"incidents": 4, "affected_deliveries": 4}
        })
        self.assertEqual(m["recovered_with_unknown_cause"], 0)
        self.assertEqual(m["open_deliveries"], 0)
        self.assertEqual(sum(m["by_outcome"].values()), 10)
        self.assertIn("Marker restoration affected 4 handovers (4 documented repairs).", closed["notice"])

        fr = self.run_json("friction", "--workflow", "orchestrate")
        self.assertEqual(fr["definition_version"], "orchestrate/2")
        self.assertEqual(fr["excluded_legacy_rounds"], 0)
        self.assertEqual(fr["population"], {
            "units": 10, "parents": 1, "unit_kind": "delivery", "parent_kind": "round"
        })
        self.assertEqual(fr["partition"], {
            "clean": 6, "recovered": 4, "usable_unknown": 0, "partial": 0,
            "lost": 0, "unresolved": 0, "withdrawn": 0,
        })
        self.assertEqual(len(fr["causes"]), 1)
        cause = fr["causes"][0]
        self.assertEqual(cause["cause"], "marker_restore")
        self.assertEqual(cause["incidents"], 4)
        self.assertEqual(cause["affected_units"], 4)
        self.assertEqual(cause["population_units"], 10)
        self.assertEqual(cause["distinct_parents"], 1)
        self.assertEqual(cause["population_parents"], 1)
        self.assertEqual(set(cause["unit_ids"]), set(marker_ids))
        self.assertEqual(cause["unit_kind"], "delivery")
        self.assertEqual(cause["parent_kind"], "round")
        human = self.run_cli("friction", "--workflow", "orchestrate")
        self.assertEqual(human.returncode, 0)
        self.assertIn("Marker restoration: 4 incidents · 4/10 handovers · 1/1 rounds · ", human.stdout)

    def test_negative_control_no_manufactured_recovery_or_other_incident(self) -> None:
        rid = self.open_round()["round_id"]
        usable_unknown_ids = []

        # Nine receiptless rebuilt files with earlier captures, but no initial
        # direct usability and no documented remediation.
        for i in range(1, 7):
            d = self.handover(rid, self.make_brief(f"u{i}-brief.md"))
            cap, _ = self.make_reply(
                f"u{i}-cap", text="damaged capture", mode="capture-only",
                pass_=False, msg_id=f"m-u{i}-cap",
            )
            self.resolve(d, "--file", str(cap), "--stage", "first", "--save")
            final = self.make_bare_file(
                f"u{i}-final",
                text=f"=== begin read ===\nrebuilt {i}\n=== end read ===\nCOMPLETE\n",
            )
            if i == 6:
                res = self.resolve(
                    d, "--file", str(final), "--route", "rebuilt", "--stage", "retry"
                )
                self.assertEqual(res["acquisition_outcome"], "recovered")
                self.assertEqual(res["first_pass"], "recovered")
                self.assertEqual(res["receipt"]["incidents"], [])
                recovered_unknown_id = d
            else:
                res = self.resolve(
                    d, "--file", str(final), "--route", "rebuilt", "--stage", "refinement"
                )
                self.assertEqual(res["acquisition_outcome"], "usable_unknown")
                self.assertEqual(res["first_pass"], "unknown")
                usable_unknown_ids.append(d)
            # Final known usable file has no first-usable origin clock.
            self.assertIsNotNone(res["receipt"]["final_authoritative"])
            if i != 6:
                self.assertIsNone(res["receipt"]["first_usable"])
        # Three more rebuilt files whose earlier capture is unknown-stage, still unknown history.
        for i in range(7, 10):
            d = self.handover(rid, self.make_brief(f"u{i}-brief.md"))
            cap, _ = self.make_reply(
                f"u{i}-cap", text="damaged capture", mode="capture-only",
                pass_=False, msg_id=f"m-u{i}-cap",
            )
            self.resolve(d, "--file", str(cap), "--stage", "unknown", "--save")
            final = self.make_bare_file(
                f"u{i}-final",
                text=f"=== begin read ===\nrebuilt {i}\n=== end read ===\nCOMPLETE\n",
            )
            res = self.resolve(
                d, "--file", str(final), "--route", "rebuilt", "--stage", "refinement"
            )
            self.assertEqual(res["acquisition_outcome"], "usable_unknown")
            usable_unknown_ids.append(d)

        # A file lacking established acquisition is unresolved, not usable_unknown.
        d_bare = self.handover(rid, self.make_brief("bare-brief.md"))
        bare = self.make_bare_file("bare-file")
        res_bare = self.resolve(d_bare, "--file", str(bare), "--stage", "first")
        self.assertEqual(res_bare["acquisition_outcome"], "unresolved")
        self.assertEqual(res_bare["receipt"]["unresolved_reason"], "insufficient_evidence")
        self.assertIsNone(res_bare["receipt"]["usable"])

        # Known capture-only partial, not an incident.
        d_cap = self.handover(rid, self.make_brief("partial-brief.md"))
        cap, _ = self.make_reply("partial-cap", text="damaged", mode="capture-only", pass_=False)
        res_cap = self.resolve(d_cap, "--file", str(cap), "--stage", "first")
        self.assertEqual(res_cap["acquisition_outcome"], "partial")
        self.assertEqual(res_cap["receipt"]["incidents"], [])

        closed = self.close_round(rid, outcome="partial", gate_result="not_applicable")
        m = closed["receipt"]["measures"]
        self.assertEqual(m["handed_over"], 11)
        self.assertEqual(sum(m["by_outcome"].values()), 11)
        self.assertEqual(m["by_outcome"]["clean"], 0)
        self.assertEqual(m["by_outcome"]["usable_unknown"], 8)
        self.assertEqual(m["by_outcome"]["recovered"], 1)
        self.assertEqual(m["by_outcome"]["unresolved"], 1)
        self.assertEqual(m["by_outcome"]["partial"], 1)
        self.assertEqual(m["repairs"]["incidents"], 0)
        self.assertEqual(m["repairs"]["affected_deliveries"], 0)
        self.assertEqual(m["repairs"]["by_cause"], {})
        self.assertEqual(m["recovered_with_unknown_cause"], 1)
        self.assertNotIn("marker_restore", json.dumps(closed["receipt"]))
        self.assertNotIn("other", m["repairs"]["by_cause"])
        fr = self.run_json("friction", "--workflow", "orchestrate")
        self.assertEqual(fr["causes"], [])
        self.assertEqual(fr["repairs"]["incidents"], 0)
        human = self.run_cli("friction", "--workflow", "orchestrate")
        self.assertIn("No documented repair incidents in 11 measured handovers.", human.stdout)

    def test_restored_usable_original_after_saved_damaged_original_is_recovered(self) -> None:
        rid = self.open_round()["round_id"]
        d = self.handover(rid, self.make_brief("ro-brief.md"))
        cap, _ = self.make_reply(
            "ro-cap", text="damaged", mode="capture-only", pass_=False,
            msg_id="m-ro-cap", message_time=None, extracted_at=None,
        )
        saved = self.resolve(d, "--file", str(cap), "--stage", "first", "--save")
        self.assertEqual(saved["action"], "saved")
        restored, _ = self.make_reply(
            "ro-restored", mode="capture-only+marker-restored",
            msg_id="m-ro-restored", message_time="2026-12-19T12:00:00Z",
            extracted_at="2026-12-19T12:00:05Z",
        )
        res = self.resolve(d, "--file", str(restored), "--stage", "first")
        rec = res["receipt"]
        self.assertEqual(rec["first_usable"]["observation_id"], res["observation_id"])
        # No actual original_arrival_at: first arrival stays the damaged original's
        # observation reference with null time, never a synthetic repair-time link.
        self.assertEqual(rec["first_arrival"]["observation_id"], saved["observation_id"])
        self.assertIsNone(rec["first_arrival"]["arrival_at"])
        self.assertIsNone(rec["first_arrival"]["extracted_at"])
        self.assertEqual(rec["first_usable"]["arrival_at"], "2026-12-19T12:00:00Z")
        self.assertEqual(rec["acquisition_outcome"], "recovered")
        self.assertEqual(rec["first_pass"], "recovered")
        self.assertEqual(rec["incidents"], [{
            "observation_id": res["observation_id"],
            "phase": "initial",
            "causes": ["marker_restore"],
            "source": "receipt",
        }])
        closed = self.close_round(rid, outcome="delivered", gate_result="not_applicable")
        m = closed["receipt"]["measures"]
        self.assertEqual(m["by_outcome"]["recovered"], 1)
        self.assertEqual(m["repairs"]["incidents"], 1)
        self.assertEqual(m["recovered_with_unknown_cause"], 0)

    def test_artifact_variants_semantics_and_receipt_problems(self) -> None:
        rid = self.open_round()["round_id"]

        # Plain capture-only with favorable checks remains capture_only/partial.
        d = self.handover(rid, self.make_brief("a1-brief.md"))
        p, _ = self.make_reply("a1-cap", mode="capture-only", pass_=True)
        r = self.resolve(d, "--file", str(p), "--stage", "first")
        ev = r["receipt"]["evidence"][0]
        self.assertEqual(ev["acquisition"], "capture_only")
        self.assertEqual(r["receipt"]["acquisition_outcome"], "partial")
        self.assertEqual(r["receipt"]["incidents"], [])

        # Explicit restored variants map only their declared mechanisms.
        expectations = [
            ("a2", "capture-only+marker-restored", ["marker_restore"]),
            ("a3", "capture-only+collapse-restored", ["collapse_restore"]),
            ("a4", "capture-only+truncation-replaced", ["truncation_replace"]),
            ("a5", "marker-restored", ["marker_restore"]),
        ]
        for stem, mode, causes in expectations:
            d = self.handover(rid, self.make_brief(stem + "-brief.md"))
            p, _ = self.make_reply(stem, mode=mode)
            r = self.resolve(d, "--file", str(p), "--stage", "first")
            self.assertEqual(r["acquisition_outcome"], "recovered", (stem, r))
            self.assertEqual(r["receipt"]["incidents"][0]["causes"], causes)

        # Generic restored: true establishes restoration but no mechanism.
        d = self.handover(rid, self.make_brief("a6-brief.md"))
        p, _ = self.make_reply("a6", mode="capture-only", extra={"restored": True})
        r = self.resolve(d, "--file", str(p), "--stage", "first")
        self.assertEqual(r["acquisition_outcome"], "recovered")
        self.assertEqual(r["receipt"]["incidents"][0]["causes"], [])
        self.assertEqual(r["receipt"]["incidents"][0]["source"], "receipt")

        # Applied refinement output with no checks; independent profile check works.
        d = self.handover(rid, self.make_brief("a7-brief.md"))
        p, _ = self.make_reply("a7", mode="refinement-diff-applied", checks=None)
        r = self.resolve(d, "--file", str(p), "--stage", "refinement")
        ev = r["receipt"]["evidence"][0]
        self.assertEqual(ev["route"], "rebuilt")
        self.assertEqual(ev["acquisition"], "acquired")
        self.assertEqual(ev["contract"], "satisfied")
        self.assertEqual(ev["contract_checks"]["source"], "profile_snapshot")
        self.assertEqual(r["acquisition_outcome"], "usable_unknown")

        # Nonstandard terminal, forbidden lines, regex line_counts and trailing whitespace.
        custom_profile = {
            "required_lines": ["START"],
            "terminal_line": "DONE",
            "forbidden_lines": ["BAD"],
            "line_counts": [{"pattern": "^[0-9]+\\. .*", "exact": 2}],
            "version": 1,
        }
        d = self.handover(rid, self.make_brief("a8-brief.md", profile=custom_profile))
        good = self.make_bare_file("a8-good", "START\n1. one\n2. two\nDONE\n   \n")
        r = self.resolve(d, "--file", str(good), "--route", "owner_file", "--stage", "first")
        self.assertEqual(r["receipt"]["evidence"][0]["contract"], "satisfied")
        self.assertEqual(r["acquisition_outcome"], "clean")
        d = self.handover(rid, self.make_brief("a9-brief.md", profile=custom_profile))
        bad = self.make_bare_file("a9-bad", "START\n1. one\nBAD\nDONE\n")
        r = self.resolve(d, "--file", str(bad), "--route", "owner_file", "--stage", "first")
        self.assertEqual(r["receipt"]["evidence"][0]["contract"], "not_satisfied")
        self.assertEqual(r["acquisition_outcome"], "partial")

        # Missing adjacent receipt is normal absence, not a problem.
        d = self.handover(rid, self.make_brief("a10-brief.md"))
        bare = self.make_bare_file("a10-bare")
        r = self.resolve(d, "--file", str(bare), "--route", "owner_file", "--stage", "first")
        self.assertIsNone(r["receipt"]["evidence"][0]["receipt_problem"])
        self.assertEqual(r["acquisition_outcome"], "clean")

        # Explicit missing receipt is a material problem and does not fall through.
        d = self.handover(rid, self.make_brief("a11-brief.md"))
        bare = self.make_bare_file("a11-bare")
        missing = self.dir / "nope" / "absent.json"
        r = self.resolve(d, "--file", str(bare), "--receipt", str(missing), "--stage", "first")
        ev = r["receipt"]["evidence"][0]
        self.assertEqual(ev["receipt_problem"], "missing")
        self.assertEqual(ev["acquisition"], "unknown")
        self.assertEqual(r["receipt"]["unresolved_reason"], "insufficient_evidence")

        # Malformed adjacent receipt, unsupported mode, and digest mismatch.
        d = self.handover(rid, self.make_brief("a12-brief.md"))
        p, rec = self.make_reply("a12", mode="profile")
        rec.write_text("{not json")
        r = self.resolve(d, "--file", str(p), "--stage", "first")
        self.assertEqual(r["receipt"]["evidence"][0]["receipt_problem"], "unreadable")
        self.assertEqual(r["acquisition_outcome"], "unresolved")

        d = self.handover(rid, self.make_brief("a13-brief.md"))
        p, _ = self.make_reply("a13", mode="bespoke-mode")
        r = self.resolve(d, "--file", str(p), "--route", "owner_file", "--stage", "first")
        ev = r["receipt"]["evidence"][0]
        self.assertEqual(ev["receipt_problem"], "unsupported")
        self.assertEqual(r["acquisition_outcome"], "clean")  # independent route still establishes usability
        self.assertIn("unsupported", json.dumps(self.run_json("report", d)["receipt"]))

        d = self.handover(rid, self.make_brief("a14-brief.md"))
        p, rec = self.make_reply("a14", mode="profile")
        p.write_text("truncated revised answer")
        r = self.resolve(d, "--file", str(p), "--stage", "first")
        ev = r["receipt"]["evidence"][0]
        self.assertEqual(ev["receipt_problem"], "digest_mismatch")
        self.assertEqual(ev["route"], "unknown")
        self.assertEqual(ev["acquisition"], "unknown")
        self.assertIsNone(ev["arrival_at"])
        self.assertEqual(ev["contract"], "not_satisfied")
        self.assertEqual(r["receipt"]["acquisition_outcome"], "unresolved")

        # original_sha256/draft_sha256 are not mistaken for the output digest.
        d = self.handover(rid, self.make_brief("a15-brief.md"))
        p, _ = self.make_reply(
            "a15", mode="capture-only+marker-restored", sha=False,
            extra={"restored": True, "original_sha256": "a" * 64, "draft_sha256": "b" * 64},
        )
        r = self.resolve(d, "--file", str(p), "--stage", "first")
        self.assertEqual(r["receipt"]["evidence"][0]["receipt_problem"], None)
        self.assertEqual(r["acquisition_outcome"], "recovered")

        # Restored output is rechecked against the release contract, not predecessor checks.
        d = self.handover(rid, self.make_brief("a16-brief.md"))
        p, _ = self.make_reply(
            "a16", text="damaged", mode="capture-only+marker-restored", pass_=True
        )
        r = self.resolve(d, "--file", str(p), "--stage", "first")
        self.assertEqual(r["receipt"]["evidence"][0]["contract"], "not_satisfied")
        self.assertEqual(r["receipt"]["acquisition_outcome"], "partial")

        # Profile digest disagreement falls back to checking the release profile.
        d = self.handover(rid, self.make_brief("a17-brief.md"))
        p, _ = self.make_reply(
            "a17", text="damaged", mode="profile", pass_=True,
            extra={"profile_sha256": "not-the-release-profile"},
        )
        r = self.resolve(d, "--file", str(p), "--stage", "first")
        ev = r["receipt"]["evidence"][0]
        self.assertEqual(ev["contract"], "not_satisfied")
        self.assertEqual(ev["contract_checks"]["source"], "profile_snapshot")
        self.assertEqual(r["receipt"]["acquisition_outcome"], "partial")

        # Overrides cannot contradict mechanical facts; unknown facts can be supplied independently.
        d = self.handover(rid, self.make_brief("a18-brief.md"))
        p, rec = self.make_reply("a18", text="damaged", mode="capture-only", pass_=False)
        conflict_contract = self.run_fail(
            "orchestrate", "resolve", "--delivery", d, "--session", "s1",
            "--file", str(p), "--contract", "satisfied",
        )
        self.assertIn("conflicts", conflict_contract.stderr)
        conflict_acq = self.run_fail(
            "orchestrate", "resolve", "--delivery", d, "--session", "s1",
            "--file", str(p), "--acquisition", "acquired",
        )
        self.assertIn("conflicts", conflict_acq.stderr)
        d = self.handover(rid, self.make_brief("a19-brief.md"))
        bare = self.make_bare_file("a19-bare")
        r = self.resolve(
            d, "--file", str(bare), "--acquisition", "acquired", "--contract", "satisfied",
            "--stage", "first",
        )
        self.assertEqual(r["acquisition_outcome"], "usable_unknown")
        self.assertTrue(r["usable"])

    def test_incident_episodes_causes_dedupe_and_coverage(self) -> None:
        rid = self.open_round()["round_id"]
        # One restoration with multiple restore sites is one incident.
        d_sites = self.handover(rid, self.make_brief("i1-brief.md"))
        p, _ = self.make_reply(
            "i1", mode="capture-only+marker-restored", extra={"restore_sites": 3}
        )
        r = self.resolve(d_sites, "--file", str(p), "--stage", "first")
        self.assertEqual(len(r["receipt"]["incidents"]), 1)
        self.assertEqual(r["receipt"]["incidents"][0]["causes"], ["marker_restore"])

        # Same receipt imported twice is one observation and one incident.
        d_dup = self.handover(rid, self.make_brief("i2-brief.md"))
        p, _ = self.make_reply("i2", mode="capture-only+marker-restored")
        s1 = self.resolve(d_dup, "--file", str(p), "--stage", "first", "--save")
        s2 = self.resolve(d_dup, "--file", str(p), "--stage", "first", "--save")
        self.assertEqual(s1["observation_id"], s2["observation_id"])
        self.assertEqual(s2["action"], "duplicate_evidence_noop")
        r = self.resolve(d_dup, "--file", str(p), "--stage", "first")
        self.assertEqual(len(r["receipt"]["evidence"]), 1)
        self.assertEqual(len(r["receipt"]["incidents"]), 1)

        # One episode with two documented mechanisms.
        d_two = self.handover(rid, self.make_brief("i3-brief.md"))
        p = self.make_bare_file("i3-file")
        r = self.resolve(
            d_two, "--file", str(p), "--route", "owner_file", "--stage", "first",
            "--repair", "marker_restore", "--repair", "collapse_restore",
        )
        self.assertEqual(len(r["receipt"]["incidents"]), 1)
        self.assertEqual(
            r["receipt"]["incidents"][0]["causes"], ["collapse_restore", "marker_restore"]
        )

        # Two distinct episodes of one mechanism on one delivery.
        d_ep = self.handover(rid, self.make_brief("i4-brief.md"))
        orig = self.make_bare_file("i4-orig")
        self.resolve(
            d_ep, "--file", str(orig), "--route", "owner_file", "--stage", "first",
            "--repair", "marker_restore", "--save",
        )
        final = self.make_bare_file(
            "i4-final", "=== begin read ===\nrefined\n=== end read ===\nCOMPLETE\n"
        )
        r = self.resolve(
            d_ep, "--file", str(final), "--route", "owner_file", "--stage", "refinement",
            "--repair", "marker_restore",
        )
        self.assertEqual(len(r["receipt"]["incidents"]), 2)
        self.assertEqual([i["phase"] for i in r["receipt"]["incidents"]], ["initial", "refinement"])
        self.assertEqual(r["receipt"]["first_pass"], "recovered")

        # Generic restoration with no named mechanism + explicit other.
        d_generic = self.handover(rid, self.make_brief("i5-brief.md"))
        p, _ = self.make_reply("i5", mode="capture-only", extra={"restored": True})
        self.resolve(d_generic, "--file", str(p), "--stage", "first")
        d_other = self.handover(rid, self.make_brief("i6-brief.md"))
        p = self.make_bare_file("i6-file")
        self.resolve(
            d_other, "--file", str(p), "--route", "owner_file", "--stage", "first",
            "--repair", "other",
        )
        # Mere failed check is not an incident.
        d_fail = self.handover(rid, self.make_brief("i7-brief.md"))
        p, _ = self.make_reply("i7", text="damaged", mode="capture-only", pass_=False)
        self.resolve(d_fail, "--file", str(p), "--stage", "first")
        # Clean original + capture-only refinement damage: no incident, clean first pass.
        d_dam = self.handover(rid, self.make_brief("i8-brief.md"))
        orig, _ = self.make_reply("i8-orig", msg_id="m-i8o")
        self.resolve(d_dam, "--file", str(orig), "--stage", "first", "--save")
        cap, _ = self.make_reply("i8-cap", text="damaged", mode="capture-only", pass_=False, msg_id="m-i8c")
        r = self.resolve(d_dam, "--file", str(cap), "--stage", "refinement")
        self.assertEqual(r["receipt"]["incidents"], [])
        self.assertEqual(r["receipt"]["first_pass"], "clean")
        self.assertEqual(r["acquisition_outcome"], "partial")
        # Fileless failure is preserved, no incident, not an arrival.
        d_loss = self.handover(rid, self.make_brief("i9-brief.md"))
        saved = self.resolve(d_loss, "--save", "--acquisition", "failed", "--stage", "first")
        self.assertEqual(saved["action"], "saved")
        r = self.resolve(d_loss, "--end", "lost")
        ev = r["receipt"]["evidence"][0]
        self.assertEqual(ev["acquisition"], "failed")
        self.assertIsNone(ev["repair_source"])
        self.assertEqual(r["receipt"]["incidents"], [])
        self.assertIsNone(r["receipt"]["first_arrival"])
        # Relationship-only retry: recovered, no fabricated incident.
        d_rel = self.handover(rid, self.make_brief("i10-brief.md"))
        cap, _ = self.make_reply("i10-cap", text="damaged", mode="capture-only", pass_=False)
        self.resolve(d_rel, "--file", str(cap), "--stage", "first", "--save")
        repl = self.make_bare_file("i10-repl")
        r = self.resolve(d_rel, "--file", str(repl), "--route", "owner_file", "--stage", "retry")
        self.assertEqual(r["acquisition_outcome"], "recovered")
        self.assertEqual(r["receipt"]["incidents"], [])

        closed = self.close_round(rid, outcome="partial", gate_result="not_applicable")
        m = closed["receipt"]["measures"]
        self.assertEqual(m["by_outcome"]["recovered"], 7)
        self.assertEqual(m["by_outcome"]["partial"], 2)
        self.assertEqual(m["by_outcome"]["lost"], 1)
        self.assertEqual(m["repairs"]["incidents"], 7)
        self.assertEqual(m["repairs"]["by_cause"], {
            "collapse_restore": {"incidents": 1, "affected_deliveries": 1},
            "marker_restore": {"incidents": 5, "affected_deliveries": 4},
            "other": {"incidents": 1, "affected_deliveries": 1},
            "unknown_mechanism": {"incidents": 1, "affected_deliveries": 1},
        })
        # affected union: i1,i2,i3,i4,i5,i6 = 6 deliveries
        self.assertEqual(m["repairs"]["affected_deliveries"], 6)
        # recovered without named cause: i5 generic restored (unknown mechanism) + i10 retry = 2
        self.assertEqual(m["recovered_with_unknown_cause"], 2)

    def test_two_rounds_incident_parent_counts_and_friction_compare(self) -> None:
        # Round A: one marker restoration; round B: one marker + one lost.
        rid_a = self.open_round(locator=self.dir / "round-a")["round_id"]
        d = self.handover(rid_a, self.make_brief("a-brief.md"))
        p, _ = self.make_reply("a-reply", mode="capture-only+marker-restored")
        da = self.resolve(d, "--file", str(p), "--stage", "first")["delivery_id"]
        close_a = self.close_round(rid_a, outcome="delivered", gate_result="not_applicable")

        rid_b = self.open_round(locator=self.dir / "round-b", kind="review")["round_id"]
        d = self.handover(rid_b, self.make_brief("b1-brief.md"))
        p, _ = self.make_reply("b1-reply", mode="capture-only+marker-restored")
        db1 = self.resolve(d, "--file", str(p), "--stage", "first")["delivery_id"]
        d = self.handover(rid_b, self.make_brief("b2-brief.md"))
        db2 = self.resolve(d, "--end", "lost")["delivery_id"]
        close_b = self.close_round(rid_b, outcome="partial", gate_result="not_applicable")

        fr = self.run_json("friction", "--workflow", "orchestrate")
        self.assertEqual(fr["population"], {
            "units": 3, "parents": 2, "unit_kind": "delivery", "parent_kind": "round"
        })
        self.assertEqual(fr["partition"]["recovered"], 2)
        self.assertEqual(fr["partition"]["lost"], 1)
        self.assertEqual(fr["repairs"], {"incidents": 2, "affected_deliveries": 2})
        cause = fr["causes"][0]
        self.assertEqual(cause["cause"], "marker_restore")
        self.assertEqual(cause["incidents"], 2)
        self.assertEqual(cause["affected_units"], 2)
        self.assertEqual(cause["distinct_parents"], 2)
        outcomes = {o["outcome"]: o for o in fr["outcomes"]}
        self.assertEqual(outcomes["lost"]["affected_units"], 1)
        self.assertEqual(outcomes["lost"]["distinct_parents"], 1)
        self.assertEqual(outcomes["lost"]["unit_ids"], [db2])

        cmp = self.run_json(
            "compare", "--workflow", "orchestrate",
            "--boundary", close_b["receipt"]["closed_at"],
            "--counter-metric", "repairs.incidents",
        )
        self.assertEqual(cmp["definition_version"], "orchestrate/2")
        self.assertEqual(cmp["before"]["sample_size"], 1)
        self.assertEqual(cmp["after"]["sample_size"], 1)
        self.assertEqual(cmp["before"]["handed_over"], 1)
        self.assertEqual(cmp["before"]["usable"], 1)
        self.assertEqual(cmp["after"]["handed_over"], 2)
        self.assertEqual(cmp["after"]["usable"], 1)
        self.assertEqual(cmp["before"]["by_outcome"]["clean"], 0)
        self.assertEqual(cmp["before"]["by_outcome"]["recovered"], 1)
        self.assertEqual(cmp["before"]["repairs"], {
            "incidents": 1, "affected_deliveries": 1,
            "by_cause": {"marker_restore": {"incidents": 1, "affected_deliveries": 1}},
        })
        self.assertEqual(cmp["before"]["workflow_signature"], "orchestrate")
        self.assertEqual(cmp["before"]["collector_version"], "weval/orchestrate-2")
        self.assertEqual(cmp["countermeasure"], {"metric": "repairs.incidents", "before": 1, "after": 1})
        # Empty side has n=0 and null rates.
        cmp_empty = self.run_json(
            "compare", "--workflow", "orchestrate",
            "--boundary", "2099-01-01T00:00:00Z",
        )
        self.assertEqual(cmp_empty["after"]["sample_size"], 0)
        self.assertIsNone(cmp_empty["after"]["usable_rate_of_handed_over"])
        self.assertIsNone(cmp_empty["after"]["clean_first_pass_rate"])
        self.assertEqual(cmp_empty["after"]["handed_over"], 0)
        self.assertEqual(cmp_empty["after"]["by_outcome"], {k: 0 for k in (
            "clean", "recovered", "usable_unknown", "partial", "lost", "unresolved", "withdrawn"
        )})
        self.assertEqual(cmp_empty["after"]["effort"]["available"], 0)
        self.assertIsNone(cmp_empty["after"]["effort"]["business_tools"])
        self.assertIsNone(cmp_empty["after"]["effort"]["measurement_calls"])
        self.assertEqual(cmp_empty["before"]["sample_size"], 2)
        self.assertEqual(cmp_empty["before"]["handed_over"], 3)
        # Pooled rates across two rounds.
        cmp_pool = self.run_json(
            "compare", "--workflow", "orchestrate",
            "--boundary", "2000-01-01T00:00:00Z",
        )
        self.assertEqual(cmp_pool["after"]["handed_over"], 3)
        self.assertEqual(cmp_pool["after"]["usable"], 2)
        self.assertEqual(cmp_pool["after"]["usable_rate_of_handed_over"], round(2 / 3, 4))
        self.assertEqual(cmp_pool["after"]["clean_first_pass_rate"], 0.0)
        # Removed contribution/ratio counter-metric is rejected clearly.
        for removed in (
            "business_tools_per_contributing_delivery",
            "agent_active_s_per_contributing_delivery",
            "usable_rate_of_resolved",
            "contributing_deliveries",
            "dispositions",
            "recovery_causes",
        ):
            res = self.run_fail(
                "compare", "--workflow", "orchestrate",
                "--boundary", "2000-01-01T00:00:00Z",
                "--counter-metric", removed,
            )
            self.assertIn("unavailable under orchestrate/2", res.stderr)
        # Purpose filtering uses round kind, not delivery purpose.
        by_purpose = self.run_json(
            "compare", "--workflow", "orchestrate",
            "--boundary", close_b["receipt"]["closed_at"], "--purpose", "design",
        )
        self.assertEqual(by_purpose["before"]["handed_over"], 1)
        self.assertEqual(by_purpose["after"]["handed_over"], 0)  # round B is review
        self.assertEqual(by_purpose["after"]["sample_size"], 0)
        review = self.run_json(
            "compare", "--workflow", "orchestrate",
            "--boundary", close_b["receipt"]["closed_at"], "--purpose", "review",
        )
        self.assertEqual(review["before"]["handed_over"], 0)
        self.assertEqual(review["after"]["handed_over"], 2)
        self.assertEqual(review["after"]["sample_size"], 1)

    def test_population_zero_handover_saved_partial_and_live_children(self) -> None:
        # Zero-handover closed round is valid and has null rates.
        rid0 = self.open_round(locator=self.dir / "round-zero")["round_id"]
        closed0 = self.close_round(rid0, outcome="delivered", gate_result="not_applicable")
        m0 = closed0["receipt"]["measures"]
        self.assertEqual(m0["handed_over"], 0)
        self.assertEqual(m0["usable"], 0)
        self.assertEqual(m0["by_outcome"], {k: 0 for k in (
            "clean", "recovered", "usable_unknown", "partial", "lost", "unresolved", "withdrawn"
        )})
        self.assertIsNone(m0["usable_rate_of_handed_over"])
        self.assertIsNone(m0["clean_first_pass_rate"])
        self.assertEqual(m0["by_purpose"], {})
        self.assertIsNone(closed0["notice"])
        human0 = self.run_cli("orchestrate", "close", "--round", rid0, "--session", "s1",
                              "--outcome", "delivered", "--gate-result", "not_applicable")
        self.assertIn("no handovers", human0.stdout)
        self.assertNotIn("100%", human0.stdout)
        self.assertNotIn("0/0", human0.stdout)

        # Live round child closed under still-live parent is excluded from friction population.
        rid = self.open_round(locator=self.dir / "round-live")["round_id"]
        d_saved = self.handover(rid, self.make_brief("saved-brief.md"), purpose="repair")
        p, _ = self.make_reply("saved-cap", text="damaged", mode="capture-only", pass_=False)
        self.resolve(d_saved, "--file", str(p), "--stage", "first", "--save")
        d_clean = self.handover(rid, self.make_brief("clean-brief.md"), purpose="consultation")
        p, _ = self.make_reply("clean-reply")
        self.resolve(d_clean, "--file", str(p), "--stage", "first")
        fr_live = self.run_json("friction", "--workflow", "orchestrate")
        # only rid0 eligible (zero handovers); child under live round is not in population
        self.assertEqual(fr_live["population"]["parents"], 1)
        self.assertEqual(fr_live["population"]["units"], 0)
        # pending saved partial appears on live parent open-items and continuation
        items = self.run_json("open-items")["items"]
        self.assertIn(d_saved, [i["unit_id"] for i in items])
        closed = self.close_round(rid, outcome="partial", gate_result="not_applicable")
        m = closed["receipt"]["measures"]
        self.assertEqual(m["handed_over"], 2)
        self.assertEqual(m["by_outcome"]["clean"], 1)
        self.assertEqual(m["by_outcome"]["unresolved"], 1)
        self.assertEqual(m["open_deliveries"], 1)
        saved_entry = next(e for e in closed["receipt"]["deliveries"] if e["delivery_id"] == d_saved)
        self.assertEqual(saved_entry["acquisition_outcome"], "unresolved")
        self.assertEqual(saved_entry["unresolved_reason"], "pending")
        self.assertEqual(saved_entry["first_pass"], "not_usable")
        self.assertEqual(saved_entry["purpose"], "repair")
        by_purpose = m["by_purpose"]
        self.assertEqual(by_purpose["repair"]["handed_over"], 1)
        self.assertEqual(by_purpose["repair"]["by_outcome"]["unresolved"], 1)
        self.assertEqual(by_purpose["consultation"]["usable"], 1)
        # After close, friction includes the round's complete population including pending.
        fr_after = self.run_json("friction", "--workflow", "orchestrate")
        self.assertEqual(fr_after["population"]["units"], 2)
        self.assertEqual(fr_after["population"]["parents"], 2)
        outcomes = {o["outcome"]: o for o in fr_after["outcomes"]}
        self.assertEqual(outcomes["unresolved"]["affected_units"], 1)
        self.assertEqual(outcomes["unresolved"]["unit_ids"], [d_saved])
        # open-items excludes historical unresolved child after parent close.
        self.assertNotIn(d_saved, [i["unit_id"] for i in self.run_json("open-items")["items"]])

    def test_protocol_budget_22_invocations_and_first_file_equivalence(self) -> None:
        # Ten ordinary deliveries: open + 10*(handover+resolve) + close = 22.
        self.enable()
        calls = 0
        opened = self.run_json(
            "orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "none",
            "--locator", str(self.dir / "budget-1"),
        )
        calls += 1
        rid = opened["round_id"]
        for i in range(1, 11):
            brief = self.make_brief(f"b1-{i}-brief.md")
            d = self.run_json(
                "orchestrate", "handover", "--round", rid, "--session", "s1", "--brief", str(brief)
            )["delivery_id"]
            calls += 1
            reply, _ = self.make_reply(f"b1-{i}-reply")
            res = self.run_json(
                "orchestrate", "resolve", "--delivery", d, "--session", "s1",
                "--file", str(reply), "--stage", "first",
            )
            calls += 1
            self.assertEqual(res["acquisition_outcome"], "clean")
        closed = self.run_json(
            "orchestrate", "close", "--round", rid, "--session", "s1",
            "--outcome", "delivered", "--gate-result", "not_applicable",
        )
        calls += 1
        self.assertEqual(calls, 22)
        self.assertEqual(closed["receipt"]["measures"]["usable"], 10)
        self.assertEqual(closed["receipt"]["measures"]["clean_first_pass_rate"], 1.0)

        # Ten original-plus-final deliveries with surviving evidence through --first-file:
        # same 22 boundary invocations; marker restoration adds no extra invocation.
        opened = self.run_json(
            "orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "none",
            "--locator", str(self.dir / "budget-2"),
        )
        calls = 1
        rid2 = opened["round_id"]
        for i in range(1, 11):
            brief = self.make_brief(f"b2-{i}-brief.md")
            d = self.run_json(
                "orchestrate", "handover", "--round", rid2, "--session", "s1", "--brief", str(brief)
            )["delivery_id"]
            calls += 1
            if i == 1:
                orig, _ = self.make_reply(f"b2-{i}-orig", mode="capture-only+marker-restored")
            else:
                orig, _ = self.make_reply(f"b2-{i}-orig")
            final = self.make_bare_file(
                f"b2-{i}-final", text=f"=== begin read ===\nfinal {i}\n=== end read ===\nCOMPLETE\n"
            )
            res = self.run_json(
                "orchestrate", "resolve", "--delivery", d, "--session", "s1",
                "--first-file", str(orig), "--file", str(final), "--route", "rebuilt",
                "--stage", "refinement",
            )
            calls += 1
            self.assertEqual(len(res["receipt"]["evidence"]), 2)
            if i == 1:
                self.assertEqual(res["acquisition_outcome"], "recovered")
                self.assertEqual(len(res["receipt"]["incidents"]), 1)
            else:
                self.assertEqual(res["acquisition_outcome"], "clean")
        closed2 = self.run_json(
            "orchestrate", "close", "--round", rid2, "--session", "s1",
            "--outcome", "delivered", "--gate-result", "not_applicable",
        )
        calls += 1
        self.assertEqual(calls, 22)
        self.assertEqual(closed2["receipt"]["measures"]["usable"], 10)
        self.assertEqual(closed2["receipt"]["measures"]["by_outcome"]["recovered"], 1)
        self.assertEqual(closed2["receipt"]["measures"]["repairs"]["incidents"], 1)

    def test_notices_report_rendering_and_export_privacy_cleanup(self) -> None:
        rid = self.open_round(kind="review", gates="required")["round_id"]
        # Clean delivery with ordinary refinement and unavailable adjacent receipt: notice no extra noise.
        d_clean = self.handover(rid, self.make_brief("p1-brief.md"))
        orig, _ = self.make_reply("p1-orig", msg_id="m-p1o")
        final = self.make_bare_file(
            "p1-final", "=== begin read ===\nP1 SECRET PHRASE\n=== end read ===\nCOMPLETE\n"
        )
        self.resolve(
            d_clean, "--first-file", str(orig), "--file", str(final), "--route", "rebuilt",
            "--stage", "refinement",
        )
        # Lost and unresolved commissions.
        d_lost = self.handover(rid, self.make_brief("p2-brief.md"))
        self.resolve(d_lost, "--end", "lost")
        d_unres = self.handover(rid, self.make_brief("p3-brief.md"))
        # Later-refinement marker repair on clean original.
        d_late = self.handover(rid, self.make_brief("p4-brief.md"))
        orig2, _ = self.make_reply("p4-orig", msg_id="m-p4o")
        refined2 = self.make_bare_file(
            "p4-final", "=== begin read ===\nrefined secret\n=== end read ===\nCOMPLETE\n"
        )
        self.resolve(
            d_late, "--first-file", str(orig2), "--file", str(refined2), "--route", "rebuilt",
            "--stage", "refinement", "--repair", "marker_restore",
        )
        # Unknown first-pass history + material evidence problem in one settled usable answer.
        d_unknown = self.handover(rid, self.make_brief("p5-brief.md"))
        bare = self.make_bare_file("p5-bare", "=== begin read ===\nsecret\n=== end read ===\nCOMPLETE\n")
        missing_receipt = self.dir / "secret-dir" / "missing.source.json"
        res_unknown = self.resolve(
            d_unknown, "--file", str(bare), "--receipt", str(missing_receipt),
            "--route", "rebuilt", "--stage", "refinement",
        )
        self.assertEqual(res_unknown["acquisition_outcome"], "usable_unknown")
        self.assertEqual(res_unknown["receipt"]["evidence"][0]["receipt_problem"], "missing")

        closed = self.close_round(rid, outcome="partial", gate_result="failed")
        notice = closed["notice"]
        self.assertIsNotNone(notice)
        self.assertIn("Unresolved commissions: 1", notice)
        self.assertIn("Lost commissions: 1", notice)
        self.assertIn("1 marker repair on 1 later refinement; original delivery clean.", notice)
        self.assertIn("with unknown first-pass history", notice)
        self.assertIn("Measurement evidence problems on 1 delivery: missing", notice)
        self.assertIn("Direct execution unavailable (no execution slice captured).", notice)
        # Ordering of notice groups.
        order = [
            notice.index("Unresolved commissions"),
            notice.index("Lost commissions"),
            notice.index("later refinement"),
            notice.index("unknown first-pass history"),
            notice.index("Measurement evidence problems"),
        ]
        self.assertEqual(order, sorted(order))
        human = self.run_cli(
            "orchestrate", "close", "--round", rid, "--session", "s1",
            "--outcome", "partial", "--gate-result", "failed",
        )
        self.assertEqual(human.returncode, 0)
        self.assertIn("round " + rid, human.stdout)
        self.assertIn("notice: ", human.stdout)
        self.assertIn("direct:", human.stdout)
        # Report rendering includes repair causes, abandoned refinement incident phase, evidence problems.
        rep_human = self.run_cli("report", rid)
        self.assertIn("orchestrate/2 round", rep_human.stdout)
        self.assertIn("Marker restoration", rep_human.stdout)
        self.assertIn("evidence problems: missing", rep_human.stdout)
        # Delivery report shows three references and evidence.
        d_rep = self.run_json("report", d_clean)
        self.assertEqual(d_rep["view"], "close_snapshot")
        self.assertIn("final_authoritative", d_rep["receipt"])
        self.assertEqual(d_rep["receipt"]["first_pass"], "clean")
        delivery_human = self.run_cli("report", d_clean)
        self.assertIn("orchestrate/2 delivery", delivery_human.stdout)
        self.assertIn("first_arrival=", delivery_human.stdout)
        self.assertIn("first_pass_established=True", delivery_human.stdout)

        # Delete all synthetic reply artifacts after settlement; reads still work from preserved facts.
        for path in sorted((self.round_dir / "replies").iterdir()):
            if path.is_file():
                path.unlink()
        rep = self.run_json("report", rid)
        self.assertEqual(rep["receipt"]["measures"]["handed_over"], 5)
        hist = self.run_json("history", "--workflow", "orchestrate")
        self.assertTrue(hist["items"])
        fr = self.run_json("friction", "--workflow", "orchestrate")
        self.assertEqual(fr["population"]["units"], 5)
        # Content-free export: no reply phrases, source paths, profile raw text, message ids or repair prose.
        out = self.dir / "export-out"
        exp = self.run_json("export", "--workflow", "orchestrate", "--out", str(out))
        data_text = Path(exp["json"]).read_text()
        md_text = Path(exp["markdown"]).read_text()
        combined = data_text + md_text
        for secret in (
            "P1 SECRET PHRASE", "refined secret", "secret-dir", "hello", "m-p1o",
            "=== begin read ===", "COMPLETE", "secret-dir",
        ):
            self.assertNotIn(secret, combined)
        self.assertIn("orchestrate/2", combined)
        # Unresolved child appears as as_of_parent_close projection, not invented close receipt.
        exported = json.loads(data_text)
        root = next(u for u in exported["units"] if u["receipt"]["unit_id"] == rid)
        projected = [
            c for c in root["children"]
            if c.get("as_of_parent_close")
        ]
        self.assertEqual(len(projected), 1)
        self.assertEqual(projected[0]["unit_id"], d_unres)
        self.assertEqual(projected[0]["status"], "unresolved_at_parent_close")
        self.assertNotIn("receipt", projected[0])
        self.assertEqual(projected[0]["projection"]["acquisition_outcome"], "unresolved")
        self.assertEqual(projected[0]["projection"]["unresolved_reason"], "pending")
        self.assertIn("unresolved_at_parent_close", md_text)

        # Delivery report for unresolved child of closed round is historical.
        child_rep = self.run_json("report", d_unres)
        self.assertEqual(child_rep["view"], "as_of_parent_close")
        self.assertEqual(child_rep["delivery"]["unresolved_reason"], "pending")

    def test_ordinary_clean_notice_null_with_available_provisional_effort(self) -> None:
        # Build a synthetic opencode DB where effort is available and provisional.
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from test_effort_breaks import OpenCodeFixture
        oc = self.dir / "opencode.db"
        fx = OpenCodeFixture(oc)
        fx.add_assistant("s1", "a0", 900, 1400)
        fx.tool("s1", "m_open", 1, 1000, None, "running", "c_open", "weval orchestrate open --session s1 --kind design")
        fx.tool("s1", "m_biz", 1, 1200, 1300, "completed", "c_biz", "python3 check.py brief")
        fx.add_assistant("s1", "m_close", 1900, None)
        fx.tool("s1", "m_close", 1, 2000, None, "running", "c_close", "weval orchestrate close --round r --session s1")
        self.env["WEVAL_OPENCODE_DB"] = str(oc)
        self.enable()
        opened = self.run_json(
            "orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "none",
            "--locator", str(self.round_dir), "--opencode-db", str(oc),
        )
        rid = opened["round_id"]
        d = self.handover(rid, self.make_brief("n1-brief.md"))
        p, _ = self.make_reply("n1-reply")
        self.resolve(d, "--file", str(p), "--stage", "first")
        closed = self.run_json(
            "orchestrate", "close", "--round", rid, "--session", "s1",
            "--outcome", "delivered", "--gate-result", "not_applicable", "--opencode-db", str(oc),
        )
        self.assertIsNone(closed["notice"])
        self.assertTrue(closed["receipt"]["effort"]["provisional"])
        self.assertEqual(closed["receipt"]["effort"]["scope"], "direct_sessions")
        human = self.run_json(
            "orchestrate", "close", "--round", rid, "--session", "s1",
            "--outcome", "delivered", "--gate-result", "not_applicable", "--opencode-db", str(oc),
        )
        # duplicate close still returns same notice null and receipt
        self.assertIsNone(human["notice"])
        self.assertEqual(human["receipt"], closed["receipt"])
        self.assertIn("orchestrate/2 round", self.run_cli("history", "--workflow", "orchestrate").stdout)

    def test_legacy_fixture_preserved_excluded_and_labelled(self) -> None:
        # Create a legacy schema-1 shaped round and children directly in the private temp store.
        self.enable()
        self.run_json("status")  # ensure config exists only, no store needed yet
        self.run_json(
            "orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "none",
            "--locator", str(self.dir / "unused"),
        )
        con = sqlite3.connect(self.data / "evals.db")
        con.row_factory = sqlite3.Row
        legacy_round = "u_legacyround"
        legacy_child = "u_legacychild"
        old_receipt = {
            "schema": 1,
            "unit_id": legacy_round,
            "workflow": "orchestrate",
            "kind": "round",
            "purpose": "design",
            "parent_id": None,
            "status": "closed",
            "outcome": "delivered",
            "opened_at": "2026-12-18T10:00:00.000Z",
            "closed_at": "2026-12-18T11:00:00.000Z",
            "duration_ms": 3600000,
            "facts": {"gate_result": "passed"},
            "children": {"total": 10, "statuses": {"closed": 10}, "outcomes": {"clean": 6, "recovered": 4}, "unresolved": []},
            "effort": {
                "coverage": "exact_scoped", "anchors": "exact_scoped", "provisional": False,
                "captured_slices": 1, "expected_slices": 1, "missing_slices": 0,
                "elapsed_ms": 1000, "elapsed_s": 1.0, "agent_active_ms": 500, "agent_active_s": 0.5,
                "business_tools": 7, "business_tool_statuses": {"completed": 7},
                "measurement_calls": 22, "attempted_error_no_run": 0, "streaming_unstarted": 0,
                "assistant_intervals": 1, "tool_intervals": 1,
            },
            "partial_observation": False,
            "gate_result": "passed",
            "measures": {
                "handed_over": 10, "usable": 10, "clean": 6, "recovered": 4,
                "usable_rate_of_handed_over": 1.0, "clean_first_pass_rate": 0.6,
                "usable_rate_of_resolved": 1.0, "contributing_deliveries": 7,
                "dispositions": {"used_as_is": 7, "not_used": 3},
                "recovery_causes": {"marker_restore": 0, "other": 9},
                "by_outcome": {"clean": 6, "recovered": 4, "partial": 0, "lost": 0, "unresolved": 0, "withdrawn": 0},
                "business_tools_per_contributing_delivery": 1.0,
                "agent_active_s_per_contributing_delivery": 0.07,
            },
        }
        old_child = {
            "schema": 1, "unit_id": legacy_child, "workflow": "orchestrate", "kind": "delivery",
            "purpose": "consultation", "parent_id": legacy_round, "status": "closed",
            "outcome": "recovered", "disposition": "used_as_is", "contribution": True,
            "acquisition_outcome": "recovered", "usable": True,
            "observations": [{"recovery": "other", "acquisition": "acquired", "contract": "satisfied"}],
        }
        con.execute(
            "INSERT INTO events (event_id, unit_id, parent_id, workflow, kind, occurred_at, observed_at, source, operation_key, payload, supersedes) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("ev_lopen", legacy_round, None, "orchestrate", "open", None, "2026-12-18T10:00:00.000Z", "weval",
             "legacy-open", json.dumps({"unit_kind": "round", "purpose": "design", "gates": "none", "locator_key": "loc_legacy", "session_id": "s1", "open_marker": None}), None),
        )
        con.execute(
            "INSERT INTO events (event_id, unit_id, parent_id, workflow, kind, occurred_at, observed_at, source, operation_key, payload, supersedes) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("ev_lclose", legacy_round, None, "orchestrate", "close", None, "2026-12-18T11:00:00.000Z", "weval",
             "legacy-close", json.dumps({"status": "closed", "outcome": "delivered", "facts": {"gate_result": "passed"}, "receipt": old_receipt}), None),
        )
        con.execute(
            "INSERT INTO events (event_id, unit_id, parent_id, workflow, kind, occurred_at, observed_at, source, operation_key, payload, supersedes) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("ev_lcopen", legacy_child, legacy_round, "orchestrate", "open", None, "2026-12-18T10:10:00.000Z", "weval",
             "legacy-child-open", json.dumps({"unit_kind": "delivery", "purpose": "consultation", "session_id": "s1", "brief_name": "1-brief.md"}), None),
        )
        con.execute(
            "INSERT INTO events (event_id, unit_id, parent_id, workflow, kind, occurred_at, observed_at, source, operation_key, payload, supersedes) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("ev_lcclose", legacy_child, legacy_round, "orchestrate", "close", None, "2026-12-18T10:30:00.000Z", "weval",
             "legacy-child-close", json.dumps({"status": "closed", "outcome": "recovered", "facts": {}, "receipt": old_child}), None),
        )
        con.commit()
        con.close()

        def stored_receipt(event_id: str) -> dict:
            c = sqlite3.connect(self.data / "evals.db")
            try:
                payload = json.loads(c.execute("SELECT payload FROM events WHERE event_id = ?", (event_id,)).fetchone()[0])
                return payload["receipt"]
            finally:
                c.close()

        before_round = stored_receipt("ev_lclose")
        before_child = stored_receipt("ev_lcclose")

        rep = self.run_json("report", legacy_round)
        self.assertEqual(rep["view"], "close_snapshot")
        self.assertEqual(rep["receipt"], old_receipt)
        self.assertTrue(rep["legacy"])
        self.assertEqual(
            rep["warning"],
            "Legacy orchestrate definition; recovery attribution is unreliable and excluded from v2 diagnostics.",
        )
        self.assertEqual(stored_receipt("ev_lclose"), before_round)
        legacy_human = self.run_cli("report", legacy_round)
        self.assertIn("Legacy orchestrate definition", legacy_human.stdout)
        self.assertIn("legacy orchestrate round", legacy_human.stdout)
        self.assertIn("10/10 usable", legacy_human.stdout)
        self.assertIn("clean 6", legacy_human.stdout)
        self.assertIn("recovered 4", legacy_human.stdout)
        self.assertNotIn("contributing", legacy_human.stdout)
        self.assertNotIn("other: 9", legacy_human.stdout)

        hist = self.run_json("history", "--workflow", "orchestrate")
        self.assertIn(old_receipt, hist["items"])
        self.assertIn(old_child, hist["items"])
        hist_human = self.run_cli("history", "--workflow", "orchestrate")
        self.assertIn("Legacy orchestrate definition", hist_human.stdout)
        self.assertIn("legacy orchestrate round", hist_human.stdout)
        self.assertNotIn("contributing", hist_human.stdout)

        # Legacy receipts are excluded from v2 friction and compare, explicitly counted.
        fr = self.run_json("friction", "--workflow", "orchestrate")
        self.assertEqual(fr["excluded_legacy_rounds"], 1)
        self.assertEqual(fr["population"]["parents"], 0)
        self.assertEqual(fr["population"]["units"], 0)
        self.assertEqual(fr["causes"], [])
        fr_human = self.run_cli("friction", "--workflow", "orchestrate")
        self.assertIn("No orchestrate/2 rounds; 1 legacy round excluded.", fr_human.stdout)
        self.assertNotIn("No documented repair incidents", fr_human.stdout)
        cmp = self.run_json(
            "compare", "--workflow", "orchestrate", "--boundary", "2027-01-01T00:00:00Z",
        )
        self.assertEqual(cmp["excluded_legacy_rounds"], 1)
        self.assertEqual(cmp["before"]["sample_size"], 0)
        self.assertEqual(cmp["after"]["sample_size"], 0)
        self.assertEqual(cmp["before"]["excluded_legacy_rounds"], 1)
        cmp_human = self.run_cli(
            "compare", "--workflow", "orchestrate", "--boundary", "2027-01-01T00:00:00Z",
        )
        self.assertIn("legacy rounds excluded: 1", cmp_human.stdout)

        # Add one v2 round and prove its diagnostics are not contaminated by legacy.
        rid = self.open_round(locator=self.dir / "round-v2")["round_id"]
        d = self.handover(rid, self.make_brief("v2-brief.md"))
        p, _ = self.make_reply("v2-reply", mode="capture-only+marker-restored")
        self.resolve(d, "--file", str(p), "--stage", "first")
        self.close_round(rid, outcome="delivered", gate_result="not_applicable")
        fr2 = self.run_json("friction", "--workflow", "orchestrate")
        self.assertEqual(fr2["excluded_legacy_rounds"], 1)
        self.assertEqual(fr2["population"], {
            "units": 1, "parents": 1, "unit_kind": "delivery", "parent_kind": "round"
        })
        self.assertEqual(fr2["causes"][0]["cause"], "marker_restore")
        self.assertEqual(fr2["causes"][0]["incidents"], 1)
        self.assertEqual(fr2["causes"][0]["affected_units"], 1)
        self.assertNotIn("other", {c["cause"] for c in fr2["causes"]})
        self.assertEqual(fr2["partition"]["clean"], 0)
        self.assertEqual(fr2["partition"]["recovered"], 1)

        # Export preserves original legacy receipt and labels legacy vs v2; markdown warns once.
        out = self.dir / "legacy-export"
        exp = self.run_json("export", "--workflow", "orchestrate", "--out", str(out))
        data = json.loads(Path(exp["json"]).read_text())
        legacy_unit = next(u for u in data["units"] if u["receipt"]["unit_id"] == legacy_round)
        self.assertEqual(legacy_unit["receipt"], old_receipt)
        self.assertEqual(legacy_unit["definition_version"], "legacy")
        v2_unit = next(u for u in data["units"] if u["receipt"]["unit_id"] == rid)
        self.assertEqual(v2_unit["receipt"]["definition_version"], "orchestrate/2")
        md = Path(exp["markdown"]).read_text()
        self.assertEqual(md.count("Warning:"), 1)
        self.assertIn("- definition: legacy", md)
        self.assertIn("- definition: orchestrate/2", md)
        self.assertIn("deliveries (legacy): usable=10/10", md)
        self.assertNotIn("contributing", md)
        self.assertEqual(stored_receipt("ev_lclose"), before_round)
        self.assertEqual(stored_receipt("ev_lcclose"), before_child)

    def test_legacy_active_continuation_returns_unavailable_and_off_releases(self) -> None:
        # Create the store schema, then seed a legacy open binding.
        seed = self.open_round(locator=self.dir / "seed")["round_id"]
        self.close_round(seed, outcome="delivered", gate_result="not_applicable")
        con = sqlite3.connect(self.data / "evals.db")
        locator = "loc_legacy_live"
        con.execute(
            "INSERT INTO events (event_id, unit_id, parent_id, workflow, kind, occurred_at, observed_at, source, operation_key, payload, supersedes) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("ev_lopen_live", "u_legacylive", None, "orchestrate", "open", None, "2026-12-18T10:00:00.000Z", "weval",
             "legacy-live-open", json.dumps({"unit_kind": "round", "purpose": "design", "gates": "none", "locator_key": locator, "session_id": "s1", "open_marker": None}), None),
        )
        con.execute(
            "INSERT INTO bindings (workflow, locator_key, unit_id, created_at, active) VALUES ('orchestrate', ?, 'u_legacylive', '2026-12-18T10:00:00.000Z', 1)",
            (locator,),
        )
        con.commit()
        con.close()
        # Without --locator activation is default off, so use path locator that hashes to same key:
        # force lookup by opening via locator? Use WEVAL store directly: resolve_activation only uses locator if provided.
        # Re-encode the test locator as the canonical string that produces locator_key.
        from urllib.parse import quote
        import hashlib
        # bindings locator_key must equal locator_key("<value>"); choose path value and update binding.
        loc_value = str(self.dir / "legacy-live-round")
        canon = str(Path(loc_value).expanduser().resolve(strict=False))
        key = "loc_" + hashlib.sha256(canon.encode("utf-8")).hexdigest()[:24]
        con = sqlite3.connect(self.data / "evals.db")
        con.execute("UPDATE bindings SET locator_key = ? WHERE locator_key = ?", (key, locator))
        con.commit()
        con.close()
        res = self.run_cli(
            "--json", "orchestrate", "open", "--session", "s2", "--locator", loc_value,
        )
        self.assertEqual(res.returncode, 0)
        out = json.loads(res.stdout)
        self.assertFalse(out["enabled"])
        self.assertEqual(out["reason"], "legacy_continuation")
        self.assertIn("Legacy", out["warning"])
        self.assertNotIn("wrote", out)
        # Explicit --off releases the live binding.
        off = self.run_json(
            "orchestrate", "open", "--session", "s2", "--locator", loc_value, "--off",
        )
        self.assertFalse(off["enabled"])
        self.assertEqual(off["reason"], "explicit_off")
        self.assertEqual(off["previous_continuation_stopped"], "u_legacylive")
        self.assertEqual(self.run_json("open-items")["items"], [])


if __name__ == "__main__":
    unittest.main()
