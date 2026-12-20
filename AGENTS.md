# Agent instructions

- weval is standalone and is not part of any skill by default. Do not add weval/evals hooks or mentions to `~/Documents/orchestrate` or `~/Documents/hunting` unless the user explicitly asks for a named skill.
- When explicitly asked to add weval to a skill, follow `docs/opt-in-skills.md` (patches in `docs/opt-in/`), run its checks, and commit/push per that skill repo's normal route.
- Keep `docs/opt-in-skills.md` and `docs/opt-in/*.patch` in sync if the adapter contract changes.
