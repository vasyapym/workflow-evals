# Adding weval to a skill (opt-in only)

weval is standalone. Both the `orchestrate` and `hunting` skills currently ship without weval and do not mention it. Add it to a skill **only on an explicit owner request**, and only to the skill named.

If you are starting a fresh agent session, include the path to this file in the request, for example:

> add weval to the hunting skill per `~/Documents/workflow-evals/docs/opt-in-skills.md`

A session started inside `~/Documents/workflow-evals` can also find this file from `AGENTS.md` and `README.md`.

## Hunting

`docs/opt-in/hunting-evals.patch` restores the pre-removal hunting integration: the `Evals (default off)` block and eval clauses in `SKILL.md`. It is the remaining applicable restoration patch.

```sh
cd ~/Documents/hunting
git apply --check ~/Documents/workflow-evals/docs/opt-in/hunting-evals.patch
git apply ~/Documents/workflow-evals/docs/opt-in/hunting-evals.patch
git diff
./sync.sh
```

`./sync.sh` commits and pushes the skill repo (its normal route). Confirm `.sync-error` is absent before reporting done.

## Orchestrate

There is no orchestrate patch. Any future orchestrate integration requires an explicit owner request and fresh text written against the then-current five-command adapter (`open`, `handover`, `resolve`, `suspend`, `close`) in `docs/adapters/orchestrate.md`, with the normative definition in `docs/orchestrate-v2.md`. Do not restore the old pre-removal integration: it used the retired `receive`, `authority` and `dispose` commands.

## If a patch does not apply cleanly

The skill files changed after the removal; do not force the patch. Read the current skill files and apply the same integration by hand, using:

- `docs/adapters/hunting.md` in this repo for the hunting command contract;
- `docs/adapters/orchestrate.md` and `docs/orchestrate-v2.md` for any future orchestrate integration;
- `git -C ~/Documents/hunting show 74e9cfe` (removal of hunting integration) as the exact reference of what was removed.

Keep this doc and remaining applicable patches in sync if the adapter contract changes.

## Removing again

From the skill repo, reverse-apply the patch (`git apply -R <patch>`), verify `grep -ri weval` finds no skill references, and commit/push via that repo's route.
