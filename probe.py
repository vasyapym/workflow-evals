#!/usr/bin/env python3
"""Narrow probe for the opencode execution seam (task 1).

Reads opencode's SQLite database read-only, anchors a slice to the tool-call
parts containing caller-supplied unique markers, and reports bounded tool
counts and elapsed/active intervals. It never persists message or tool content.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path
from urllib.parse import quote

DEFAULT_DB = "~/.local/share/opencode/opencode.db"
SCHEMA_VERSION = 1


def db_path(value: str) -> Path:
    return Path(value).expanduser().resolve()


def connect_ro(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise SystemExit(f"probe: database not found: {path}")
    uri = f"file:{quote(str(path))}?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=5.0)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only = ON")
    con.execute("PRAGMA busy_timeout = 5000")
    return con


def require_schema(con: sqlite3.Connection) -> None:
    tables = {
        r[0]
        for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name IN ('session_v2','session_message','session_part')"
        )
    }
    missing = {"session_v2", "session_message", "session_part"} - tables
    if missing:
        raise SystemExit(f"probe: unsupported opencode database; missing tables: {sorted(missing)}")


def find_anchor(con: sqlite3.Connection, session_id: str, marker: str) -> dict:
    """Find the unique tool part whose shell command contains the exact marker."""
    if not marker:
        raise SystemExit("probe: marker must not be empty")
    rows = con.execute(
        """
        SELECT message_id, session_id, ordinal, call_id, time_created, time_updated,
               json_extract(data, '$.name') AS tool_name,
               json_extract(data, '$.state.status') AS status,
               json_extract(data, '$.time.created') AS part_created,
               json_extract(data, '$.time.ran') AS ran_ms,
               json_extract(data, '$.time.completed') AS completed_ms
        FROM session_part
        WHERE session_id = ? AND type = 'tool'
          AND json_extract(data, '$.state.input.command') IS NOT NULL
          AND instr(json_extract(data, '$.state.input.command'), ?) > 0
        """,
        (session_id, marker),
    ).fetchall()
    if len(rows) != 1:
        raise SystemExit(
            f"probe: expected exactly 1 tool part for marker in session {session_id}, found {len(rows)}"
        )
    row = rows[0]
    if row["ran_ms"] is None:
        raise SystemExit("probe: anchor tool part has no execution-start time (time.ran)")
    return {
        "message_id": row["message_id"],
        "ordinal": row["ordinal"],
        "call_id": row["call_id"],
        "tool_name": row["tool_name"],
        "status": row["status"],
        "part_created_ms": row["part_created"],
        "ran_ms": row["ran_ms"],
        "completed_ms": row["completed_ms"],
        "key": tool_key(row["call_id"], row["message_id"], row["ordinal"]),
        "source": "exact marker substring in session_part.state.input.command",
    }


def find_running_anchor(con: sqlite3.Connection, session_id: str, phrase: str) -> dict:
    """Find the unique currently running shell tool part whose command contains phrase."""
    if not phrase:
        raise SystemExit("probe: phrase must not be empty")
    rows = con.execute(
        """
        SELECT message_id, session_id, ordinal, call_id, time_created, time_updated,
               json_extract(data, '$.name') AS tool_name,
               json_extract(data, '$.state.status') AS status,
               json_extract(data, '$.time.created') AS part_created,
               json_extract(data, '$.time.ran') AS ran_ms,
               json_extract(data, '$.time.completed') AS completed_ms
        FROM session_part
        WHERE session_id = ? AND type = 'tool'
          AND json_extract(data, '$.state.status') = 'running'
          AND instr(coalesce(json_extract(data, '$.state.input.command'), ''), ?) > 0
        """,
        (session_id, phrase),
    ).fetchall()
    if len(rows) != 1:
        raise SystemExit(
            f"probe: expected exactly 1 running tool part matching phrase in session {session_id}, found {len(rows)}"
        )
    row = rows[0]
    if row["ran_ms"] is None:
        raise SystemExit("probe: running anchor tool part has no execution-start time (time.ran)")
    return {
        "message_id": row["message_id"],
        "ordinal": row["ordinal"],
        "call_id": row["call_id"],
        "tool_name": row["tool_name"],
        "status": row["status"],
        "part_created_ms": row["part_created"],
        "ran_ms": row["ran_ms"],
        "completed_ms": row["completed_ms"],
        "key": tool_key(row["call_id"], row["message_id"], row["ordinal"]),
        "source": "unique running tool part matching phrase in state.input.command",
    }


def tool_key(call_id: str | None, message_id: str, ordinal: int) -> str:
    if call_id:
        return f"call:{call_id}"
    return f"row:{message_id}:{ordinal}"


def load_tool_rows(con: sqlite3.Connection, session_id: str, with_command: bool = False) -> list[dict]:
    command_sql = (
        ", json_extract(data, '$.state.input.command') AS command_text, "
        "json_extract(data, '$.state.input') AS input_json"
        if with_command
        else ""
    )
    rows = con.execute(
        f"""
        SELECT message_id, ordinal, call_id, time_created,
               json_extract(data, '$.name') AS tool_name,
               json_extract(data, '$.state.status') AS status,
               json_extract(data, '$.time.created') AS part_created,
               json_extract(data, '$.time.ran') AS ran_ms,
               json_extract(data, '$.time.completed') AS completed_ms
               {command_sql}
        FROM session_part
        WHERE session_id = ? AND type = 'tool'
        ORDER BY time_created, message_id, ordinal
        """,
        (session_id,),
    ).fetchall()
    out = []
    for r in rows:
        item = {
            "message_id": r["message_id"],
            "ordinal": r["ordinal"],
            "call_id": r["call_id"],
            "key": tool_key(r["call_id"], r["message_id"], r["ordinal"]),
            "tool_name": r["tool_name"],
            "status": r["status"],
            "row_created_ms": r["time_created"],
            "part_created_ms": r["part_created"],
            "ran_ms": r["ran_ms"],
            "completed_ms": r["completed_ms"],
        }
        if with_command:
            item["command_text"] = r["command_text"] or ""
            item["input_json"] = r["input_json"] or ""
        out.append(item)
    return out


def dedupe_tools(rows: list[dict]) -> list[dict]:
    """Count one logical tool call per key; repeated source rows are updates."""
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row["key"], []).append(row)
    out = []
    status_rank = {"completed": 0, "error": 1, "running": 2, "streaming": 3}
    for key, group in grouped.items():
        starts = [r["ran_ms"] for r in group if r["ran_ms"] is not None]
        completions = [r["completed_ms"] for r in group if r["completed_ms"] is not None]
        group_sorted = sorted(group, key=lambda r: status_rank.get(r["status"], 9))
        first = group_sorted[0]
        item = {
            "key": key,
            "call_id": first["call_id"],
            "message_id": first["message_id"],
            "ordinal": first["ordinal"],
            "tool_name": first["tool_name"],
            "status": first["status"],
            "row_created_ms": min(r["row_created_ms"] for r in group),
            "part_created_ms": first["part_created_ms"],
            "ran_ms": min(starts) if starts else None,
            "completed_ms": max(completions) if completions else None,
            "source_rows": len(group),
        }
        if "command_text" in first:
            item["command_text"] = first.get("command_text", "")
            item["input_json"] = first.get("input_json", "")
        out.append(item)
    out.sort(key=lambda r: (r["ran_ms"] is None, r["ran_ms"] or 0, r["row_created_ms"], r["key"]))
    return out


def union_ms(intervals: list[tuple[int, int]]) -> int:
    if not intervals:
        return 0
    spans = sorted((max(0, s), e) for s, e in intervals if e > s)
    total = 0
    cur_s, cur_e = spans[0]
    for s, e in spans[1:]:
        if s <= cur_e:
            if e > cur_e:
                cur_e = e
        else:
            total += cur_e - cur_s
            cur_s, cur_e = s, e
    total += cur_e - cur_s
    return total


ADAPTER_COLLECTOR_RE = re.compile(
    r"(?:^|[;&|]\s*)(?:[^\s'\"]*/)?(?:python3?\s+)?"
    r"(?:--json\s+)?[^\s'\"]*weval\s+(?:--json\s+)?(?:hunting|orchestrate)\s+"
    r"(?:open|target|result|suspend|close|handover|resolve)\b"
)
ADAPTER_SHEET_RE = re.compile(r"workflow-evals[/\\]+docs[/\\]+adapters[/\\]+(?:hunting|orchestrate)\.md\b")
ADAPTER_READ_CMD_RE = re.compile(
    r"^\s*(?:cat|head|tail|sed|less|more|nl|rg|grep)\s+[^;&|]*workflow-evals[/\\]+docs[/\\]+adapters[/\\]+(?:hunting|orchestrate)\.md\b"
)


def is_collector_command(command: str, phrases: tuple[str, ...]) -> bool:
    if phrases == ("weval",):
        return bool(ADAPTER_COLLECTOR_RE.search(command or ""))
    return any(phrase in (command or "") for phrase in phrases)


def is_adapter_setup_read(tool: dict) -> bool:
    tool_name = str(tool.get("tool_name") or "").lower()
    command = tool.get("command_text", "") or ""
    if tool_name in ("shell", "bash", "execute"):
        return bool(ADAPTER_READ_CMD_RE.match(command))
    input_json = tool.get("input_json", "") or ""
    return tool_name in ("read", "read_file", "view", "open") and bool(ADAPTER_SHEET_RE.search(input_json))


def compute_slice(
    con: sqlite3.Connection,
    state: dict,
    close_anchor: dict,
    collector_phrases: tuple[str, ...] = (),
) -> dict:
    session_id = state["session_id"]
    left = state["left_ms"]
    right = close_anchor["ran_ms"]
    if right < left:
        raise SystemExit("probe: close anchor precedes open anchor")

    tools = dedupe_tools(load_tool_rows(con, session_id, with_command=bool(collector_phrases)))
    collector_keys = {state["open_anchor"]["key"], close_anchor["key"]}
    if collector_phrases:
        for t in tools:
            command = t.get("command_text", "")
            if is_collector_command(command, collector_phrases) or is_adapter_setup_read(t):
                collector_keys.add(t["key"])

    in_slice = [t for t in tools if t["ran_ms"] is not None and left <= t["ran_ms"] < right]
    business = [t for t in in_slice if t["key"] not in collector_keys]
    measurement = [t for t in in_slice if t["key"] in collector_keys]

    status_counts: dict[str, int] = {}
    for t in business:
        status_counts[t["status"]] = status_counts.get(t["status"], 0) + 1

    # Started tools count as executed logical calls; failed calls without an
    # execution start stay separate rather than being promoted to executed.
    executed_statuses = {"completed", "error", "running"}
    executed_business = [t for t in business if t["status"] in executed_statuses]
    unknown_status = [t for t in business if t["status"] not in executed_statuses]

    unstarted = [
        t
        for t in tools
        if t["ran_ms"] is None and left <= (t["part_created_ms"] or t["row_created_ms"]) < right
    ]
    attempted_error_no_run = [t for t in unstarted if t["status"] == "error"]
    streaming_unstarted = [t for t in unstarted if t["status"] == "streaming"]

    # Assistant execution intervals from message metadata, clipped to the slice.
    msg_rows = con.execute(
        """
        SELECT id, time_created,
               json_extract(data, '$.time.created') AS data_created,
               json_extract(data, '$.time.completed') AS completed
        FROM session_message
        WHERE session_id = ? AND type = 'assistant'
        """,
        (session_id,),
    ).fetchall()
    assistant_intervals: list[tuple[int, int]] = []
    provisional_assistant: list[dict] = []
    unresolved_assistant_intervals: list[dict] = []
    for r in msg_rows:
        start = r["data_created"] or r["time_created"]
        end = r["completed"]
        if start is None or start >= right or (end is not None and end <= left):
            continue
        if end is None:
            is_close_turn = r["id"] == close_anchor["message_id"]
            if is_close_turn:
                provisional_assistant.append({"message_id": r["id"], "clipped_to_right": True})
                end = right
            else:
                if start >= left:
                    unresolved_assistant_intervals.append(
                        {"message_id": r["id"], "status": "missing_completion"}
                    )
                continue
        s, e = max(start, left), min(end, right)
        if e > s:
            assistant_intervals.append((s, e))

    # Tool intervals: bounded executed starts/completions, clipped to the slice.
    tool_intervals: list[tuple[int, int]] = []
    provisional_tools: list[dict] = []
    unresolved_tool_intervals: list[dict] = []
    close_turn_message = close_anchor["message_id"]
    anchor_keys = {state["open_anchor"]["key"], close_anchor["key"]}
    for t in tools:
        ran = t["ran_ms"]
        if ran is None or ran >= right:
            continue
        comp = t["completed_ms"]
        if comp is None:
            if ran < left:
                # Historical incomplete/stale row from before this slice.
                continue
            if t["status"] == "running":
                if t["key"] in anchor_keys:
                    continue
                if t["message_id"] == close_turn_message:
                    provisional_tools.append({"key": t["key"], "status": t["status"], "clipped_to_right": True})
                    comp = right
                else:
                    # Stale running row outside the established close turn.
                    continue
            elif t["key"] in anchor_keys:
                continue
            else:
                unresolved_tool_intervals.append({"key": t["key"], "status": t["status"]})
                continue
        if comp <= left:
            continue
        s, e = max(ran, left), min(comp, right)
        if e > s:
            tool_intervals.append((s, e))

    active_ms = union_ms(assistant_intervals + tool_intervals)
    provisional = bool(provisional_assistant or provisional_tools)
    coverage = "partial" if (provisional or unresolved_tool_intervals or unresolved_assistant_intervals) else "exact_scoped"

    return {
        "event": "close",
        "session_id": session_id,
        "left_ms": left,
        "right_ms": right,
        "elapsed_ms": right - left,
        "elapsed_s": round((right - left) / 1000.0, 3),
        "anchor_method": "exact marker substring in session_part.state.input.command; boundaries at tool time.ran",
        "anchors": {
            "open": {k: state["open_anchor"][k] for k in ("message_id", "ordinal", "call_id", "status", "ran_ms")},
            "close": {k: close_anchor[k] for k in ("message_id", "ordinal", "call_id", "status", "ran_ms")},
        },
        "slice_source": {
            "open": state["open_anchor"]["key"],
            "close": close_anchor["key"],
        },
        "business_tools": len(executed_business),
        "business_tool_statuses": status_counts,
        "business_tools_with_unknown_status": len(unknown_status),
        "measurement_calls_in_slice": len(measurement),
        "attempted_error_no_run": len(attempted_error_no_run),
        "streaming_unstarted": len(streaming_unstarted),
        "assistant_intervals": len(assistant_intervals),
        "tool_intervals": len(tool_intervals),
        "agent_active_ms": active_ms,
        "agent_active_s": round(active_ms / 1000.0, 3),
        "coverage": {
            "anchors": "exact_scoped",
            "intervals": coverage,
            "provisional": provisional,
            "exclusion": "narrow collector commands and adapter-sheet setup reads",
            "assistant_in_progress_clipped": provisional_assistant,
            "running_tools_clipped": provisional_tools,
            "unresolved_tool_intervals": unresolved_tool_intervals,
            "unresolved_assistant_intervals": unresolved_assistant_intervals,
        },
        "notes": [
            "Tool intervals and assistant intervals are unioned, never summed.",
            "Coverage excludes recognized weval collector boundary commands and identifiable adapter-sheet setup reads from business_tools; other measurement overhead is not excluded.",
            *(
                ["The enclosing assistant message is still streaming at close; its interval is clipped to the close boundary."]
                if provisional_assistant
                else []
            ),
        ],
    }


def find_anchor_by_key(con: sqlite3.Connection, session_id: str, key: str | None) -> dict | None:
    """Recover one tool-part anchor row by its stable tool key."""
    if not key:
        return None
    if key.startswith("call:"):
        call_id = key[len("call:"):]
        row = con.execute(
            """
            SELECT message_id, ordinal, call_id,
                   json_extract(data, '$.state.status') AS status,
                   json_extract(data, '$.time.created') AS part_created,
                   json_extract(data, '$.time.ran') AS ran_ms,
                   json_extract(data, '$.time.completed') AS completed_ms
            FROM session_part
            WHERE session_id = ? AND type = 'tool' AND call_id = ?
            ORDER BY ordinal LIMIT 1
            """,
            (session_id, call_id),
        ).fetchone()
    elif key.startswith("row:"):
        parts = key.split(":", 2)
        if len(parts) != 3:
            return None
        try:
            ordinal = int(parts[2])
        except ValueError:
            return None
        row = con.execute(
            """
            SELECT message_id, ordinal, call_id,
                   json_extract(data, '$.state.status') AS status,
                   json_extract(data, '$.time.created') AS part_created,
                   json_extract(data, '$.time.ran') AS ran_ms,
                   json_extract(data, '$.time.completed') AS completed_ms
            FROM session_part
            WHERE session_id = ? AND type = 'tool' AND message_id = ? AND ordinal = ?
            """,
            (session_id, parts[1], ordinal),
        ).fetchone()
    else:
        return None
    if row is None:
        return None
    return {
        "message_id": row["message_id"],
        "ordinal": row["ordinal"],
        "call_id": row["call_id"],
        "tool_name": "shell",
        "status": row["status"],
        "part_created_ms": row["part_created"],
        "ran_ms": row["ran_ms"],
        "completed_ms": row["completed_ms"],
        "key": key,
        "source": "stored slice source key",
    }


def reread_stored_slice(
    con: sqlite3.Connection,
    summary: dict,
    left_ms: int,
    right_ms: int,
    collector_phrases: tuple[str, ...] = ("weval",),
) -> dict:
    """Re-read a stored half-open slice from the current source snapshot.

    Accepted only when both original boundary source rows are still present at
    the same execution-start times; otherwise the caller treats the refresh as
    unavailable rather than returning a smaller envelope.
    """
    session_id = summary.get("session_id")
    if not session_id:
        raise SystemExit("probe: stored slice summary lacks session_id")
    anchors = summary.get("anchors") or {}
    sources = summary.get("slice_source") or {}
    open_src = anchors.get("open") or {}
    close_src = anchors.get("close") or {}
    open_key = sources.get("open") or (
        tool_key(open_src.get("call_id"), open_src["message_id"], open_src["ordinal"]) if open_src.get("message_id") else None
    )
    close_key = sources.get("close") or (
        tool_key(close_src.get("call_id"), close_src["message_id"], close_src["ordinal"]) if close_src.get("message_id") else None
    )
    open_row = find_anchor_by_key(con, session_id, open_key)
    close_row = find_anchor_by_key(con, session_id, close_key)
    if not open_row or open_row.get("ran_ms") != left_ms:
        raise SystemExit("probe: original open boundary is not corroborated by the source snapshot")
    if not close_row or close_row.get("ran_ms") != right_ms:
        raise SystemExit("probe: original close boundary is not corroborated by the source snapshot")
    state = {"session_id": session_id, "left_ms": left_ms, "open_anchor": open_row}
    return compute_slice(con, state, close_row, collector_phrases=collector_phrases)


def write_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def cmd_open(args: argparse.Namespace) -> dict:
    path = db_path(args.db)
    con = connect_ro(path)
    try:
        require_schema(con)
        anchor = find_anchor(con, args.session, args.marker)
    finally:
        con.close()
    state_path = Path(args.state).expanduser().resolve()
    state = {
        "schema": SCHEMA_VERSION,
        "db": str(path),
        "session_id": args.session,
        "open_marker": args.marker,
        "open_anchor": anchor,
        "left_ms": anchor["ran_ms"],
    }
    write_state(state_path, state)
    return {
        "event": "open",
        "state_file": str(state_path),
        "session_id": args.session,
        "left_ms": anchor["ran_ms"],
        "anchor": anchor,
    }


def cmd_close(args: argparse.Namespace) -> dict:
    state_path = Path(args.state).expanduser().resolve()
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"probe: cannot read state file {state_path}: {exc}")
    path = db_path(args.db or state["db"])
    con = connect_ro(path)
    try:
        require_schema(con)
        anchor = find_anchor(con, state["session_id"], args.marker)
        report = compute_slice(con, state, anchor)
    finally:
        con.close()
    if args.out:
        out_path = Path(args.out).expanduser().resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    op = sub.add_parser("open", help="record the left boundary from the current running tool invocation")
    op.add_argument("--session", required=True, help="receiving opencode session id")
    op.add_argument("--marker", required=True, help="unique opaque marker present in this shell command")
    op.add_argument("--state", required=True, help="local state file for this slice")
    op.add_argument("--db", default=DEFAULT_DB, help="opencode SQLite database path")
    op.set_defaults(func=cmd_open)

    cl = sub.add_parser("close", help="record the right boundary, compute and print the bounded slice")
    cl.add_argument("--marker", required=True, help="unique opaque marker present in this shell command")
    cl.add_argument("--state", required=True, help="state file written by open")
    cl.add_argument("--db", default=None, help="override opencode SQLite database path")
    cl.add_argument("--out", default=None, help="optional JSON report path")
    cl.set_defaults(func=cmd_close)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result = args.func(args)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
