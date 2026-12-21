# Operations: turn evals on/off and reversion

## Turn on / off

```sh
weval enable hunting          # future hunting runs: on by default
weval enable orchestrate      # future orchestrate rounds: on by default
weval disable hunting         # future hunting runs: off by default
weval disable orchestrate     # future orchestrate rounds: off by default
weval status                  # defaults, store path, live continuations
```

- Per invocation: pass `--on` or `--off` to `weval hunting open` / `weval orchestrate open` (or to the generic `weval open`). `--off` on new work writes nothing; on a live enabled continuation it stops/releases that continuation as partially observed so a later unrelated invocation cannot revive it.
- Precedence: `--off` → `--on` → live enabled continuation matching the locator → workflow default → off.
- `disable` changes the default for future work. An already-live continuation keeps running until closed/stopped. To end live units now:

```sh
weval open-items
weval stop --unit <unit_id> --key revoke-<unit_id>
```

- When off, the skills make no eval writes/scans/prompts; workflow tools and artifacts are unchanged. Nothing needs to be migrated or rolled back.
- To keep a content-free log in git/files: `weval export --workflow hunting --out <dir>` / `weval export --workflow orchestrate --out <dir>` (writes `<workflow>-receipts.md` and `.json`; explicit, not automatic; commit the directory yourself if desired).
- No finalization command exists. Effort on a closed v2 orchestrate round can be reread read-only with `weval report <round> --opencode-db <path>`; it never modifies the stored close receipt or execution facts and is never called automatically by the workflow.

## Full reversion (remove the eval hooks)

1. Turn off and stop live units: run the three commands above (or let units close normally).
2. Remove the skill hooks:
   - orchestrate: `/usr/bin/git -C ~/Documents/orchestrate revert 62b6f68 && /usr/bin/git -C ~/Documents/orchestrate push origin main`
   - hunting: `cd ~/Documents/hunting && git revert ac4385d 24ad60c b9f759b && ./sync.sh`
     (the three auto-sync commits that added the evals line plus accompanying doc trims; reverting them restores the original `SKILL.md`)
   - or manually delete the `## Evals (default off)` section from `hunting/SKILL.md` and `orchestrate/SKILL.md`, and the `Evals enabled:` lines in `orchestrate/commands/o-open.md`, `o-brief.md`, `o-reply.md`; then sync/push each repo.
3. Optional cleanup of local measurement data and tool:

```sh
rm -rf ~/.config/workflow-evals ~/.local/share/workflow-evals
rm -f ~/.local/bin/weval
```

The `~/Documents/workflow-evals` repository may stay or be removed. No workflow tool, ledger, record artifact or claims-log format was ever changed by evals.
