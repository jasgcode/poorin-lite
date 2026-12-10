"""Benchmarks of repro's fingerprint encoder, the code every launch runs on every step's config.

Opt in with the profile environment: ``pixi run -e profile bench``. Save a baseline with
``pixi run -e profile bench --benchmark-autosave`` and compare against it with
``pixi run -e profile bench --benchmark-compare --benchmark-compare-fail=mean:10%``.
"""

from dataclasses import dataclass, field

from repro.execution.fingerprint import canonical_json

# Layers in the benchmarked config, roughly the depth of a model with per-layer settings.
LAYERS = 24


@dataclass(frozen=True)
class LayerConfig:
    width: int
    dropout: float
    activation: str


@dataclass(frozen=True)
class TrainConfig:
    seed: int = 0
    learning_rate: float = 3e-4
    weight_decay: float = 0.1
    layers: tuple[LayerConfig, ...] = field(
        default_factory=lambda: tuple(LayerConfig(width=1024, dropout=0.1, activation="gelu") for _ in range(LAYERS))
    )
    data: dict[str, float] = field(default_factory=lambda: {f"source_{i}": 1.0 / 8 for i in range(8)})


def test_canonical_json_of_a_nested_config(benchmark):
    config = TrainConfig()

    encoded = benchmark(canonical_json, config)

    assert encoded == canonical_json(TrainConfig())
