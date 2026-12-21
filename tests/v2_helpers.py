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
DEFAULT_PROFILE = {
    "required_lines": ["=== begin read ===", "=== end read ==="],
    "terminal_line": "COMPLETE",
    "version": 1,
}


class V2Base(unittest.TestCase):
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

    def run_fail(self, *args: str) -> subprocess.CompletedProcess:
        res = self.run_cli("--json", *args)
        self.assertNotEqual(res.returncode, 0, res.stdout)
        return res

    def enable(self, workflow: str = "orchestrate") -> None:
        self.run_json("enable", workflow)

    def open_round(
        self,
        *,
        locator: str | Path | None = None,
        kind: str = "design",
        gates: str = "none",
        session: str = "s1",
        extra: tuple[str, ...] = (),
    ) -> dict:
        self.enable()
        return self.run_json(
            "orchestrate",
            "open",
            "--session",
            session,
            "--kind",
            kind,
            "--gates",
            gates,
            "--locator",
            str(locator or self.round_dir),
            *extra,
        )

    def make_brief(self, name: str, *, profile: dict | None = DEFAULT_PROFILE, profile_path: Path | None = None) -> Path:
        brief = self.round_dir / name
        brief.write_text("brief", encoding="utf-8")
        target = profile_path or (self.round_dir / "replies" / (name + ".profile.json"))
        if profile is not None:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(profile), encoding="utf-8")
        return brief

    def handover(
        self,
        rid: str,
        brief: Path,
        *,
        purpose: str | None = None,
        profile: Path | None = None,
        key: str | None = None,
        session: str = "s1",
    ) -> str:
        args = [
            "orchestrate",
            "handover",
            "--round",
            rid,
            "--session",
            session,
            "--brief",
            str(brief),
        ]
        if purpose:
            args += ["--purpose", purpose]
        if profile:
            args += ["--profile", str(profile)]
        if key:
            args += ["--key", key]
        return self.run_json(*args)["delivery_id"]

    def checks_for(self, text: str = VALID, *, pass_: bool = True, profile: dict | None = None) -> dict:
        prof = profile or DEFAULT_PROFILE
        lines = text.split("\n")
        req = [
            {"index": i, "matches": 1 if line in lines and pass_ else 0, "pass": bool(pass_)}
            for i, line in enumerate(prof.get("required_lines", []))
        ]
        out = {
            "required_lines": req,
            "terminal_line": {"pass": bool(pass_)},
        }
        if prof.get("forbidden_lines"):
            out["forbidden_lines"] = [
                {"index": i, "matches": 0 if pass_ else 1, "pass": bool(pass_)}
                for i in range(len(prof["forbidden_lines"]))
            ]
        if prof.get("line_counts"):
            out["line_counts"] = [
                {"index": i, "matches": item.get("exact"), "pass": bool(pass_)}
                for i, item in enumerate(prof["line_counts"])
            ]
        return out

    def make_reply(
        self,
        stem: str,
        *,
        text: str = VALID,
        mode: str | None = "profile",
        checks: object = "auto",
        pass_: bool = True,
        sha: bool = True,
        receipt: bool = True,
        receipt_path: Path | None = None,
        msg_id: str | None = None,
        message_time: str = "2026-12-19T10:00:00Z",
        extracted_at: str = "2026-12-19T10:00:05Z",
        refinement_message_time: str | None = None,
        original_capture_message_time: str | None = None,
        extra: dict | None = None,
        profile: dict | None = None,
    ) -> tuple[Path, Path | None]:
        self._n += 1
        reply = self.round_dir / "replies" / (stem + ".md")
        reply.parent.mkdir(parents=True, exist_ok=True)
        reply.write_text(text, encoding="utf-8")
        if not receipt:
            return reply, None
        obj: dict = {
            "schema": 1,
            "message_id": msg_id or f"msg_{self._n}",
            "message_time": message_time,
            "extracted_at": extracted_at,
        }
        if mode is not None:
            obj["mode"] = mode
        if refinement_message_time is not None:
            obj["refinement_message_time"] = refinement_message_time
        if original_capture_message_time is not None:
            obj["original_capture_message_time"] = original_capture_message_time
        if sha:
            obj["sha256"] = hashlib.sha256(reply.read_bytes()).hexdigest()
            obj["byte_length"] = reply.stat().st_size
        if checks == "auto":
            obj["checks"] = self.checks_for(text, pass_=pass_, profile=profile)
        elif checks is not None:
            obj["checks"] = checks
        if extra:
            obj.update(extra)
        target = receipt_path or Path(str(reply) + ".source.json")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(obj), encoding="utf-8")
        return reply, target

    def make_bare_file(self, stem: str, text: str = VALID) -> Path:
        path = self.round_dir / "replies" / (stem + ".md")
        path.write_text(text, encoding="utf-8")
        return path

    def resolve(self, delivery: str, *args: str, session: str = "s1") -> dict:
        return self.run_json(
            "orchestrate", "resolve", "--delivery", delivery, "--session", session, *args
        )

    def close_round(
        self,
        rid: str,
        *,
        outcome: str = "delivered",
        gate_result: str | None = None,
        session: str = "s1",
        extra: tuple[str, ...] = (),
    ) -> dict:
        args = [
            "orchestrate",
            "close",
            "--round",
            rid,
            "--session",
            session,
            "--outcome",
            outcome,
        ]
        if gate_result is not None:
            args += ["--gate-result", gate_result]
        args += list(extra)
        return self.run_json(*args)
