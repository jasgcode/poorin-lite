---
date: 2026-12-08
status: adopted
summary: Dev runs are named by date and daily count, overrides by their values, and no hash is printed
---

# 0003. Dev runs are named by date and daily count, overrides by their values, and no hash is printed

## Decision

- A dev launch's version is its date and its count that day for its label, across
  everyone using the prefix:
  `2026-12-08-dev`, then `2026-12-08-2-dev`; `probe-dev` gives `probe-2026-12-08-dev`. A launch that
  builds claims its version with an atomic `mkdir` under `{prefix}/.claims/` (shared by every user,
  since a dataset at a dev version is not namespaced per user); a plan only
  previews it. The version without `-dev` (`2026-12-08-2`) is what `--resume` and `NAME@REF` take,
  with `latest` and a label as before. The 4-hex token is gone.
- `Overrides.named` writes every value as words (`optimizer=type-muon`), cut to 40 characters, with a
  name past 100 characters ending `,+N-more`. `set-<digest>` names, `Overrides.digest`, and the
  unused `Overrides.run_id` are gone. Two trials whose values read alike are refused by the recipe
  check rather than renamed.
- Fingerprints stay in `.artifact.json` as the drift check's key and are never printed: the plan,
  the runner's log, and drift messages name `name@version` and list changed config values.

## Why

The owner found hashed names hard to follow. A date says when a run happened, sorts, and can be
said aloud; a count per day keeps it short. Fingerprints already have a readable stand-in, the list
of changed values, so printing them added nothing a person could use.

## Alternatives

- Date and time of day (`2026-12-08-0619-dev`): no counter, but longer, and two launches in one
  minute still collide.
- Memorable random words (`calm-otter-dev`): sayable, but neither sorts nor says when.
- A digest suffix only when two names collide: keeps hashes, and still needs the collision check.

## Cost if wrong

Low. Versions are strings in records and paths; going back means restoring the token in
`launch_version` and `DevVersion`. Outputs named under either scheme stay readable by full version.
