# Hunting adapter sheet (when evals are enabled)

Use these calls only when the entry command returns `enabled: true`. If it returns `enabled: false`, make no other eval calls and mention nothing. Never put eval IDs into `hunting_state.py record` JSON, ledger cells, record artifacts or `sync.sh`; never resend/re-run business work for measurement. If `weval` fails or reports effort unavailable, mention it once and continue the hunting workflow.

`SESSION="$OPENCODE_SESSION_ID"`.

## Entry (once per run)

- Interactive / no-arg follow-up: `weval hunting open --session "$SESSION" --purpose <apply|dry|follow_up|mixed>`
- Timed batch: always pass the canonical batch file path as locator so timer invocations attach to the same run:
  `weval hunting open --session "$SESSION" --purpose apply --locator "$HOME/Documents/hunting/backlog/<file>.md"`

Keep the returned `run_id`.

## Target entry (before research on each target)

`weval hunting target --run <run_id> --session "$SESSION" --purpose <apply|dry|follow_up|search> [--reference "<organisation/ref>"]`

Keep the returned `cycle_id`. Re-entering an unfinished target with the same `--reference` resumes its cycle.

## Result (immediately after `record` and `./sync.sh`, at the existing boundary)

`weval hunting result --cycle <cycle_id> --session "$SESSION" --selection <proceed|skip|unresolved|not_applicable> --execution <submitted_confirmed|submission_uncertain|failed|blocked|draft_ready|follow_up_done|no_action|not_attempted|unknown> [--confirmation-basis <observed_submission_confirmation|subsequently_corroborated|workflow_assertion_only|unknown>] [--record-artifact "<path printed by record or artifact pointer>"] [--record-status <linked|missing|not_applicable|unknown>] --sync <ok|failed|unknown|not_applicable> [--cause "<short>"]`

Mapping guidance:
- confirmed send: `--selection proceed --execution submitted_confirmed --confirmation-basis observed_submission_confirmation` (or `subsequently_corroborated` if confirmed later); pass `--record-artifact` with the path printed by `record`. If only the workflow asserts success without observed confirmation, use `workflow_assertion_only`; it is reported separately, not as a confirmed send. If confidence is lacking, use `submission_uncertain`.
- hard skip: `--selection skip --execution not_attempted --sync not_applicable`.
- failed/blocked after proceeding: `--selection proceed --execution failed|blocked --cause "..."`.
- dry draft: `--selection proceed --execution draft_ready --sync not_applicable`.
- follow-up handled/nothing to do: `--selection not_applicable --execution follow_up_done|no_action`.
- after `record` succeeded but `sync` failed: keep the send/outcome as it is and pass `--sync failed`; the receipt shows the persistence problem separately.

`--confirmation-basis` is required for `submitted_confirmed`. The adapter verifies `--record-artifact` against `state/claims-log.md` and the artifact file under the hunting repo (read-only); missing/unverified becomes `missing`.

## Timed batch between items

After the target result, backlog-file update and `./sync.sh`, when you will schedule the next timer, call `weval hunting suspend --run <run_id> --session "$SESSION"` before creating the next `at` timer. On the next firing, entry `weval hunting open ... --locator <same batch file>` resumes the same run and records a new invocation boundary.

## Terminal decision

- Interactive run / final batch item after its terminal work: `weval hunting close --run <run_id> --session "$SESSION" --outcome <completed|partial|blocked|abandoned|unknown>`

For timed batches, distinguish `all scheduled slots resolved`, `owner goal reached` and `batch ended` in the ordinary closing message; pass the outcome that matches the actual batch terminal decision. Include the short receipt line/counts from `result`/`close` in the existing closing message (do not open a separate eval meeting).
