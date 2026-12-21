# workflow-evals

Local companion `weval` for observing real work in the `orchestrate` and `hunting` workflows: a generic durable event journal and close receipts, plus separate workflow adapters. Python standard library only (3.9+), SQLite, no daemon or plugin.

## Opt-in skill integration

weval is standalone; both the `orchestrate` and `hunting` skills currently ship without weval and do not invoke it. Add it to a skill only on an explicit owner request: follow [docs/opt-in-skills.md](docs/opt-in-skills.md). The hunting restoration patch remains in `docs/opt-in/hunting-evals.patch`; there is no orchestrate patch, and any future orchestrate integration requires fresh text against the current five-command adapter.

## Install / enable

```sh
mkdir -p ~/.local/bin
ln -sfn ~/Documents/workflow-evals/weval ~/.local/bin/weval
weval --help
```

- Default config: `~/.config/workflow-evals/config.toml` (`WEVAL_CONFIG` overrides its path).
- Private store: `~/.local/share/workflow-evals/evals.db` (`WEVAL_DATA_DIR` overrides the directory; a `data_dir` key in the config can also set it).
- Absent config/install means **off**. Defaults are per workflow: `weval enable hunting`, `weval disable hunting`, likewise `orchestrate`. `weval status` prints defaults and live continuations.
- Activation order for an invocation: explicit `--off` → explicit `--on` → live enabled continuation matching the locator → workflow default → off. `disable` changes the default for future work but an already-live enabled continuation remains discoverable by its locator until stopped/closed. `--off` on a new unit writes nothing; `--off` on an existing live continuation stops/releases it as partially observed so it cannot reactivate later by locator. Path-like locators are normalized (symlinks resolved) before activation and binding lookup.
- When off, measurement commands perform no store/config writes, no history scans, no prompts and no workflow-side effects.

## What is stored, and where

Only the private data directory outside both workflow repositories and this tree:

- `events` — append-only logical journal (unit IDs, workflow/kind, timestamps, source, operation keys, lifecycle payloads, facts and close receipts). `bindings` indexes opaque locator hashes to live units for continuation. `execution_facts` keeps derived opencode effort summaries for captured slices. No letters, message text, tool inputs/outputs, reasoning, URLs or personal content are stored.
- Raw locator strings are hashed before storage; receipts use opaque unit IDs. Config and store use private directory/file permissions (`0700`/`0600` where supported).
- The store is **local only and outside both workflow repos and this repository**: a round does not save a log file into git, and nothing is uploaded or auto-committed. History survives on this machine as long as `~/.local/share/workflow-evals/evals.db` is kept; inspect it later with `weval report <unit>`, `weval history --workflow ...`, `weval friction --workflow ...`, or `weval compare ...`.
- `workflow` default-off state, `enable`/`disable` config writes and corruption errors are explicit; a corrupt/unreadable store fails cleanly with no partial writes.
- Orchestrate/2 receipts carry `schema: 2` and `definition_version: "orchestrate/2"` plus `collector_version: "weval/orchestrate-2"`. The generic journal schema version is separate and unchanged. Existing legacy schema-1 orchestrate receipts stay untouched and readable.

## Observed vs derived vs unknown

- **Workflow observations** (outcomes, compact purpose/route/stage/repair assertions) are supplied at natural boundaries; they are not re-judged by a model.
- **Execution facts** (business tools, measurement calls, elapsed, agent-active span, coverage) are derived read-only from opencode's SQLite DB via bounded marker-anchored slices when boundary markers are supplied. Boundaries use literal unique markers in the shell commands; no command body is persisted. The enclosing assistant message can still be streaming at close, so the close receipt is explicitly provisional/clipped.
- **Read-only provisional settlement**: `weval report <round> --opencode-db <path>` on a closed v2 orchestrate round with provisional effort rereads only the stored half-open slice intervals as one read-only source snapshot and reports `effort_refresh` (`settled`, `provisional` or `unavailable`) alongside the immutable original receipt. It never writes back to events, bindings or execution facts, and works only for explicit reports of closed v2 orchestrate rounds.
- **Unknown is not zero/false**: missing evidence is `{"coverage":"unavailable","reason":...}`. A failed/missing source DB does not block closing the business unit; effort is marked unavailable. Counts and rates are not invented. Missing execution evidence is unavailable, not zero work.
- The receipt reports `business_tools` separately from `measurement_calls`; active span unions clipped assistant/tool intervals (never summed durations). No token/model analysis or cost claims (observed cost field is zero); no LLM judge, golden set or separate eval session.

