# Copyright The Marin Authors
# SPDX-License-Identifier: Apache-2.0

"""Typed dotted-path overrides of an experiment's config, from ``--set`` and ``--sweep``.

``repro.experiment.cli`` parses the command line into one :class:`Overrides` per trial and passes
it to the experiment, which applies it inside ``build_config`` (so the fingerprint sees it) and
names its artifact with :meth:`Overrides.named`. A value is YAML decoded by draccus against the
field's annotated type, so union fields and draccus registries (``optimizer={type: muon}``) decode
as they do in any draccus config.
"""

import dataclasses
import difflib
import itertools
import re
from dataclasses import dataclass, field
from typing import Any, TypeVar

import draccus
import yaml
from draccus.cfgparsing import parse_string
from draccus.utils import ParsingError

from repro.execution.lazy import StepContext
from repro.execution.recorded_config import field_types

T = TypeVar("T")


# Characters a value keeps in an artifact's name; a run of any others becomes one "-".
_UNSAFE_RUN = re.compile(r"[^A-Za-z0-9_.+-]+")
_UNSAFE_ENDS = re.compile(r"^[^A-Za-z0-9_.+-]+|[^A-Za-z0-9_.+-]+$")
MAX_VALUE_LENGTH = 40
MAX_SUFFIX_LENGTH = 100


class OverrideError(ValueError):
    """A ``--set`` or ``--sweep`` value that cannot apply to the experiment's config."""


def _normalized(text: str) -> str:
    """``text`` in one spelling when it reads as a number or a boolean, so ``1e-3`` and ``0.001`` name
    the same artifact and ``010`` is named for the 8 it decodes to.

    YAML reads the value first, as the field will. YAML 1.1 reads ``1e-3`` (no dot) as a string,
    which Python's ``float`` then reads, as draccus does for a float field. A quoted string keeps
    its quotes: YAML strips them, so ``'010'`` reaches a ``str`` field as ``010``, not as 10. Any
    other value, or text YAML cannot read, keeps its text.
    """
    try:
        value = parse_string(text)
    except yaml.YAMLError:
        return text.strip()
    if isinstance(value, bool | int | float):
        return repr(value)
    # A string equal to its text was unquoted.
    if value == text.strip():
        for parse in (int, float):
            try:
                return repr(parse(value))
            except ValueError:
                continue
    return text.strip()


@dataclass(frozen=True)
class Override:
    """One ``PATH=VALUE``: a dotted path into the config and its YAML value as typed."""

    path: tuple[str, ...]
    text: str

    @classmethod
    def parse(cls, item: str) -> "Override":
        """Split ``PATH=VALUE`` at the first ``=``; the path is dotted identifiers."""
        key, sep, text = item.partition("=")
        path = tuple(key.split("."))
        if not sep or not all(segment.isidentifier() for segment in path):
            raise OverrideError(f"{item!r} is not PATH=VALUE with a dotted path of field names")
        return cls(path, text)

    @property
    def label(self) -> str:
        """``path=value`` as an artifact's name shows it: the value in one spelling, as a slug."""
        value = _UNSAFE_RUN.sub("-", _UNSAFE_ENDS.sub("", _normalized(self.text)))
        return f"{'.'.join(self.path)}={value[:MAX_VALUE_LENGTH]}"


@dataclass(frozen=True)
class Overrides:
    """One trial's field overrides. ``apply`` runs inside ``build_config``, so the fingerprint sees them."""

    items: tuple[Override, ...] = ()
    # Paths apply() consumed, for the unapplied-override check. Instrumentation only: mutating the
    # set on a frozen instance is allowed (compare=False, init=False).
    _applied: set[tuple[str, ...]] = field(default_factory=set, init=False, compare=False, repr=False)

    def __post_init__(self) -> None:
        # Sorted paths put a path before every path beneath it. Overlapping overrides would apply in
        # command-line order, while the trial's name sorts them.
        paths = sorted(item.path for item in self.items)
        overlaps = [
            f"{'.'.join(outer)} and {'.'.join(inner)}"
            for outer, inner in itertools.combinations(paths, 2)
            if inner[: len(outer)] == outer
        ]
        if overlaps:
            raise OverrideError(f"one trial sets a field and the same field or one beneath it: {'; '.join(overlaps)}")

    def apply(self, ctx: StepContext, config: T) -> T:
        """``config`` with every override decoded into place."""
        for item in self.items:
            config = _replace_at(ctx, config, item, item.path)
            self._applied.add(item.path)
        return config

    def unapplied(self) -> list[str]:
        """Paths ``apply`` never consumed: the experiment ignored its overrides."""
        return sorted(".".join(item.path) for item in self.items if item.path not in self._applied)

    def named(self, name: str) -> str:
        """``name``, or ``name/<overrides>`` with each value as words (``lr=0.01,optimizer=type-muon``).

        A suffix longer than :data:`MAX_SUFFIX_LENGTH` keeps whole overrides and ends ``,+N-more``.
        Two trials whose values read alike share a name; the recipe check refuses that rather than
        let one reuse the other's output.
        """
        if not self.items:
            return name
        labels = sorted(item.label for item in self.items)
        for kept in range(len(labels), 0, -1):
            rest = len(labels) - kept
            suffix = ",".join(labels[:kept]) + (f",+{rest}-more" if rest else "")
            if len(suffix) <= MAX_SUFFIX_LENGTH:
                return f"{name}/{suffix}"
        return f"{name}/{labels[0][:MAX_SUFFIX_LENGTH]}"


def _replace_at(ctx: StepContext, obj: Any, item: Override, path: tuple[str, ...]) -> Any:
    """``obj`` with ``item``'s value at ``path`` (the rest of ``item.path`` below ``obj``)."""
    full = ".".join(item.path)
    head, *rest = path
    if not dataclasses.is_dataclass(obj) or isinstance(obj, type):
        raise OverrideError(f"{full}: reaches a {type(obj).__name__}, which is not a dataclass with fields")
    names = [f.name for f in dataclasses.fields(obj)]
    if head not in names:
        close = difflib.get_close_matches(head, names, n=3)
        hint = f"; did you mean {', '.join(close)}?" if close else ""
        raise OverrideError(f"{full}: {type(obj).__name__} has no field {head!r}{hint}")
    current = getattr(obj, head)
    if ctx.is_context_value(current):
        raise OverrideError(
            f"{full}: its value comes from the step context ({current}), so it is not part of the recipe"
        )
    if rest:
        return dataclasses.replace(obj, **{head: _replace_at(ctx, current, item, tuple(rest))})
    field_type = field_types(type(obj))[head]
    try:
        value = draccus.decode(field_type, parse_string(item.text))
    except (yaml.YAMLError, ParsingError) as e:
        raise OverrideError(f"{full}={item.text}: {e}") from e
    return dataclasses.replace(obj, **{head: value})
