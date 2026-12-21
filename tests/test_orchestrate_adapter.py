#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v2_helpers import DEFAULT_PROFILE, VALID, V2Base  # noqa: E402


class OrchestrateV2AdapterTests(V2Base):
    def test_default_off_writes_nothing(self) -> None:
        out = self.run_json(
            "orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "none",
            "--locator", str(self.round_dir),
        )
        self.assertFalse(out["enabled"])
        self.assertEqual(out["action"], "disabled")
        self.assertFalse(self.config.exists())
        self.assertFalse(self.data.exists())

    def test_retired_commands_and_flags_are_unsupported_and_help_lists_new_surface(self) -> None:
        rid = self.open_round()["round_id"]
        brief = self.make_brief("1-brief.md")
        for old in (
            ("orchestrate", "receive", "--delivery", "u_x", "--session", "s1"),
            ("orchestrate", "authority", "--delivery", "u_x", "--session", "s1", "--authority", "accepted"),
            ("orchestrate", "dispose", "--delivery", "u_x", "--session", "s1", "--disposition", "used_as_is"),
        ):
            res = self.run_cli(*old)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("invalid choice", res.stderr)
        role_res = self.run_cli(
            "--json", "orchestrate", "handover", "--round", rid, "--session", "s1",
            "--brief", str(brief), "--role", "thinker", "--model", "m1",
        )
        self.assertNotEqual(role_res.returncode, 0)
        close_facts = self.run_cli(
            "--json", "orchestrate", "close", "--round", rid, "--session", "s1",
            "--outcome", "delivered", "--facts", "{}",
        )
        self.assertNotEqual(close_facts.returncode, 0)
        help_out = self.run_cli("--help")
        self.assertEqual(help_out.returncode, 0)
        for forbidden in ("finalize", "reconcile", "rebuild-history", "scan", "batch", "quality", "score", "explain"):
            self.assertNotIn(f"--{forbidden}", help_out.stdout)
        orch_help = self.run_cli("orchestrate", "--help")
        self.assertEqual(orch_help.returncode, 0)
        for name in ("open", "handover", "resolve", "suspend", "close"):
            self.assertIn(name, orch_help.stdout)
        for name in ("receive", "authority", "dispose"):
            self.assertNotIn(name, orch_help.stdout)

    def test_ordinary_clean_round_and_close_notice_and_report(self) -> None:
        opened = self.open_round(kind="implementation", gates="required")
        self.assertEqual(opened["definition_version"], "orchestrate/2")
        rid = opened["round_id"]
        brief = self.make_brief("1-brief.md")
        d1 = self.handover(rid, brief)
        reply, _ = self.make_reply("1-reply")
        res = self.resolve(d1, "--file", str(reply), "--stage", "first")
        self.assertEqual(res["action"], "resolved")
        self.assertEqual(res["acquisition_outcome"], "clean")
        self.assertEqual(res["first_pass"], "clean")
        self.assertTrue(res["usable"])
        receipt = res["receipt"]
        self.assertEqual(receipt["schema"], 2)
        self.assertEqual(receipt["definition_version"], "orchestrate/2")
        self.assertEqual(receipt["collector_version"], "weval/orchestrate-2")
        self.assertEqual(receipt["acquisition_outcome"], "clean")
        self.assertEqual(receipt["first_pass"], "clean")
        self.assertTrue(receipt["usable"])
        self.assertEqual(receipt["final_authoritative"]["observation_id"], res["observation_id"])
        self.assertEqual(receipt["first_arrival"]["arrival_at"], "2026-12-19T10:00:00Z")
        self.assertEqual(receipt["first_usable"]["arrival_at"], "2026-12-19T10:00:00Z")
        self.assertEqual(receipt["incidents"], [])
        closed = self.close_round(rid, outcome="delivered", gate_result="passed")
        r = closed["receipt"]
        self.assertEqual(r["schema"], 2)
        self.assertEqual(r["definition_version"], "orchestrate/2")
        self.assertEqual(r["gate_result"], "passed")
        m = r["measures"]
        self.assertEqual(m["handed_over"], 1)
        self.assertEqual(m["usable"], 1)
        self.assertEqual(m["by_outcome"], {
            "clean": 1, "recovered": 0, "usable_unknown": 0, "partial": 0,
            "lost": 0, "unresolved": 0, "withdrawn": 0,
        })
        self.assertEqual(m["usable_rate_of_handed_over"], 1.0)
        self.assertEqual(m["clean_first_pass_rate"], 1.0)
        self.assertEqual(m["open_deliveries"], 0)
        self.assertEqual(m["recovered_with_unknown_cause"], 0)
        self.assertEqual(m["repairs"], {"incidents": 0, "affected_deliveries": 0, "by_cause": {}})
        self.assertEqual(m["by_purpose"]["consultation"]["handed_over"], 1)
        self.assertEqual(r["deliveries"][0]["delivery_id"], d1)
        self.assertEqual(r["deliveries"][0]["evidence_problems"], [])
        for removed in (
            "contributing_deliveries", "dispositions", "recovery_causes",
            "usable_rate_of_resolved", "business_tools_per_contributing_delivery",
            "agent_active_s_per_contributing_delivery",
        ):
            self.assertNotIn(removed, m)
        self.assertIsNotNone(closed["notice"])  # no execution evidence in this synthetic env
        rep = self.run_json("report", rid)
        self.assertEqual(rep["view"], "close_snapshot")
        self.assertEqual(rep["definition_version"], "orchestrate/2")
        self.assertEqual(rep["receipt"], r)
        human = self.run_cli("report", rid)
        self.assertEqual(human.returncode, 0)
        self.assertIn("orchestrate/2 round", human.stdout)
        self.assertIn("clean 1", human.stdout)

    def test_handover_idempotent_custom_profile_and_no_draft_registration(self) -> None:
        rid = self.open_round()["round_id"]
        brief = self.make_brief("1-brief.md", profile=None)
        custom = self.dir / "elsewhere" / "release.profile.json"
        custom.parent.mkdir(parents=True)
        custom.write_text(json.dumps(DEFAULT_PROFILE), encoding="utf-8")
        h1 = self.run_json(
            "orchestrate", "handover", "--round", rid, "--session", "s1",
            "--brief", str(brief), "--profile", str(custom), "--key", "h-1",
        )
        self.assertEqual(h1["action"], "registered")
        self.assertTrue(h1["profile_present"])
        h2 = self.run_json(
            "orchestrate", "handover", "--round", rid, "--session", "s1",
            "--brief", str(brief), "--profile", str(custom), "--key", "h-1",
        )
        self.assertEqual(h2["action"], "duplicate_handover_noop")
        self.assertEqual(h2["delivery_id"], h1["delivery_id"])
        h3 = self.run_json(
            "orchestrate", "handover", "--round", rid, "--session", "s1",
            "--brief", str(brief), "--profile", str(custom),
        )
        self.assertEqual(h3["delivery_id"], h1["delivery_id"])
        # A validated draft alone registers nothing; only an explicit handover does.
        self.assertEqual(len(self.run_json("report", rid)["pending_deliveries"]), 1)
        # A missing profile is allowed and reported, not an apply failure.
        brief2 = self.make_brief("2-brief.md", profile=None)
        h4 = self.run_json(
            "orchestrate", "handover", "--round", rid, "--session", "s1", "--brief", str(brief2)
        )
        self.assertFalse(h4["profile_present"])
        # A separately commissioned repair brief is a new delivery with purpose repair.
        brief3 = self.make_brief("3-repair.md")
        h5 = self.run_json(
            "orchestrate", "handover", "--round", rid, "--session", "s1",
            "--brief", str(brief3), "--purpose", "repair",
        )
        self.assertNotEqual(h5["delivery_id"], h1["delivery_id"])
        self.assertEqual(h5["purpose"], "repair")


    def test_generic_close_cannot_manufacture_orchestrate_v2_result(self) -> None:
        rid = self.open_round()["round_id"]
        d = self.handover(rid, self.make_brief("g1-brief.md"))
        p = self.make_bare_file("g1-file")
        self.resolve(d, "--file", str(p), "--route", "owner_file", "--stage", "first", "--save")
        generic = self.run_json("close", "--unit", d, "--outcome", "clean", "--facts", "{}")
        self.assertEqual(generic["receipt"]["schema"], 1)
        self.assertNotIn("definition_version", generic["receipt"])
        closed = self.close_round(rid, outcome="partial", gate_result="not_applicable")
        entry = closed["receipt"]["deliveries"][0]
        self.assertEqual(entry["acquisition_outcome"], "unresolved")
        self.assertEqual(entry["unresolved_reason"], "pending")
        self.assertEqual(closed["receipt"]["measures"]["by_outcome"]["clean"], 0)

    def test_continuation_pending_observation_ids_suspend_and_off(self) -> None:
        opened = self.run_json(
            "orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "none",
            "--locator", str(self.round_dir), "--on",
        )
        rid = opened["round_id"]
        b1 = self.make_brief("1-brief.md")
        d1 = self.handover(rid, b1)
        orig, _ = self.make_reply("1-orig")
        saved = self.resolve(d1, "--file", str(orig), "--stage", "first", "--save")
        self.assertEqual(saved["action"], "saved")
        self.assertIsNotNone(saved["observation_id"])
        self.assertEqual(saved["stage"], "first")
        # saved version is nonterminal: delivery and report stay pending
        live_rep = self.run_json("report", rid)
        self.assertEqual(live_rep["view"], "live")
        self.assertEqual(live_rep["pending_deliveries"][0]["delivery_id"], d1)
        sus = self.run_json("orchestrate", "suspend", "--round", rid, "--session", "s1")
        self.assertEqual(sus["status"], "suspended")
        live_items = [i["unit_id"] for i in self.run_json("open-items")["items"]]
        self.assertIn(rid, live_items)
        self.assertIn(d1, live_items)
        cont = self.run_json("orchestrate", "open", "--session", "s2", "--locator", str(self.round_dir))
        self.assertTrue(cont["enabled"])
        self.assertEqual(cont["reason"], "live_continuation")
        self.assertEqual(cont["round_id"], rid)
        self.assertEqual(cont["action"], "resumed")
        pending = cont["pending_deliveries"]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["delivery_id"], d1)
        self.assertEqual(pending[0]["brief_name"], "1-brief.md")
        self.assertEqual(pending[0]["first_observation_id"], saved["observation_id"])
        self.assertEqual(pending[0]["first_usable_observation_id"], saved["observation_id"])
        self.assertEqual(pending[0]["latest_observation_id"], saved["observation_id"])
        human = self.run_cli("orchestrate", "open", "--session", "s2", "--locator", str(self.round_dir))
        self.assertEqual(human.returncode, 0)
        self.assertIn(d1, human.stdout)
        # explicit --off releases a live enabled continuation
        released = self.run_json(
            "orchestrate", "open", "--session", "s2", "--locator", str(self.round_dir), "--off"
        )
        self.assertFalse(released["enabled"])
        self.assertEqual(released["reason"], "explicit_off")
        self.assertIn("previous_continuation_stopped", released)
        items = self.run_json("open-items")["items"]
        self.assertEqual(items, [])

    def test_save_use_and_first_file_dedupe(self) -> None:
        rid = self.open_round()["round_id"]
        d = self.handover(rid, self.make_brief("1-brief.md"))
        orig, _ = self.make_reply("1-orig", msg_id="m-orig")
        final, _ = self.make_reply(
            "1-final", text="=== begin read ===\nrefined\n=== end read ===\nCOMPLETE\n",
            mode="refinement-diff-applied", checks=None, msg_id="m-final",
            refinement_message_time="2026-12-19T11:00:00Z",
        )
        saved = self.resolve(d, "--file", str(orig), "--stage", "first", "--save")
        self.assertEqual(saved["action"], "saved")
        # reimport of the saved version is a no-op and does not duplicate evidence
        again = self.resolve(d, "--file", str(orig), "--stage", "first", "--save")
        self.assertEqual(again["action"], "duplicate_evidence_noop")
        self.assertEqual(again["observation_id"], saved["observation_id"])
        # final resolve with the saved original as --first-file dedupes against saved evidence
        done = self.resolve(
            d, "--first-file", str(orig), "--file", str(final), "--route", "rebuilt", "--stage", "refinement",
        )
        self.assertEqual(done["acquisition_outcome"], "clean")
        self.assertEqual(done["first_pass"], "clean")
        self.assertEqual(len(done["receipt"]["evidence"]), 2)
        self.assertEqual(done["receipt"]["first_arrival"]["observation_id"], saved["observation_id"])
        # --use selects a saved version without reopening the source
        rid2 = self.open_round(locator=self.dir / "round-2")["round_id"]
        d2 = self.handover(rid2, self.make_brief("2-brief.md"))
        saved2 = self.resolve(d2, "--file", str(orig), "--stage", "first", "--save")
        done2 = self.resolve(d2, "--use", saved2["observation_id"])
        self.assertEqual(done2["acquisition_outcome"], "clean")
        self.assertEqual(done2["observation_id"], saved2["observation_id"])
        self.assertEqual(done2["receipt"]["final_authoritative"]["observation_id"], saved2["observation_id"])
        self.assertEqual(len(done2["receipt"]["evidence"]), 1)


    def test_single_call_versus_saved_evidence_equivalence(self) -> None:
        orig, _ = self.make_reply(
            "eq-orig", mode="capture-only+marker-restored", msg_id="m-eq-orig",
            message_time="2026-12-19T10:00:00Z", extracted_at="2026-12-19T10:00:05Z",
        )
        final, _ = self.make_reply(
            "eq-final", text="=== begin read ===\nfinal\n=== end read ===\nCOMPLETE\n",
            mode="refinement-diff-applied", checks=None, msg_id="m-eq-final",
            message_time="2026-12-19T10:00:00Z", refinement_message_time="2026-12-19T11:00:00Z",
            extracted_at="2026-12-19T11:00:05Z",
        )
        rid1 = self.open_round(locator=self.dir / "eq-1")["round_id"]
        d1 = self.handover(rid1, self.make_brief("eq1-brief.md"))
        single = self.resolve(
            d1, "--first-file", str(orig), "--file", str(final), "--route", "rebuilt",
            "--stage", "refinement",
        )
        rid2 = self.open_round(locator=self.dir / "eq-2")["round_id"]
        d2 = self.handover(rid2, self.make_brief("eq2-brief.md"))
        saved = self.resolve(d2, "--file", str(orig), "--stage", "first", "--save")
        again = self.resolve(d2, "--file", str(orig), "--stage", "first", "--save")
        self.assertEqual(again["observation_id"], saved["observation_id"])
        saved_round = self.resolve(
            d2, "--file", str(final), "--route", "rebuilt", "--stage", "refinement"
        )
        r1 = single["receipt"]
        r2 = saved_round["receipt"]
        for field in ("acquisition_outcome", "usable", "first_pass", "unresolved_reason"):
            self.assertEqual(r1[field], r2[field], field)
        for field in ("first_arrival", "first_usable", "final_authoritative"):
            for sub in ("arrival_at", "extracted_at"):
                self.assertEqual(r1[field][sub], r2[field][sub], (field, sub))
        self.assertEqual(len(r1["incidents"]), len(r2["incidents"]))
        self.assertEqual(
            [(i["phase"], i["causes"], i["source"]) for i in r1["incidents"]],
            [(i["phase"], i["causes"], i["source"]) for i in r2["incidents"]],
        )
        def semantics(receipt):
            return [
                (
                    e["stage"], e["route"], e["acquisition"], e["contract"],
                    e["remediation"], e["repair_causes"], e["repair_source"],
                )
                for e in receipt["evidence"]
            ]
        self.assertEqual(semantics(r1), semantics(r2))
        self.assertEqual(len(r2["evidence"]), 2)

    def test_identical_terminal_retry_returns_receipt_and_conflicts_are_rejected(self) -> None:
        rid = self.open_round()["round_id"]
        d = self.handover(rid, self.make_brief("1-brief.md"))
        reply, receipt = self.make_reply("1-reply")
        first = self.resolve(d, "--file", str(reply), "--stage", "first")
        second = self.resolve(d, "--file", str(reply), "--stage", "first")
        self.assertEqual(second["action"], "duplicate_resolve_noop")
        self.assertEqual(second["receipt"], first["receipt"])
        self.assertFalse(second["wrote"])
        other, _ = self.make_reply(
            "1-other", text="=== begin read ===\nother\n=== end read ===\nCOMPLETE\n", msg_id="m-other"
        )
        for conflict_args in (
            ("--end", "lost"),
            ("--file", str(other), "--stage", "refinement"),
        ):
            res = self.run_fail("orchestrate", "resolve", "--delivery", d, "--session", "s1", *conflict_args)
            self.assertIn("already resolved", res.stderr)
        # same operation key retry after cleanup does not require deleted artifacts
        rid2 = self.open_round(locator=self.dir / "round-2")["round_id"]
        d2 = self.handover(rid2, self.make_brief("2-brief.md"))
        reply2, receipt2 = self.make_reply("2-reply")
        first2 = self.resolve(d2, "--file", str(reply2), "--stage", "first", "--key", "settle-2")
        reply2.unlink()
        receipt2.unlink()
        dup = self.resolve(d2, "--file", str(reply2), "--stage", "first", "--key", "settle-2")
        self.assertEqual(dup["action"], "duplicate_resolve_noop")
        self.assertEqual(dup["receipt"], first2["receipt"])

    def test_no_late_child_writes_and_unresolved_historical_child_projection(self) -> None:
        rid = self.open_round()["round_id"]
        d = self.handover(rid, self.make_brief("1-brief.md"))
        items = self.run_json("open-items")["items"]
        ids = [i["unit_id"] for i in items]
        self.assertIn(rid, ids)
        self.assertIn(d, ids)
        closed = self.close_round(rid, outcome="partial", gate_result="not_applicable")
        self.assertEqual(closed["receipt"]["measures"]["open_deliveries"], 1)
        self.assertEqual(closed["receipt"]["deliveries"][0]["unresolved_reason"], "pending")
        # unresolved child of closed round is historical, not live work
        self.assertEqual(self.run_json("open-items")["items"], [])
        late = self.run_fail(
            "orchestrate", "resolve", "--delivery", d, "--session", "s1",
            "--file", str(self.make_brief("2.md")), "--stage", "first",
        )
        self.assertIn("parent round already closed", late.stderr)
        child_report = self.run_json("report", d)
        self.assertEqual(child_report["view"], "as_of_parent_close")
        self.assertTrue(child_report["as_of_parent_close"])
        self.assertEqual(child_report["delivery"]["acquisition_outcome"], "unresolved")
        self.assertEqual(child_report["delivery"]["unresolved_reason"], "pending")
        human = self.run_cli("report", d)
        self.assertEqual(human.returncode, 0)
        self.assertIn("unresolved at round", human.stdout)
        hist = self.run_cli("history", "--workflow", "orchestrate")
        self.assertIn("orchestrate/2 round", hist.stdout)
        self.assertIn("unresolved 1", hist.stdout)

    def test_minimal_truth_table_outcomes_and_denominators(self) -> None:
        rid = self.open_round()["round_id"]
        deliverables = {}

        # ordinary associated direct profile success -> clean
        d = self.handover(rid, self.make_brief("10-brief.md"))
        p, _ = self.make_reply("10-reply", msg_id="m10")
        deliverables["clean_profile"] = self.resolve(d, "--file", str(p), "--stage", "first")
        # direct established saved file with good profile -> clean
        d = self.handover(rid, self.make_brief("11-brief.md"))
        p = self.make_bare_file("11-saved")
        deliverables["clean_saved"] = self.resolve(
            d, "--file", str(p), "--route", "owner_file", "--stage", "first"
        )
        # bare matching file with unknown acquisition -> unresolved/insufficient
        d = self.handover(rid, self.make_brief("12-brief.md"))
        p = self.make_bare_file("12-bare")
        deliverables["bare"] = self.resolve(d, "--file", str(p), "--stage", "first")
        # known rebuilt usable final without origin -> usable_unknown
        d = self.handover(rid, self.make_brief("13-brief.md"))
        p = self.make_bare_file("13-rebuilt")
        deliverables["rebuilt"] = self.resolve(
            d, "--file", str(p), "--route", "rebuilt", "--stage", "refinement"
        )
        # restored original with good contract -> recovered
        d = self.handover(rid, self.make_brief("14-brief.md"))
        p, _ = self.make_reply("14-restored", mode="capture-only+marker-restored", msg_id="m14")
        deliverables["restored"] = self.resolve(d, "--file", str(p), "--stage", "first")
        # restored output still failing contract -> partial
        d = self.handover(rid, self.make_brief("15-brief.md"))
        p, _ = self.make_reply(
            "15-restored-bad", text="damaged", mode="capture-only+marker-restored", pass_=False, msg_id="m15"
        )
        deliverables["restored_bad"] = self.resolve(d, "--file", str(p), "--stage", "first")
        # known partial capture -> partial
        d = self.handover(rid, self.make_brief("16-brief.md"))
        p, _ = self.make_reply(
            "16-capture", text="damaged", mode="capture-only", pass_=False, msg_id="m16"
        )
        deliverables["capture"] = self.resolve(d, "--file", str(p), "--stage", "first")
        # no selected answer -> unresolved/pending at parent close
        d = self.handover(rid, self.make_brief("17-brief.md"))
        deliverables["pending"] = {"delivery_id": d}
        # explicit terminal failure -> lost
        d = self.handover(rid, self.make_brief("18-brief.md"))
        deliverables["lost"] = self.resolve(d, "--end", "lost")
        # genuine cancellation -> withdrawn
        d = self.handover(rid, self.make_brief("19-brief.md"))
        deliverables["withdrawn"] = self.resolve(d, "--end", "withdrawn")

        self.assertEqual(deliverables["clean_profile"]["receipt"]["usable"], True)
        self.assertEqual(deliverables["clean_saved"]["receipt"]["first_pass"], "clean")
        self.assertEqual(deliverables["bare"]["receipt"]["acquisition_outcome"], "unresolved")
        self.assertIsNone(deliverables["bare"]["receipt"]["usable"])
        self.assertEqual(deliverables["bare"]["receipt"]["unresolved_reason"], "insufficient_evidence")
        self.assertEqual(deliverables["rebuilt"]["receipt"]["acquisition_outcome"], "usable_unknown")
        self.assertEqual(deliverables["rebuilt"]["receipt"]["first_pass"], "unknown")
        self.assertTrue(deliverables["rebuilt"]["receipt"]["usable"])
        self.assertEqual(deliverables["restored"]["receipt"]["acquisition_outcome"], "recovered")
        self.assertEqual(deliverables["restored_bad"]["receipt"]["acquisition_outcome"], "partial")
        self.assertFalse(deliverables["restored_bad"]["receipt"]["usable"])
        self.assertEqual(deliverables["capture"]["receipt"]["acquisition_outcome"], "partial")
        self.assertEqual(deliverables["lost"]["receipt"]["acquisition_outcome"], "lost")
        self.assertFalse(deliverables["lost"]["receipt"]["usable"])
        self.assertEqual(deliverables["withdrawn"]["receipt"]["acquisition_outcome"], "withdrawn")
        self.assertIsNone(deliverables["withdrawn"]["receipt"]["usable"])

        closed = self.close_round(rid, outcome="partial", gate_result="not_applicable")
        m = closed["receipt"]["measures"]
        self.assertEqual(m["handed_over"], 10)
        self.assertEqual(sum(m["by_outcome"].values()), 10)
        self.assertEqual(m["by_outcome"], {
            "clean": 2, "recovered": 1, "usable_unknown": 1, "partial": 2,
            "lost": 1, "unresolved": 2, "withdrawn": 1,
        })
        self.assertEqual(m["usable"], 4)
        self.assertEqual(m["open_deliveries"], 1)
        self.assertEqual(m["repairs"]["incidents"], 2)  # restored good + restored_bad documented marker restorations
        self.assertEqual(m["repairs"]["by_cause"]["marker_restore"]["affected_deliveries"], 2)
        # unresolved includes bare insufficient + pending; usable null vs false preserved
        index = {e["delivery_id"]: e for e in closed["receipt"]["deliveries"]}
        self.assertEqual(index[deliverables["bare"]["delivery_id"]]["unresolved_reason"], "insufficient_evidence")
        self.assertEqual(index[deliverables["pending"]["delivery_id"]]["unresolved_reason"], "pending")

    def test_version_references_and_first_pass_cases(self) -> None:
        rid = self.open_round()["round_id"]

        # clean original then voluntary refinement
        d = self.handover(rid, self.make_brief("20-brief.md"))
        orig, _ = self.make_reply("20-orig", msg_id="m20o", message_time="2026-12-19T10:00:00Z")
        refined, _ = self.make_reply(
            "20-ref", text="=== begin read ===\nrefined\n=== end read ===\nCOMPLETE\n",
            mode="refinement-diff-applied", checks=None, msg_id="m20r",
            message_time="2026-12-19T10:00:00Z", refinement_message_time="2026-12-19T11:00:00Z",
            extracted_at="2026-12-19T11:00:05Z",
        )
        r = self.resolve(
            d, "--first-file", str(orig), "--file", str(refined), "--route", "rebuilt", "--stage", "refinement",
        )
        rec = r["receipt"]
        self.assertEqual(rec["acquisition_outcome"], "clean")
        self.assertEqual(rec["first_pass"], "clean")
        self.assertEqual(rec["first_arrival"]["arrival_at"], "2026-12-19T10:00:00Z")
        self.assertEqual(rec["first_usable"]["arrival_at"], "2026-12-19T10:00:00Z")
        self.assertEqual(rec["final_authoritative"]["arrival_at"], "2026-12-19T11:00:00Z")
        self.assertEqual(rec["final_authoritative"]["extracted_at"], "2026-12-19T11:00:05Z")
        self.assertNotEqual(
            rec["first_usable"]["observation_id"], rec["final_authoritative"]["observation_id"]
        )

        # clean original then later damaged/repaired refinement
        d = self.handover(rid, self.make_brief("21-brief.md"))
        orig, _ = self.make_reply("21-orig", msg_id="m21o")
        refined, _ = self.make_reply(
            "21-ref", text="=== begin read ===\nrefined\n=== end read ===\nCOMPLETE\n",
            mode="refinement-diff-applied", checks=None, msg_id="m21r",
            extra={"refinement_message_time": "2026-12-19T12:00:00Z"},
        )
        r = self.resolve(
            d, "--first-file", str(orig), "--file", str(refined), "--route", "rebuilt",
            "--stage", "refinement", "--repair", "marker_restore",
        )
        rec = r["receipt"]
        self.assertEqual(rec["acquisition_outcome"], "clean")
        self.assertEqual(rec["first_pass"], "clean")
        self.assertEqual(len(rec["incidents"]), 1)
        self.assertEqual(rec["incidents"][0]["phase"], "refinement")
        self.assertEqual(rec["incidents"][0]["causes"], ["marker_restore"])
        self.assertEqual(rec["incidents"][0]["source"], "workflow")

        # damaged original then necessary usable replacement
        d = self.handover(rid, self.make_brief("22-brief.md"))
        cap, _ = self.make_reply("22-cap", text="damaged", mode="capture-only", pass_=False, msg_id="m22c")
        self.resolve(d, "--file", str(cap), "--stage", "first", "--save")
        repl = self.make_bare_file("22-repl")
        r = self.resolve(d, "--file", str(repl), "--route", "owner_file", "--stage", "retry")
        rec = r["receipt"]
        self.assertEqual(rec["acquisition_outcome"], "recovered")
        self.assertEqual(rec["first_pass"], "recovered")
        self.assertEqual(rec["incidents"], [])
        self.assertEqual(rec["first_usable"]["observation_id"], r["observation_id"])

        # original usable then unsuccessful selected replacement
        d = self.handover(rid, self.make_brief("23-brief.md"))
        orig, _ = self.make_reply("23-orig", msg_id="m23o")
        self.resolve(d, "--file", str(orig), "--stage", "first", "--save")
        bad = self.make_reply("23-bad", text="damaged", mode="capture-only", pass_=False, msg_id="m23b")[0]
        r = self.resolve(d, "--file", str(bad), "--stage", "retry")
        rec = r["receipt"]
        self.assertEqual(rec["acquisition_outcome"], "partial")
        self.assertEqual(rec["first_pass"], "clean")
        self.assertEqual(rec["first_usable"]["observation_id"], rec["first_arrival"]["observation_id"])
        self.assertEqual(rec["final_authoritative"]["observation_id"], r["observation_id"])

        # abandoned refinement and fallback via --use
        d = self.handover(rid, self.make_brief("24-brief.md"))
        orig, _ = self.make_reply("24-orig", msg_id="m24o")
        saved = self.resolve(d, "--file", str(orig), "--stage", "first", "--save")
        bad2, _ = self.make_reply("24-bad", text="damaged", mode="capture-only", pass_=False, msg_id="m24b")
        self.resolve(d, "--file", str(bad2), "--stage", "refinement", "--save")
        r = self.resolve(d, "--use", saved["observation_id"])
        rec = r["receipt"]
        self.assertEqual(rec["acquisition_outcome"], "clean")
        self.assertEqual(rec["first_pass"], "clean")
        self.assertEqual(rec["final_authoritative"]["observation_id"], saved["observation_id"])

        # final refinement without surviving original -> no manufactured first-usable clock
        d = self.handover(rid, self.make_brief("25-brief.md"))
        final, _ = self.make_reply(
            "25-final", text="=== begin read ===\nfinal\n=== end read ===\nCOMPLETE\n",
            mode="refinement-diff-applied", checks=None, msg_id="m25f",
            extra={"refinement_message_time": "2026-12-19T13:00:00Z"},
        )
        r = self.resolve(d, "--file", str(final), "--route", "rebuilt", "--stage", "refinement")
        rec = r["receipt"]
        self.assertEqual(rec["acquisition_outcome"], "usable_unknown")
        self.assertEqual(rec["first_pass"], "unknown")
        self.assertIsNone(rec["first_usable"])
        self.assertIsNone(rec["first_arrival"])
        self.assertIsNotNone(rec["final_authoritative"])
        self.assertEqual(rec["final_authoritative"]["arrival_at"], "2026-12-19T13:00:00Z")

        # earlier recovered usable answer then selected nonusable replacement
        d = self.handover(rid, self.make_brief("26-brief.md"))
        cap, _ = self.make_reply("26-cap", text="damaged", mode="capture-only", pass_=False, msg_id="m26c")
        self.resolve(d, "--file", str(cap), "--stage", "first", "--save")
        repl = self.make_bare_file("26-repl")
        self.resolve(d, "--file", str(repl), "--route", "owner_file", "--stage", "retry", "--save")
        bad = self.make_reply("26-bad", text="damaged", mode="capture-only", pass_=False, msg_id="m26b")[0]
        r = self.resolve(d, "--file", str(bad), "--stage", "retry")
        rec = r["receipt"]
        self.assertEqual(rec["acquisition_outcome"], "partial")
        self.assertEqual(rec["first_pass"], "recovered")
        self.assertEqual(rec["incidents"], [])
        closed = self.close_round(rid, outcome="partial", gate_result="not_applicable")
        self.assertEqual(closed["receipt"]["measures"]["recovered_with_unknown_cause"], 2)


if __name__ == "__main__":
    unittest.main()
