# Execution seam findings

Date: 2026-12-19 (UTC snapshot 10:24). Source: read-only `~/.local/share/opencode/opencode.db` (SQLite WAL, `mode=ro` + `PRAGMA query_only=ON`). No message or tool content is stored by the probe.

## Verdict

The installed opencode runtime **can** supply trustworthy scoped direct effort facts without a plugin or runtime hook, using the existing SQLite database and a caller-supplied unique marker in the collector's shell command. Exact anchoring worked live; the close boundary is necessarily provisional because the enclosing assistant message is still streaming when the collector runs.

## Verified facts

- **Schema/counts at snapshot:** `session_v2` 412 rows, `session_message` 31,204, `session_part` 55,156; `session_part.type` = tool/reasoning/text; tool rows 27,601 with statuses completed 27,193, error 406, running 1, streaming 1. Counts drift while sessions run.
- **Timestamps:** integer epoch milliseconds (13-digit, UTC; the latest session `time_created` mapped to `2026-12-19T10:20:32Z`). Tool `json_extract(data,'$.time.created')` equals the part `time_created` column for all tool rows; `time.ran` is execution start and `time.completed` is completion. Boundaries use `time.ran`.
- **`executed` is unusable:** `json_extract(data,'$.executed')` is 0/false on all 27,601 tool rows, including completed ones. Use `state.status` instead.
- **Execution semantics:** completed rows have `time.ran <= time.completed`; error rows with `time.ran` present are executed errors; 45 error rows have no `time.ran` (attempted without execution evidence; kept separate as `attempted_error_no_run`, not counted as executed); running/streaming rows may have no completion yet. The probe counts completed, error-with-ran and running-with-ran as executed logical calls; error-without-ran, streaming and unknown statuses stay separate.
- **Call identity:** `(session_id, call_id)` is clean at snapshot — 27,601 tool rows, 27,601 distinct non-empty `call_id`s, zero duplicates. Row key `(session_id, message_id, ordinal)` is the fallback. Repeated source rows with one key are deduplicated to one logical call.
- **Assistant intervals:** `session_message.data.time.created` / `time.completed` exist; incomplete/in-progress assistant messages have no `completed` (2 at snapshot). They are clipped to the closing boundary and flagged provisional. `time_created`/`time_updated`/`time_busy`/`time_idle` are not used as active-span boundaries.
- **Exact boundary anchoring:** while a shell tool invocation runs, its `session_part` row is already present in the DB with `type='tool'`, `state.status='running'`, `state.input.command` holding the literal command text, and `time.ran` set (completion still null). A unique marker passed literally in the collector's command is found by an exact `instr(state.input.command, marker) > 0` predicate; the probe requires exactly one match and fails closed on zero/ambiguity. It returns identifiers/timings only, never the command body. Non-shell tools have no `state.input.command`, so this marker method applies to shell-invoked collectors (which is how the companion is called).
- **Collector overhead:** recognized `weval hunting|orchestrate` boundary commands (including `orchestrate resolve`) and adapter-sheet setup reads are excluded from `business_tools` and reported as `measurement_calls_in_slice`; the opening boundary call is inside the half-open slice as measurement, while the closing boundary starts at the right boundary and is outside it. The closing interval is still part of observed active span (the collector itself takes real time); only tool counts are separated.
- **Time readings:** `elapsed_ms` = right − left; `agent_active_ms` = set union of clipped bounded assistant intervals and executed tool intervals, merged across overlaps (never summed durations). Hand/relay waiting is not measured by this probe.

## Live bounded slice

Observed in the live session `ses_d7265cb5cffdrmRpoD9lBCMXQY` (full metadata in `docs/seam-slice.json`):

- open marker `weval-open-20261219-7f3a2c9e1b4d4c0a` → left `time.ran` 1797675857018 (`call_c59401c6c1164c1f9865b7b1`);
- close marker `weval-close-20261219-2d9b6e1f8a3c4705` → right `time.ran` 1797675868422 (`call_f0970d47d2ad404e8fbbe58e`);
- elapsed 11.404 s; observed agent-active span 11.312 s;
- business tools 2 (both completed: unit tests + read-only DB metadata query), measurement calls in slice 1;
- 3 assistant intervals, 3 tool intervals; coverage anchors `exact_scoped`, intervals `partial`/provisional because the enclosing assistant message was still streaming at close and was clipped to the right boundary (expected at close; the explicit read-only effort refresh described below can settle it).

The two business calls are the probe's own verification work, not synthetic data; test suite: 5 unittest cases, all passing (`python3 -m unittest discover -s tests -v`, 0.012 s).

## Limits and fallback

- Direct sessions only; delegated child sessions (`session_v2.parent_id`) are not attributed yet.
- Marker anchoring requires a literal unique marker in the shell command; if exact marker matching is unavailable, the fallback is a timestamp-bounded slice with declared precision, labelled estimated. If no session identity is available, effort is explicitly unavailable (outcome still possible).
- **Read-only provisional settlement:** the first close is provisional while the enclosing assistant message or streaming parts settle, and the original close receipt and `execution_facts` stay immutable. `weval report <round> --opencode-db <path>` on a closed v2 orchestrate round with provisional effort re-reads only the stored half-open `[left_ms, right_ms)` slices, as one read-only source snapshot, using the stored session/bound and boundary source keys. A late source row inside an original interval can contribute; a tool started after a boundary cannot; crossing intervals are clipped to the original endpoints; a now-completed assistant message crossing the boundary is no longer provisional; and an unrelated later running message does not contaminate the envelope. Expected/captured/missing slice counts and anchor precision are preserved. If the source DB is unavailable, an original boundary cannot be corroborated, or originally observed executed-call counts would shrink, the report returns the immutable close snapshot with `effort_refresh.status: "unavailable"`. If a legitimate reread still has unsettled intervals it stays `"provisional"`. Nothing is written back: a later missing source can mean a future report has only the original provisional reading again. There is no finalization step, no daemon/cache and no general late-row reconciliation across the database; refresh runs only for an explicit report of a closed v2 orchestrate round, never for legacy rounds, hunting, delivery reports, history, comparison, friction, export or automatic skill calls.
- No token/model aggregation, no cost field (cost is 0 across sessions), no UI/daemon/plugin, no writes to either workflow repository or the database.
- Tool content, message text, reasoning and command bodies never enter probe state, reports or findings; only opaque markers and source identifiers are kept.
