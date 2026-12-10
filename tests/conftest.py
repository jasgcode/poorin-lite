import pytest
from hypothesis import settings

# `pixi run crosshair` (`--hypothesis-profile=crosshair`) searches each property with CrossHair's solver
# (symbolic execution over z3) in place of random examples. It is slower; the default profile runs
# on every `pixi run check`.
settings.register_profile("crosshair", backend="crosshair", deadline=None)


@pytest.fixture(autouse=True)
def _artifact_prefix(tmp_path_factory, monkeypatch):
    """Every test writes artifacts under its own empty prefix; a test that needs another sets REPRO_PREFIX itself."""
    monkeypatch.setenv("REPRO_PREFIX", str(tmp_path_factory.mktemp("prefix")))
