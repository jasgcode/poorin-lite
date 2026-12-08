---
date: 2026-12-08
status: adopted
summary: Hypothesis property tests guard the fingerprint; a crosshair profile runs them under a solver
---

# 0006. Hypothesis checks properties, with CrossHair as an optional solver backend

## Decision

`hypothesis` and `hypothesis-crosshair` are dev dependencies.
`tests/execution/test_fingerprint_properties.py` checks the encoder and decoder over generated
configs: a recorded config decodes back to itself, unequal configs encode differently, and a set or
mapping encodes the same in any order. `uv run pytest` runs them with random examples. The
`crosshair` profile in `tests/conftest.py` runs them with CrossHair's symbolic search over z3:

```bash
uv run pytest --hypothesis-profile=crosshair --timeout=0 tests/execution/test_fingerprint_properties.py
```

## Why

Whether a cached output is reused depends on the fingerprint. Two configs that differ yet encode
the same would serve the wrong output, and a recorded config that decodes to something else would
evaluate the wrong recipe. Example tests cover the cases someone thought of; generated configs
cover combinations of floats, choice types, timedeltas, optionals, and tuples that nobody listed.
CrossHair searches for a counterexample with a solver instead of sampling one. It runs through the
same tests, so it adds no second way of writing them.

Writing the tests found that the converse does not hold. In a float field, `1` and `1.0` are equal
yet fingerprint differently (`88451ff8` and `0f228244`), as do `0.0` and `-0.0`. So rewriting
`lr=1.0` as `lr=1` makes an existing calendar output look like a changed recipe. That is left as is
here: normalizing it would change existing fingerprints, and needs its own decision.

## Alternatives

- More example tests: they only check the cases someone wrote down.
- CrossHair alone (`crosshair check` on contracts): needs contracts written in a second style, and
  handles I/O-bound code poorly. As a Hypothesis backend it reuses the property tests.
- CrossHair on every `uv run pytest`: about 100 s for four properties, against 0.3 s at random.

## Cost if wrong

Low. Removing it means deleting the test file, the profile, and the two dev dependencies.
