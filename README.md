# workflow-evals

Local companion `weval` for measuring real work in the `orchestrate` and `hunting` workflows. Foundation only: generic durable loop, receipts and history; the skill instructions and workflow-specific adapters are added in later tasks.

## Opt-in skill integration

weval is standalone and is not embedded in the `orchestrate` or `hunting` skills. Add it to a skill only on an explicit request: follow [docs/opt-in-skills.md](docs/opt-in-skills.md).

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

## Observed vs derived vs unknown

- **Workflow verdicts** (outcomes, compact `--facts` JSON) are observations/judgments supplied at natural boundaries; they are not re-judged by a model.
- **Execution facts** (business tools, measurement calls, elapsed, agent-active span, coverage) are derived read-only from opencode's SQLite DB via the task-1 seam when boundary markers are supplied. Boundaries use literal unique markers in the shell commands; no command body is persisted. The enclosing assistant message is still streaming at close, so the first close is explicitly provisional/clipped; a later re-read can reconcile late completions.
- **Unknown is not zero/false**: missing evidence is `{"coverage":"unavailable","reason":...}`. A failed/missing source DB does not block closing the business unit; effort is marked unavailable. Counts and rates are not invented.
- The receipt reports `business_tools` separately from `measurement_calls`; active span unions clipped assistant/tool intervals (never sums durations). No token/model analysis or cost claims (observed cost field is zero); no LLM judge, golden set or separate eval session.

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
weval report <unit>                         # stored close snapshot or live state
weval history [--workflow <name>] [--limit N]
weval open-items
```

`open` with an existing live locator resumes/attaches the same unit (timed-batch continuation), including when the workflow default is off but the continuation was enabled. Closing a parent flags any unresolved children instead of silently converting them. Reusing a locator after a close starts a new generation.

## Hunting adapter

When `hunting` evals are enabled (`weval enable hunting`), the skill calls the thin adapter commands `weval hunting open|target|result|suspend|close` at its existing boundaries. The boundary contract and mapping guidance live in `docs/adapters/hunting.md`; the skill instruction is only a conditional entry rule plus a pointer to that sheet. When disabled, no adapter calls or writes occur. Workflow tools (`hunting_state.py record`, `claims-log`, record artifacts, `sync.sh`) are unchanged.

`hunting` receipts include the outcome partition (`selection`, `execution`, `confirmation_basis`, `record`, `sync`), confirmed vs assertion-only sends, record linkage, sync failures, unresolved cycles, measured direct effort and coverage. Delayed invitation/cohort projections are not in this slice.

## Orchestrate adapter

When `orchestrate` evals are enabled (`weval enable orchestrate`), the skill calls `weval orchestrate open|handover|receive|authority|dispose|suspend|close` at its existing boundaries. The boundary contract lives in `docs/adapters/orchestrate.md`; the skill now only carries conditional boundary obligations and a pointer to that sheet. Hand-over registrations snapshot the brief profile at release; receive imports normal paste, saved-file, capture-only, repaired and refinement observations from existing reply/receipt artifacts (read-only, no re-acquisition, no content stored) as candidate authority; `authority` records accepted/superseded decisions against an existing arrival without reimporting; dispose records the terminal integration disposition (accepting the latest candidate if undecided at close) and derives `clean|recovered|partial|lost|unresolved|withdrawn`; round close returns the outcome partition, dispositions, contributing deliveries, gate state and whole-round effort ratios. Handoff suspends the old session slice and resumes the same round by locator. Workflow tools (`check.py`, `extract-reply.py`, `bytecheck.py`) are unchanged.

## History views

- `weval friction --workflow <hunting|orchestrate>` — recurring documented friction across measured history, grouping affected units once per cause and showing distinct parent runs affected plus representative IDs (e.g. blocked after selection, sync failure, marker restoration, lost delivery).
- `weval compare --workflow <hunting|orchestrate> --boundary <ISO time> [--purpose <purpose>] [--expectation "text"] [--counter-metric <metric.path>]` — pooled before/after counts over comparable closed parent units split at a named boundary, with definitions, coverage, optional counter-measure and an explicit no-significance/no-causal-claim note. It does not declare winners.

## Export receipts to repository/files

`weval export --workflow <hunting|orchestrate> --out <directory> [--since ISO] [--until ISO]` writes two content-free files into the chosen directory: `<workflow>-receipts.md` (human-readable log, one section per closed root run/round with measures, effort and child summaries) and `<workflow>-receipts.json` (structured receipts + children). Receipts contain only opaque IDs, counts, timings, outcomes, dispositions and recovery/coverage metadata — no letters, message text, briefs, URLs or tool input/output. Export is explicit, not automatic; commit the directory yourself if you want it in git.

## Per-round logs in the owner's vault

On the new Mac, orchestrate sessions also keep one human-readable Markdown log per round in the owner's vault at `/Users/vasyapym/Documents/vasyapym-Vault/03-4_projects/logs/` (naming and contents in that folder's `README.md`). The log records the round's weval ID and boundary receipts alongside brief/reply paths, integration decisions and gates. It is orchestrator/owner-side only: the creative model is never told about weval/evals in a brief or reply.

## Operations

Turn-on/off and full reversion instructions: `docs/operations.md`.

## Tests

```sh
cd ~/Documents/workflow-evals
python3 -m unittest discover -s tests -v
```

Includes task-1 opencode seam tests, foundation lifecycle/idempotency/continuation/corrupt-store tests, hunting and orchestrate adapter slice tests (outcomes, profile/receipt validation, saved-file/capture/repaired/refinement cases, timed continuation/handoff, read-only execution capture), and history-view tests (friction, comparable before/after compare). Python standard library only (3.9+), SQLite.
