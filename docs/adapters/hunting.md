# Hunting adapter sheet (when evals are enabled)

With `weval` on PATH, probe once at run entry with the `weval hunting open` call below. If it returns `enabled: false`, make no other eval calls and mention nothing. If it returns `enabled: true` with `anchor_captured: false`, measurement stays enabled and the missing boundary is coverage: continue, keep the returned ID, and do not rerun `open` (it could replace a valid start). Run every `weval` boundary command as its own standalone shell call — never chained with `&&`, `;`, `|` or other work — so its boundary time is exact. Never put eval IDs into `hunting_state.py record` JSON, ledger cells, record artifacts or `sync.sh`; never resend/re-run business work for measurement. If `weval` fails or reports effort unavailable, mention it once and continue the hunting workflow.

## Entry (once per run; timed batches after their batch file exists)

- Interactive / no-arg follow-up: `weval hunting open --session "$OPENCODE_SESSION_ID" --purpose <apply|dry|follow_up|mixed>`
- Timed batch: the existing backlog batch file must be chosen first and passed on every timed entry; open once after it exists, before the first target (no separate eval locator file; symlink and Documents spellings resolve to the same path):
  `weval hunting open --session "$OPENCODE_SESSION_ID" --purpose apply --locator "<existing backlog batch file path>"`

Keep the returned `run_id`. A timed batch's later timer invocations use the same existing batch file path in this entry call to resume the same run (symlink/install spellings resolve to the same canonical path). Passing `--off` on a live continuation stops and releases that old continuation (marked partially observed); `--off` on new work writes nothing and makes no eval calls.

## Target entry (before research on each target)

`weval hunting target --run <run_id> --session "$OPENCODE_SESSION_ID" --purpose <apply|dry|follow_up|search> [--reference "<existing vacancy/chat or batch-slot reference>"]`

Keep the returned `cycle_id`. Passing the existing vacancy/chat or batch-slot reference lets a re-entry of an unfinished target resume its cycle only when the intended purpose matches; a follow-up on the same vacancy is a new cycle. Omitting `--reference` always starts a fresh cycle.

## Result (at every target terminal decision)

Call `result` at each target's terminal decision — including skip, login stop/blocked, no-action follow-up, dry draft, and a submission even when record or sync failed — after its existing record/backlog persistence attempt and existing sync attempt where applicable. For timed work use one order: existing record/backlog updates → existing `./sync.sh` attempt → `result` → timer/terminal decision; never add an extra sync. Pass the actual statuses even when persistence failed (a sent-but-unrecorded path must still be reported).

`weval hunting result --cycle <cycle_id> --session "$OPENCODE_SESSION_ID" --selection <proceed|skip|unresolved|not_applicable> --execution <submitted_confirmed|submission_uncertain|failed|blocked|draft_ready|follow_up_done|no_action|not_attempted|unknown> [--confirmation-basis <observed_submission_confirmation|subsequently_corroborated|workflow_assertion_only|unknown>] [--record-artifact "<path printed by record or exact artifact pointer>"] [--record-status <missing|not_applicable|unknown>] --sync <ok|failed|unknown|not_applicable> [--cause "<short>"]`

Mapping guidance:
- confirmed send: `--selection proceed --execution submitted_confirmed --confirmation-basis observed_submission_confirmation` (or `subsequently_corroborated` if confirmed later); pass `--record-artifact` with the path printed by `record` or its exact artifact pointer. If only the workflow asserts success without observed confirmation, use `workflow_assertion_only`; it is reported separately, not as a confirmed send. If confidence is lacking, use `submission_uncertain`. New-send results require an `apply` cycle with `--selection proceed`; dry/follow-up results cannot claim a new send.
- hard skip: `--selection skip --execution not_attempted --record-artifact "<path from record>" --sync <ok|failed|unknown>` (the skip record is persisted and synced like other records; pass the actual sync result, not `not_applicable`).
- failed/blocked (including login stop): `--selection proceed --execution failed|blocked --cause "..." --record-status missing|not_applicable|unknown --sync <actual>`.
- dry draft: `--selection proceed --execution draft_ready --sync <actual>`.
- follow-up handled/nothing to do: `--selection not_applicable --execution follow_up_done|no_action --sync <actual>`.
- after `record` succeeded but `sync` failed, or submission followed by failed record: keep the send/outcome as it is; pass `--record-artifact` when it exists (otherwise `--record-status missing`), and `--sync failed|unknown`; the receipt shows the persistence problem separately.

`--confirmation-basis` is required for `submitted_confirmed`. Verified linkage is derived only from an existing `--record-artifact` whose exact pointer appears in the applicable ledger cell of a real REC row and whose artifact file exists; `--record-status linked` is not a manual substitute. Unverified/missing becomes `missing`. Re-reporting the same confirmed application record against a new cycle is recognized as a record replay and is not counted as a second new send; do not deduplicate distinct attempts by company alone. Purpose counts and unfinished targets stay visible; application rates are scoped to apply cycles and undefined rates stay null.

## Timed batch between items

After the target result (which follows existing record/backlog update and sync attempt above), when you will schedule the next timer, call:

`weval hunting suspend --run <run_id> --session "$OPENCODE_SESSION_ID"`

before creating the next `at` timer. On the next firing, the entry `weval hunting open ... --locator "<same existing batch file>"` resumes the same run and records a new invocation boundary; pass the same existing batch file locator every time.

## Terminal decision

- Interactive run / final batch item after its terminal work: `weval hunting close --run <run_id> --session "$OPENCODE_SESSION_ID" --outcome <completed|partial|blocked|abandoned|unknown>`

For timed batches, distinguish `all scheduled slots resolved`, `owner goal reached` and `batch ended` in the ordinary closing message; pass the outcome that matches the actual batch terminal decision. Include the short receipt line/counts from `result`/`close` in the existing closing message (do not open a separate eval meeting). Late target results after the run is closed are rejected.
