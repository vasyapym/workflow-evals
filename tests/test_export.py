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


class ExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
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
            self.fail(f"weval {' '.join(args)} failed: {res.stderr}\n{res.stdout}")
        return json.loads(res.stdout)

    def test_export_hunting_and_orchestrate_content_free(self) -> None:
        self.run_json("enable", "hunting")
        self.run_json("enable", "orchestrate")
        artifact = self.dir / "hunting" / "state" / "records" / "2026-12-19-acme-deadbeef.md"
        artifact.parent.mkdir(parents=True)
        artifact.write_text("record artifact")
        ledger = self.dir / "hunting" / "state" / "claims-log.md"
        ledger.write_text(
            "# Claims log\n"
            "Acme | vacancy 1 | 2026-12-19 | PHP | — | artifact:state/records/2026-12-19-acme-deadbeef.md#letter "
            "| 220000 | — | нет | нет | нет | нет | letter | [active] sent; "
            "artifact:state/records/2026-12-19-acme-deadbeef.md#details\n"
        )
        run = self.run_json("hunting", "open", "--session", "s1", "--purpose", "apply")["run_id"]
        cycle = self.run_json("hunting", "target", "--run", run, "--session", "s1", "--reference", "secret-ref")["cycle_id"]
        self.run_json(
            "hunting", "result", "--cycle", cycle, "--session", "s1",
            "--selection", "proceed", "--execution", "submitted_confirmed",
            "--confirmation-basis", "observed_submission_confirmation",
            "--record-artifact", "artifact:state/records/2026-12-19-acme-deadbeef.md#details", "--sync", "ok",
        )
        self.run_json("hunting", "close", "--run", run, "--session", "s1", "--outcome", "completed")

        round_dir = self.dir / "round"
        (round_dir / "replies").mkdir(parents=True)
        brief = round_dir / "1-brief.md"
        brief.write_text("top secret brief")
        d = self.run_json(
            "orchestrate", "open", "--session", "s1", "--kind", "design", "--gates", "none",
            "--locator", str(round_dir),
        )["round_id"]
        delivery = self.run_json(
            "orchestrate", "handover", "--round", d, "--session", "s1", "--brief", str(brief)
        )["delivery_id"]
        self.run_json(
            "orchestrate", "dispose", "--delivery", delivery, "--session", "s1",
            "--disposition", "used_as_is", "--withdrawn",
        )
        self.run_json(
            "orchestrate", "close", "--round", d, "--session", "s1",
            "--outcome", "delivered", "--gate-result", "not_applicable",
        )

        out = self.dir / "exports"
        res = self.run_json("export", "--workflow", "hunting", "--out", str(out))
        self.assertTrue(res["content_free"])
        self.assertEqual(res["roots_exported"], 1)
        data = json.loads(Path(res["json"]).read_text())
        self.assertEqual(data["workflow"], "hunting")
        self.assertTrue(data["content_free"])
        self.assertEqual(len(data["units"]), 1)
        self.assertEqual(data["units"][0]["receipt"]["unit_id"], run)
        self.assertEqual(len(data["units"][0]["children"]), 1)
        self.assertEqual(data["units"][0]["children"][0]["unit_id"], cycle)
        md = Path(res["markdown"]).read_text()
        self.assertIn(run, md)
        self.assertIn("submitted_confirmed", md)
        self.assertNotIn("secret-ref", md)
        self.assertNotIn("top secret brief", md)

        res2 = self.run_json("export", "--workflow", "orchestrate", "--out", str(out))
        data2 = json.loads(Path(res2["json"]).read_text())
        self.assertEqual(len(data2["units"]), 1)
        self.assertEqual(data2["units"][0]["receipt"]["unit_id"], d)
        self.assertEqual(len(data2["units"][0]["children"]), 1)
        md2 = Path(res2["markdown"]).read_text()
        self.assertIn("used_as_is", md2)
        self.assertNotIn("top secret brief", md2)
        # root content-free guarantee: no observation text/content fields
        self.assertNotIn("letter", json.dumps(data2).lower())
        # window filter excludes future/old roots
        empty = self.run_json("export", "--workflow", "hunting", "--out", str(out / "empty"), "--until", "2000-01-01T00:00:00Z")
        self.assertEqual(empty["roots_exported"], 0)
        self.assertEqual(json.loads(Path(empty["json"]).read_text())["units"], [])


if __name__ == "__main__":
    unittest.main()
