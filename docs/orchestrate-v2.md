# Orchestrate/2 delivery measurement — definition and migration

This document is the concise normative definition of the `orchestrate/2` measurement. The operational sheet is `docs/adapters/orchestrate.md`. Older `orchestrate` receipts are preserved as historical snapshots but are excluded from v2 diagnostics.

## Boundary

The measurement records a history of commissioned work, delivery reliability and observed direct execution. It is a measurement of the recorded workflow, not an independent witness to every interaction, and not a second assessment of creative quality, integration decisions or the owner's choices.

It records what first arrived, when a usable answer was first established, and which version was ultimately authoritative. It does not collect integration dispositions, contribution counts, contribution percentages, conditional resolved rates or success scores.

The protocol has five commands: `open`, `handover`, `resolve`, `suspend`, `close`. `resolve` replaces the retired `receive`, `authority` and `dispose` commands and has no compatibility aliases.

An ordinary single-session round with N handovers takes 2N+2 boundary invocations: open, one handover and one resolve per delivery, close. A surviving original plus final refinement still fits in one resolve with `--first-file`; only disappearing exceptional evidence needs `--save`.

## Identity and versioning

New rounds and deliveries carry `definition_version: "orchestrate/2"` on opening and `schema: 2`, `definition_version: "orchestrate/2"`, `collector_version: "weval/orchestrate-2"` on receipts. The generic event store schema is unchanged.

A receipt without `orchestrate/2` is legacy, including every schema-1 orchestrate receipt. Legacy receipts stay readable, inspectable and exportable with an explicit warning; they are never reinterpreted as v2 incidents and are excluded from v2 friction and comparison populations. There is no v1 writer: an active legacy continuation returns `enabled: false, reason: "legacy_continuation"` and remains releasable with `--off`.

## Evidence model

`resolve` records consequential versions or exceptional attempts as append-only `delivery_evidence` events on the delivery unit. The event ID is the observation ID. Each compact evidence record stores:

- `stage`: `first`, `retry`, `refinement` or `unknown` (business relationship, not filename or authority);
- `route`: `paste`, `owner_file`, `rebuilt`, `other` or `unknown`;
- `acquisition`: `acquired`, `capture_only`, `failed`, `degraded` or `unknown`;
- `contract`: `satisfied`, `not_satisfied`, `not_applicable` or `unknown`;
- compact `contract_checks` (source, indices, pass booleans and numerical observations; never reply text, required phrases, line contents, regexes or source receipt JSON);
- `receipt_mode`, `receipt_problem`, `arrival_at`, conditional `original_arrival_at`, `extracted_at`, `source_digest`;
- `remediation`: `yes`, `no` or `unknown`;
- `repair_causes` (unique documented mechanisms, possibly empty) and `repair_source`: `receipt`, `workflow`, `both` or null;
- the private deduplication identity hash.

Unknown times and unavailable metadata are null, never fabricated. Source time and collector time stay distinct; a resolution invocation time is never an arrival time.

### Artifact interpretation

For each supplied file, `<file>.source.json` is tried unless an explicit `--receipt`/`--first-receipt` names another existing source. A missing adjacent receipt is normal absence. Explicit missing/unreadable receipts, malformed or unsupported receipts and digest mismatches are material evidence problems; a mismatched receipt cannot supply acquisition, successful checks, repair, route or time, though independent file/profile checks remain available.

Supported variants are the ordinary `profile` receipt, plain `capture-only`, explicitly restored capture-only forms (`capture-only+marker-restored`, `capture-only+collapse-restored`, `capture-only+truncation-replaced`, or `restored: true`), and `refinement-diff-applied`. A bespoke or unsupported receipt is insufficient on its own; an independently established route flag and the actual file may still establish acquisition, with the receipt problem visible.

The released profile snapshot preserves the actual `required_lines`, `terminal_line`, `forbidden_lines` and `line_counts` semantics. Restored captures are checked against the release contract on the current output, not trusted from predecessor checks. A plain capture-only output stays `capture_only` even when superficial checks pass; a restored capture becomes `acquired` only when restoration and the restored output's satisfied applicable contract are established.

A file without a trusted receipt or an independently established route/verdict has acquisition `unknown` even when its checks pass. `contract not_applicable` is representable only when independently established and is not interchangeable with `satisfied`.

## Remediation and incidents

There is no inferred recovery from a previous cut, failed check, duplicate draft, missing receipt, digest change, reconstructed output or superseded candidate. Remediation is established only by:

- associated structured restoration evidence (explicit restored mode or supported structured repair fields);
- an explicit `--repair`/`--first-repair` assertion on the episode where it happened;
- an established `--stage retry` relationship (which establishes necessity, not a named mechanism or fabricated incident).

Mechanisms are `marker_restore`, `collapse_restore`, `truncation_replace`, `acquisition_retry`, `other` and unknown. `other` means a positively known repair outside the vocabulary; `unknown` means a positively known intervention of unidentified mechanism (stored internally with causes `[]` and aggregated under `unknown_mechanism`). A generic `restored: true` establishes that a restoration occurred but does not by itself name marker restoration. Applied refinement mode alone establishes neither damage nor repair.

