---
date: 2026-12-08
status: adopted
summary: The encoder writes numbers by value, so 1 and 1.0 in a float field (or 0.0 and -0.0) share a fingerprint
---

# 0007. Equal configs share a fingerprint

## Decision

Before encoding a dataclass, `canonical_json` reads each field's declared type and rewrites its
numbers. An int in a field declared `float` (or `float | None`, or inside `tuple[float, ...]`,
`list[float]`, `dict[str, float]`) becomes a float, and `-0.0` becomes `0.0` wherever it appears.
Bools are left alone. A union that declares both `int` and `float` keeps the value as written.
`field_types` moves from `recorded_config.py` to `fingerprint.py`, since the encoder now needs it
and `recorded_config` already imports `fingerprint`.

## Why

[0006](0006-hypothesis-and-crosshair-check-properties.md)'s property tests found that `lr=1` and
`lr=1.0` were equal configs with different fingerprints (`88451ff8` and `0f228244`), as were `0.0`
and `-0.0`. A fingerprint should change when the recipe changes. Rewriting `lr=1.0` as `lr=1`
changes nothing about the run, yet made `repro` refuse the existing calendar output as a changed
recipe. `test_equal_configs_encode_the_same_however_their_floats_are_written` now covers this.

## Alternatives

- Normalize every int to a float: `steps=1` and `steps=1.0` are different recipes when the
  field is an `int`, and the encoder would lose that.
- Leave it: every int written in a float field is a cache miss waiting to happen.
- Reject an int in a float field: stricter, but `lr=1` is ordinary Python and draccus accepts it.

## Cost if wrong

A record whose config holds an int in a float field, or a `-0.0`, now fingerprints differently
than when it was written. Rebuilding it reports drift, which `--accept-drift NAME` keeps.
Reverting is one function in `fingerprint.py`.
