# Adding weval to a skill (opt-in only)

weval is standalone. It is not embedded in the `orchestrate` or `hunting` skills, and those skills do not mention it. Add it to a skill **only on an explicit owner request**, and only to the skill named.

If you are starting a fresh agent session, include the path to this file in the request, for example:

> add weval to the hunting skill per `~/Documents/workflow-evals/docs/opt-in-skills.md`

(or `add weval to the orchestrate skill ...`). A session started inside `~/Documents/workflow-evals` can also find this file from `AGENTS.md` and `README.md`.

The patches in `docs/opt-in/` restore the pre-removal integration tested against the adapters on `main`:

- `orchestrate-evals.patch` — restores the `Evals (default off)` block and boundary clauses in `SKILL.md`, `commands/o-reply.md`, `commands/o-open.md`, `commands/o-brief.md`, and the round-log line in `declarations/machines/new-mac.md`.
- `hunting-evals.patch` — restores the `Evals (default off)` block and eval clauses in `SKILL.md`.

## Hunting

```sh
cd ~/Documents/hunting
git apply --check ~/Documents/workflow-evals/docs/opt-in/hunting-evals.patch
git apply ~/Documents/workflow-evals/docs/opt-in/hunting-evals.patch
git diff
./sync.sh
```

`./sync.sh` commits and pushes the skill repo (its normal route). Confirm `.sync-error` is absent before reporting done.

## Orchestrate

```sh
cd ~/Documents/orchestrate
git apply --check ~/Documents/workflow-evals/docs/opt-in/orchestrate-evals.patch
git apply ~/Documents/workflow-evals/docs/opt-in/orchestrate-evals.patch
python3 ~/.config/opencode/skills/orchestrate/check.py decl
git diff
git add SKILL.md commands/o-open.md commands/o-brief.md commands/o-reply.md declarations/machines/new-mac.md
git commit -m "evals: add weval integration"
/usr/bin/git push origin main
```

Confirm `check.py decl` is green and the repo is clean and synced before reporting done.

## If a patch does not apply cleanly

The skill files changed after the removal; do not force the patch. Read the current skill files and apply the same integration by hand, using:

- `docs/adapters/orchestrate.md` and `docs/adapters/hunting.md` in this repo for the command contract;
- `git -C ~/Documents/orchestrate show e393cc9` (removal of orchestrate integration) and `git -C ~/Documents/hunting show 74e9cfe` (removal of hunting integration) as the exact reference of what was removed.

Keep this doc and the patches in sync if the adapter contract changes.

## Removing again

From the skill repo, reverse-apply the patch (`git apply -R <patch>`), verify `grep -ri weval` finds no skill references, and commit/push via that repo's route.