One documented remedial episode is one incident attached to its source observation:

`{observation_id, phase, causes, source}`

`phase` is `initial` for first/retry, `refinement` for refinement and `unknown` otherwise. A restoration receipt plus an explicit matching assertion on that same version is one incident with `source: "both"`. Multiple causes on one episode form a set. Repeated import of the same source is idempotent; distinct episodes remain distinct. A later rebuilt output never inherits an earlier repair assertion.

## Delivery projection

One pure projection is used for settlement, live inspection and unresolved-at-parent-close projections. Three references are kept distinct, each null or `{observation_id, arrival_at, extracted_at}`:

- `first_arrival`: an established original returned source, or timing from a trustworthy original capture link with a null observation ID. A failed acquisition without an established returned source is not an arrival; neither retry nor refinement alone supplies the original return.
- `first_usable`: the earliest established usable answer (`acquired` AND `satisfied`) on the known path, preferring the established original return and then required replacements in recorded order. A voluntary refinement or unknown-stage answer never manufactures a first-usable clock.
- `final_authoritative`: exactly the selected version, never an implicit last candidate.

`first_pass` is `clean`, `recovered`, `unknown` or `not_usable`, describing the observed path to first usability independently of the final outcome. `clean` requires an established usable direct original return without necessary remediation or contrary unresolved initial-path evidence. `recovered` requires positive remediation on the path to first usability (a restored first usable original, an established necessary replacement that became usable, or a documented initial remedy completed). If a usable answer exists but initial history does not resolve clean versus recovered, `first_pass` is `unknown`; if no usable version exists, `not_usable`. A later refinement can carry its own repair without spoiling an established clean first pass.

The final `acquisition_outcome` partition has seven values:

`clean`, `recovered`, `usable_unknown`, `partial`, `lost`, `unresolved`, `withdrawn`

Precedence: explicit cancellation → `withdrawn`; explicit terminal non-delivery → `lost`; no terminal selection → `unresolved/pending`; selected acquired+satisfied → `clean`/`recovered`/`usable_unknown` according to `first_pass`; selected preserved capture-only or acquired authoritative material with an established failed contract → `partial`; selected failed/degraded without salvage → `lost`; otherwise → `unresolved/insufficient_evidence`.

`usable` is true for `clean`, `recovered`, `usable_unknown`; false for `partial`, `lost`; null for `unresolved`, `withdrawn`. A settled answer with unverified acquisition or unknown contract is `unresolved/insufficient_evidence`, not `usable_unknown`.

## Denominators and measures

At round close the complete registered-delivery population is frozen in the round receipt under `deliveries` in registration order. Each entry contains `delivery_id`, `purpose`, `acquisition_outcome`, `first_pass`, `unresolved_reason`, `incidents` and `evidence_problems`. Children never resolved are projected from evidence known at the parent's close sequence; they remain in the population as `unresolved/pending` and are not live work after the parent closes.

`H` is all registered handovers. `by_outcome` always contains all seven keys and sums to `H`. `U = clean + recovered + usable_unknown`. `open_deliveries` counts unresolved/pending entries; other unresolved cases stay in the same partition distinguished by `unresolved_reason`.

Round measures publish `handed_over`, `usable`, `by_outcome`, `usable_rate_of_handed_over` (U/H), `clean_first_pass_rate` (clean/H), `open_deliveries`, `recovered_with_unknown_cause`, `repairs` and `by_purpose` (each purpose maps to `handed_over`, `usable`, `by_outcome`). Rates are null when `H=0`; a zero-handover round is valid and prints no success percentage.

`repairs` is `{incidents, affected_deliveries, by_cause}`. `incidents` counts distinct documented episodes; `affected_deliveries` is the union of affected delivery IDs. `by_cause` maps each named mechanism or `unknown_mechanism` to `{incidents, affected_deliveries}`. A two-mechanism episode contributes to both mechanism buckets but once to the total; mechanism buckets must never be summed to recover the total.

`recovered_with_unknown_cause` counts deliveries whose first pass is `recovered` without a named cause on the path to first usability. A later repair with a known mechanism does not fill an earlier cause gap; unknown-mechanism incident counts and this delivery count need not agree.

## Direct execution scope

Round effort is a separate resource envelope, not divided by deliveries or contributions. `scope: "direct_sessions"` renders as direct execution and excludes delegated sessions, specialist computation, owner labor and uninstrumented work. Active is the union of clipped observed assistant/tool intervals (including measurement activity where it occupies span); elapsed spans earliest captured left to latest captured right including gaps and is never an idle percentage. Business tools and measurement calls stay separate, with expected/captured/missing slices and anchor precision preserved. Overlapping captured slice bounds yield null aggregate active and partial coverage rather than a claimed wall-clock union.

