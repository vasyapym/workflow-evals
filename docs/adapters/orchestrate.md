# Orchestrate adapter sheet (when evals are enabled)

Use these calls only when the round open call returns `enabled: true`. If it returns `enabled: false`, make no other eval calls and mention nothing. Evals never modify brief/reply tools, `check.py`, `extract-reply.py`, `bytecheck.py`, cleanup or policy. If `weval` fails or reports effort unavailable, mention it once and continue the round. Never ask the agent to type hashes, byte sizes, timestamps, marker counts or tool counts; the adapter reads artifacts.

`SESSION="$OPENCODE_SESSION_ID"`.

## Round open / handoff

At round start:

`weval orchestrate open --session "$SESSION" --kind <design|implementation|investigation|review|other> --gates <required|none> --locator "<canonical round folder path>" [--on|--off]`

Keep the returned `round_id`. Pass the canonical brief/round folder path as locator so a fresh session resolves the same round. Before a handoff or switching sessions, close this invocation's slice and suspend the round:

`weval orchestrate suspend --round <round_id> --session "$SESSION"`

In the new session call `weval orchestrate open --session "$SESSION" --locator "<same folder>"` (kind is optional when resuming); it returns the same `round_id` with `action: resumed|attached` even if the workflow default is off.

## Hand-over (actual request to a specialist)

After `check.py brief` has passed and at the actual hand-over (not on a validated draft alone):

`weval orchestrate handover --round <round_id> --session "$SESSION" --brief "<path to brief .md>" --role "<specialist/role label>" --model "<known model label>" --purpose "<consultation|repair|review|...>" [--channel paste|file]`

Keep the returned `delivery_id`. The adapter snapshots the brief's profile (`replies/<brief>.profile.json`) at release; it never infers a hand-over from `check.py`. For a separately commissioned repair brief use a new handover with `--purpose repair`.

## Receive (reply arrival, before cleanup)

Normal paste harvest:

`weval orchestrate receive --delivery <delivery_id> --session "$SESSION" --file "<reply path>" --receipt "<reply path>.source.json"`

Other cases — add only the flags needed:
- saved-file owner route (no paste receipt): `--file "<reply path>" --arrival owner_file` (profile snapshot validates the file mechanically; add `--contract satisfied|not_satisfied|unknown` only if the workflow established it independently);
- capture-only/cut/unusable arrival: `--file "<capture path>" --receipt "<capture path>.source.json"` (imports `capture_only` / contract not satisfied; outcome is `partial` until repaired);
- repaired/restored/replacement arrival: same file+receipt call plus `--acquisition acquired --contract satisfied --recovery <marker_restore|collapse_restore|truncation_replace|acquisition_retry|other> --authority accepted`;
- voluntary refinement after a clean usable reply: call `receive` again for the final refined file (with its receipt if present); a verified contract with `recovery none` leaves the delivery `clean`;
- superseded draft kept as history: include `--authority superseded`; it is excluded from accepted-outcome counts;
- explicit failed/no arrival: `--arrival none --acquisition failed` (with no usable answer the delivery derives `lost`).

Never rerun acquisition to improve metrics. A repeated identical `receive` call is a duplicate no-op; a distinct real arrival is a new observation. Never store reply content in eval data.

## Dispose (integration decision)

When the existing integration decision is made for the delivery:

`weval orchestrate dispose --delivery <delivery_id> --session "$SESSION" --disposition <used_as_is|used_with_changes|part_used|not_used|undecided> [--withdrawn]`

The adapter derives the mutually exclusive acquisition outcome (`clean|recovered|partial|lost|unresolved|withdrawn`) and records contribution separately from acquisition. Use `--withdrawn` only for cancellation for reasons other than failure to deliver.

## Close (before cleanup and the round report)

After work/gates close and before cleanup removes evidence:

`weval orchestrate close --round <round_id> --session "$SESSION" --outcome <delivered|partial|blocked|abandoned|unknown> --gate-result <passed|failed|not_run|waived|not_applicable|unknown>`

Use `--gate-result not_applicable` when `--gates none`; record `not_run`/`unknown` honestly instead of passed. Include the short receipt/counts in the existing round report (usable/handover, clean/recovered split, contributing dispositions, effort, gate state). Unresolved open deliveries are flagged, never silently counted as failed or successful. No separate eval meeting or report.
