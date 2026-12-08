"""Properties of the fingerprint encoder and the decoder that reads it back, over generated configs.

The example tests in ``test_fingerprint.py`` and ``test_recorded_config.py`` pin specific
encodings; these check the rules every config must obey. Configs encode to the same bytes exactly
when they are equal, a set or mapping encodes the same in any order, and a recorded config decodes
back to the one that was recorded. Run them under CrossHair's solver with
``--hypothesis-profile=crosshair``.
"""

import dataclasses
import json
import math
from datetime import timedelta

from hypothesis import assume, given
from hypothesis import strategies as st

from repro.execution.fingerprint import canonical_json
from repro.execution.recorded_config import decode_recorded
from tests.choice_configs import AdamConfig, MuonConfig, OptimizerConfig, SgdConfig

# Integers above this lose precision as floats, so an int there is not equal to its float spelling.
EXACT_FLOAT_INT = 2**53


@dataclasses.dataclass(frozen=True)
class Probe:
    lr: float
    steps: int
    name: str
    interval: timedelta
    optimizer: OptimizerConfig
    warmup: int | None
    warmup_ratio: float | None
    tags: tuple[str, ...]
    weights: tuple[float, ...]


floats = st.floats(allow_nan=False, allow_infinity=False) | st.integers(-1000, 1000).map(float)
optimizers = st.one_of(
    st.builds(AdamConfig, learning_rate=floats, weight_decay=floats, beta1=floats, beta2=floats),
    st.builds(MuonConfig, learning_rate=floats, weight_decay=floats, momentum=floats),
    st.builds(SgdConfig, learning_rate=floats, weight_decay=floats, momentum=floats),
)
probes = st.builds(
    Probe,
    lr=floats,
    steps=st.integers(),
    name=st.text(),
    interval=st.timedeltas(),
    optimizer=optimizers,
    warmup=st.none() | st.integers(min_value=0),
    warmup_ratio=st.none() | floats,
    tags=st.lists(st.text()).map(tuple),
    weights=st.lists(floats).map(tuple),
)


def _respelled(x: float) -> float:
    """An equal value written another way: an integral float as an int, a zero with the other sign."""
    if x == 0:
        return math.copysign(0.0, -math.copysign(1.0, x))
    if x.is_integer() and abs(x) < EXACT_FLOAT_INT:
        return int(x)
    return x


def _respelled_probe(probe: Probe) -> Probe:
    optimizer = dataclasses.replace(probe.optimizer, learning_rate=_respelled(probe.optimizer.learning_rate))
    return dataclasses.replace(
        probe,
        lr=_respelled(probe.lr),
        optimizer=optimizer,
        warmup_ratio=None if probe.warmup_ratio is None else _respelled(probe.warmup_ratio),
        weights=tuple(_respelled(w) for w in probe.weights),
    )


@given(probes)
def test_a_recorded_config_decodes_to_the_config_that_was_recorded(probe):
    assert decode_recorded(Probe, json.loads(canonical_json(probe))) == probe


@given(probes)
def test_equal_configs_encode_the_same_however_their_floats_are_written(probe):
    respelled = _respelled_probe(probe)
    assert respelled == probe
    assert canonical_json(respelled) == canonical_json(probe)


@given(probes, probes)
def test_unequal_configs_encode_differently(a, b):
    assume(a != b)
    assert canonical_json(a) != canonical_json(b)


@given(st.lists(st.text() | st.integers(), unique=True))
def test_a_set_encodes_the_same_whatever_order_it_was_built_in(members):
    assert canonical_json(frozenset(members)) == canonical_json(frozenset(reversed(members)))


@given(st.dictionaries(st.text(), st.integers()))
def test_a_mapping_encodes_the_same_whatever_order_its_keys_were_inserted_in(mapping):
    reversed_mapping = dict(reversed(mapping.items()))
    assert canonical_json(mapping) == canonical_json(reversed_mapping)