Missing execution evidence is unavailable, never zero.

## Read-only provisional settlement

Round close captures through the latest available source rows. The enclosing assistant message can legitimately make that close receipt provisional; the stored original receipt and execution facts are immutable.

`weval report R --opencode-db <path>` on a closed v2 orchestrate round whose original effort is provisional performs a bounded read-only reread of the original half-open slice intervals as one source snapshot. A late row inside an original interval can contribute; a tool started after a boundary cannot; crossing intervals are clipped to original endpoints; a now-completed assistant message is no longer provisional merely for crossing the boundary. Expected/captured/missing counts and anchor precision are preserved. If the source is unavailable, the original scope is not corroborated or originally observed executed-call evidence is lost, the report returns the close snapshot with `effort_refresh.status: "unavailable"`. An unsettled reread stays `"provisional"`. Nothing is written back to events, bindings or execution facts, and a later missing source honestly returns to the original provisional reading. No refresh runs for legacy rounds, hunting, delivery reports, history, comparison, friction, export or automatic skill calls.

## Friction, comparison and export

`weval friction --workflow orchestrate` iterates eligible closed v2 round receipts and their frozen delivery indices, counting each round and handover once. Zero-handover rounds remain in the parent population. Legacy rounds are excluded with an explicit count. Cause rows carry `cause`, `label`, `incidents`, `affected_units`, `population_units`, `distinct_parents`, `population_parents`, `unit_ids`, `unit_kind` and `parent_kind`, sorted by descending affected units then cause. Outcome exceptions (`lost`, `partial`, `unresolved`) are reported separately rather than as a fictional lost-delivery repair cause. Human output shows at most five example IDs per cause and reports when no eligible sample exists instead of implying demonstrated absence of friction.

`weval compare --workflow orchestrate --boundary <ISO>` pools closed v2 parents only, keeps round-kind filtering and explicit legacy exclusions, and reports sample size, handed-over/usable totals, all seven outcomes, pooled rates, repair incidents/affected deliveries/by cause, recovered-with-unknown-cause, round-kind counts, workflow signature/collector composition and effort coverage. Empty sides have `n=0` and null rates. Counter-metric paths resolve against present numeric v2 fields; retired contribution/ratio paths raise an explicit unavailable-under-orchestrate/2 error. Expected text is display-only; there is no automated winner or causal/significance claim.

Export keeps the existing JSON/Markdown names and date filters. JSON preserves original receipts and their actual definitions; unresolved v2 children appear only as explicitly labelled `as_of_parent_close` projections through that parent's close sequence, never as invented child close receipts. Markdown labels legacy versus v2, summarizes v2 outcomes and documented exceptions, and warns once for legacy content.

## Migration and worked examples

The legacy protocol (`receive`, `authority`, `dispose`, contribution/disposition counts, inferred recovery causes, conditional resolved rate) is retired. Existing stored receipts and event sequences are unchanged and remain inspectable; no synthetic v2 history is backfilled.

Worked synthetic examples:

- **Ordinary clean**: handover a brief, then `resolve --delivery U1 --file reply.md --stage first` with an associated profile receipt and satisfied contract. `first_arrival = first_usable = final_authoritative = that observation`, `first_pass: clean`, outcome `clean`.
- **Restored original**: `resolve --delivery U2 --file reply.md --stage first` where the adjacent receipt's mode declares `marker-restored` and the current output satisfies the contract. Outcome `recovered`, one incident `{phase: initial, causes: ["marker_restore"], source: "receipt"}`.
- **Reconstructed final with surviving clean original**: `resolve --delivery U3 --first-file original.md --file final.md --route rebuilt --stage refinement`. The original establishes a clean first pass; the selected receiptless reconstructed final establishes usability with `route: rebuilt`; outcome `clean`, no incident, and the original requires no separate collection call.
- **Reconstructed final with no origin evidence**: `resolve --delivery U4 --file final.md --route rebuilt --stage refinement`. Contract and acquisition can be established from the profile and route, so the file is usable, but `first_usable` stays null and outcome is `usable_unknown`.
- **Known replacement, unknown mechanism**: damaged original saved with `--stage first`, then `resolve --file replacement.md --route owner_file --stage retry`. Outcome `recovered`, `incidents: []`, counted under `recovered_with_unknown_cause` without inventing an incident.
- **Capture-only partial**: `resolve --delivery U5 --file capture.md --stage first` with a plain `capture-only` receipt. Outcome `partial`, `usable: false`; the observed damage is not an incident.
- **Documented loss or cancellation**: `resolve --delivery U6 --end lost` gives `lost`; `--end withdrawn` gives `withdrawn`. Pending work receives no terminal command and stays `unresolved/pending` at round close.
- **Transport repair on a later refinement**: a clean original followed by a voluntary refinement with an explicit `--repair marker_restore` on the refinement episode keeps the original clean first pass, records a `phase: refinement` incident, and the close notice says the repair was on a later refinement with the original delivery clean.
