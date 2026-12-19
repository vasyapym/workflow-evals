# Orchestrate adapter sheet (when evals are enabled)

Use these calls only when `weval orchestrate open` returns `enabled: true`. If disabled, make no other eval calls and mention nothing. If open returns `enabled: true` with `anchor_captured: false`, measurement stays enabled and the missing boundary is coverage: continue, keep the returned ID, and do not rerun `open` (it could replace a valid start). Run every `weval` boundary command as its own standalone shell call — never chained with `&&`, `;`, `|` or other work — so its boundary time is exact. Evals never modify brief/reply tools, `check.py`, `extract-reply.py`, `bytecheck.py`, cleanup or policy. If `weval` fails or reports effort unavailable, mention it once and continue the round. Never ask the agent to type hashes, byte sizes, timestamps, marker counts or tool counts; the adapter reads artifacts.

## Round open / continuation / handoff

At round start (with `weval` on PATH, always probe — never condition it on a previously enabled state):

`weval orchestrate open --session "$OPENCODE_SESSION_ID" --kind <design|implementation|investigation|review|other> --gates <required|none> --locator "<unique round folder path>" [--on|--off]`

Pass the round's own existing unique identity path (the round folder/session working folder established by the workflow, never a shared brief directory that can hold several rounds), and use that same path on continuation/handoff. Keep the returned `round_id`. On resume, `open` returns the same `round_id`, its kind/gates, and `pending_deliveries` (outstanding `delivery_id`s with brief names) even when the default is off. Before a handoff or switching sessions, close this invocation's slice and suspend the round:

`weval orchestrate suspend --round <round_id> --session "$OPENCODE_SESSION_ID"`

In a fresh session, resolve the continuation with the same locator:
`weval orchestrate open --session "$OPENCODE_SESSION_ID" --locator "<same round path>"`
If a timed/opt-out invocation passes `--off` on a live continuation, that stops the old continuation and releases its binding; `--off` on new work writes nothing.

At the actual hand-over (after `check.py brief` has passed, not on a validated draft alone):

`weval orchestrate handover --round <round_id> --session "$OPENCODE_SESSION_ID" --brief "<path to brief .md>" --role "<specialist/role label>" --model "<known model label>" --purpose "<consultation|repair|review|...>" [--channel paste|file]`

One numbered brief file is one delivery: repeating the registration with the same brief path returns the same `delivery_id` without a key; a separately commissioned repair brief uses its own brief file and `--purpose repair`. The adapter snapshots the brief's profile (`replies/<brief>.profile.json`) at release; it never infers a hand-over from `check.py`.

## Receive (each actual arrival/failure, before cleanup)

Normal paste harvest:

`weval orchestrate receive --delivery <delivery_id> --session "$OPENCODE_SESSION_ID" --file "<reply path>" --receipt "<reply path>.source.json"`

A new observation is recorded as `candidate` authority until you decide; record authority decisions against an existing arrival without reimporting:
`weval orchestrate authority --delivery <delivery_id> --session "$OPENCODE_SESSION_ID" --observation <observation_id> --authority <accepted|superseded|candidate>` (or pass `--file`/`--receipt` instead of `--observation`).

Other cases — add only the facts the case establishes:
- saved-file owner route (no paste receipt): `--file "<reply path>" --arrival owner_file`; profile snapshot validates the file mechanically. If this is established as the first direct answer with no earlier failure, add `--recovery none`; otherwise leave recovery unknown. Add `--contract satisfied|not_satisfied|unknown` only if the workflow established it independently;
- capture-only/cut/unusable arrival: `--file "<capture path>" --receipt "<capture path>.source.json"` (imported as `capture_only`; outcome stays `partial` until a usable replacement exists);
- repaired/restored/replacement arrival: same file+receipt call; the receipt's own `restored`/mode fields establish whether acquisition completed and the restoration cause. A repair operation is not evidence of success: do not pass outcome-shaped overrides such as `--acquisition acquired --contract satisfied`. `--acquisition`/`--contract` are only for facts the artifacts cannot establish and must not contradict mechanical checks;
- voluntary refinement after a clean usable reply: `receive` the final refined file (with its receipt if present); mark the earlier version's authority if needed; a verified refinement does not turn a clean first arrival into recovery;
- superseded draft kept as history: mark its existing observation `--authority superseded`; it is excluded from accepted authority;
- explicit failed/no arrival: `--arrival none --acquisition failed` (with no usable answer the delivery derives `lost`).

A receipt is associated with its artifact: when a supplied file differs from the receipt's digest, the receipt is not treated as proof of that changed file. An explicitly supplied receipt that is missing/unreadable is preserved as a receipt error with unknown provenance — do not silently switch to the saved-file route. Never rerun acquisition to improve metrics. A repeated arrival is a duplicate no-op; changing cause/authority does not create a new observation. Never store reply content in eval data.

## Dispose (integration decision)

Call `dispose` once when the delivery's acquisition/version and integration decision are terminal (leave pending repair/refinement deliveries open until then). At the integration decision:

`weval orchestrate dispose --delivery <delivery_id> --session "$OPENCODE_SESSION_ID" --disposition <used_as_is|used_with_changes|part_used|not_used|undecided> [--withdrawn]`

If no accepted observation exists, dispose records the integration decision as acceptance of the latest candidate observation; `--disposition undecided` without `--final` keeps the delivery open. At round close, dispose remaining terminal deliveries, adding `--final` for a final undecided delivery.

The adapter derives the mutually exclusive acquisition outcome (`clean|recovered|partial|lost|unresolved|withdrawn`) from effective accepted authority and the first usable acquisition; records contribution separately; and rejects late delivery writes after its round is closed. Use `--withdrawn` only for cancellation for reasons other than failure to deliver.

## Close (before cleanup and the round report)

After work/gates close and before cleanup removes evidence:

`weval orchestrate close --round <round_id> --session "$OPENCODE_SESSION_ID" --outcome <delivered|partial|blocked|abandoned|unknown> --gate-result <passed|failed|not_run|waived|not_applicable|unknown>`

For `--gates required`, `--outcome delivered` requires `--gate-result passed|waived`; pending required acceptance is not delivered — keep the actual gate result and use a non-delivered outcome instead. Use `--gate-result not_applicable` when `--gates none`; record `not_run`/`unknown` honestly instead of passed. Finish known delivery decisions before closing; closing records a valid as-of-close snapshot even with legitimately unresolved/open children. Include the short receipt/counts in the existing round report (usable/handover, clean/recovered split, contributing dispositions, effort with captured/expected/missing slices, gate state). Unresolved open deliveries are flagged, never silently counted as failed or successful. No separate eval meeting or report.