## Core commands

All mutating commands accept `--key` (reuse a key for a retry; identical duplicate = no-op, conflicting duplicate = error). Use global `--json`: `weval --json <command> ...`.

```sh
weval open --workflow hunting --kind run --locator <stable-locator> --session <opencode-session> [--purpose ...] [--marker <open-marker>] [--on|--off]
weval start --parent <unit> --kind target_cycle --session <sid> [--purpose ...] [--marker <open-marker>] [--key ...]
weval finish --unit <child> --outcome <outcome> [--facts '<json>'] [--close-marker <m>] [--opencode-db <path>] [--key ...]
weval close --unit <root> --outcome <outcome> [--facts '<json>'] [--close-marker <m>] [--opencode-db <path>] [--key ...]
weval suspend --unit <id> [--reason ...]
weval resume --unit <id> --session <sid>
weval stop --unit <id>                      # close as abandoned; marks partial observation
weval report <unit> [--opencode-db <path>]  # stored close snapshot or live state; explicit read-only effort refresh for closed v2 orchestrate rounds
weval history [--workflow <name>] [--limit N]
weval open-items
```

`open` with an existing live locator resumes/attaches the same unit (timed-batch continuation), including when the workflow default is off but the continuation was enabled. Closing a parent flags any unresolved children instead of silently converting them. Reusing a locator after a close starts a new generation.

## Hunting adapter

With an opt-in skill integration installed (the shipped `hunting` skill does not invoke weval) and `hunting` evals enabled (`weval enable hunting`), the skill calls the thin adapter commands `weval hunting open|target|result|suspend|close` at its existing boundaries. The boundary contract and mapping guidance live in `docs/adapters/hunting.md`; the skill instruction is only a conditional entry rule plus a pointer to that sheet. When disabled, no adapter calls or writes occur. Workflow tools (`hunting_state.py record`, `claims-log`, record artifacts, `sync.sh`) are unchanged.

`hunting` receipts include the outcome partition (`selection`, `execution`, `confirmation_basis`, `record`, `sync`), confirmed vs assertion-only sends, record linkage, sync failures, unresolved cycles, measured direct effort and coverage. Delayed invitation/cohort projections are not in this slice.

## Orchestrate adapter (`orchestrate/2`)

The orchestrate adapter commands are `weval orchestrate open|handover|resolve|suspend|close`; the shipped `orchestrate` skill currently ships without weval and does not invoke them. With an explicit opt-in integration and `orchestrate` evals enabled (`weval enable orchestrate`), the skill calls them at its existing boundaries. The operational boundary sheet is `docs/adapters/orchestrate.md`; the normative definition, vocabularies, proof rules and worked examples are in `docs/orchestrate-v2.md`. Receive, authority and dispose are retired with no aliases.

- `open` opens a round at its unique locator or resolves a fresh continuation, returning pending delivery IDs (with saved first/first-usable/latest observation IDs where present). A legacy active continuation returns `enabled: false, reason: "legacy_continuation"` and can be released with `--off`.
- `handover` registers one actual brief at release, snapshots the released profile (adjacent `replies/<brief>.profile.json` or an explicit existing `--profile` path), and returns the same `delivery_id` on a retry.
- `resolve` imports the settled authoritative version (or `--use` of a saved version, or `--end lost|withdrawn`), optionally with a surviving `--first-file` original in the same call. It automatically reads adjacent receipts, checks the release profile, and writes one transactional settlement. `--save` records evidence without settling. Actual repairs are documented with `--repair` at the episode where they happened; ordinary rebuilding or refinement is not a repair.
- `close` runs after work/gates and before cleanup, freezes the complete registered-delivery index under `deliveries`, and returns measures plus a deterministic `notice` (null when there is nothing to add to the workflow's own report).

The delivery partition has seven outcomes: `clean`, `recovered`, `usable_unknown`, `partial`, `lost`, `unresolved`, `withdrawn`. `first_pass` describes only the path to first usability (`clean`, `recovered`, `unknown`, `not_usable`); `usable_unknown` is a real usable answer whose original history is unknown. A missing/reconstructed final file alone never establishes recovery. Remediation, mechanism and incident count are documented separately from affected deliveries: `repairs.incidents` counts distinct documented episodes, `repairs.affected_deliveries` counts distinct deliveries, and `repairs.by_cause` counts each named mechanism plus `unknown_mechanism` without pretending the buckets sum to the total. `recovered_with_unknown_cause` counts deliveries whose first pass was recovered without a named initial cause. There are no integration dispositions, contribution counts, conditional resolved rates or per-contribution effort ratios. Round effort carries `scope: "direct_sessions"` and is reported as direct execution, not divided by deliveries.

Workflow tools (`check.py`, `extract-reply.py`, `bytecheck.py`) and acquisition procedure are unchanged and never rerun by the adapter.

## History views

- `weval friction --workflow <hunting|orchestrate>` — hunting reports recurring documented selection/execution friction. Orchestrate iterates eligible closed `orchestrate/2` rounds and their frozen delivery indices (each handover once, zero-handover rounds included), reports documented repair causes with incident/affected-unit/parent counts, separate lost/partial/unresolved outcome exceptions, unknown first-pass history and unattributed recovery, and explicitly excludes legacy rounds. JSON includes all affected IDs; human output shows up to five examples. Missing samples are reported as no eligible sample, not demonstrated absence of friction.
- `weval compare --workflow <hunting|orchestrate> --boundary <ISO time> [--purpose <purpose>] [--expectation "text"] [--counter-metric <metric.path>]` — pooled before/after counts over comparable closed parent units split at a named boundary, with definitions, coverage, optional counter-measure and an explicit no-significance/no-causal-claim note. Orchestrate uses closed `orchestrate/2` parents only, includes unresolved returns, excludes legacy rounds with an explicit count, reports all seven outcomes, repair incidents/affected deliveries/by cause, recovered-with-unknown-cause, round-kind counts, workflow signature/collector composition and direct-effort coverage (null totals on an empty side). Retired contribution/ratio counter-metric paths raise an explicit unavailable-under-orchestrate/2 error. It does not declare winners.

## Export receipts to repository/files

`weval export --workflow <hunting|orchestrate> --out <directory> [--since ISO] [--until ISO]` writes two content-free files into the chosen directory: `<workflow>-receipts.md` (human-readable log) and `<workflow>-receipts.json` (structured receipts + children). JSON preserves original receipts and their actual definitions; for closed v2 orchestrate rounds, unresolved children appear only as explicitly labelled `as_of_parent_close` projections through that parent's close sequence, never as invented child close receipts. Markdown labels legacy versus v2, summarizes v2 delivery outcomes and documented exceptions, and warns once about legacy attribution. Receipts contain only opaque IDs, counts, timings, outcomes, evidence metadata and coverage details — no letters, message text, briefs, URLs, reply content, required phrases, regexes, repair prose, source paths or tool input/output. Export is explicit, not automatic; commit the directory yourself if you want it in git.

## Per-round logs in the owner's vault

On the new Mac, orchestrate sessions also keep one human-readable Markdown log per round in the owner's vault at `/Users/vasyapym/Documents/vasyapym-Vault/03-4_projects/logs/` (naming and contents in that folder's `README.md`). The log records the round's weval ID and boundary receipts alongside brief/reply paths, integration decisions and gates. It is orchestrator/owner-side only: the creative model is never told about weval/evals in a brief or reply.

## Operations

Turn-on/off and full reversion instructions: `docs/operations.md`.

## Tests

```sh
cd ~/Documents/workflow-evals
python3 -m unittest discover -s tests -v
```

The suite covers the opencode seam and bounded effort reader with read-only provisional refresh, generic lifecycle/idempotency/continuation/corrupt-store behavior, the hunting adapter slice and breaks, and the orchestrate/2 protocol: supported CLI help and retired-command rejection, evidence/artifact variants, seven-way outcome partition, truth-table and version projections, single-call versus saved-evidence equivalence, incident/deduplication rules, positive and negative regression fixtures, population/denominator edge cases, protocol budget, legacy fixture preservation/exclusion, rendering/notices, friction/compare/export, and privacy cleanup after reply artifacts are deleted. Python standard library only, SQLite, synthetic temporary stores.
