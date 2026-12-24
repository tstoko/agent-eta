"""What an integration can observe (TECHNICAL_SPEC.md §2).

An integration never implies a field that is not listed here, and lists what it cannot see.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

#: The capability names of the source adapter interface.
CAPABILITY_NAMES: Final = (
    "model_identity",
    "run_start",
    "run_finish",
    "tool_spans",
    "agent_spans",
    "dependencies",
    "tokens",
    "costs",
)


@dataclass(frozen=True)
class Capabilities:
    source: str
    #: Names from ``CAPABILITY_NAMES``. Some depend on what the source records; see ``conditions``.
    observes: frozenset[str]
    conditions: tuple[str, ...] = ()
    cannot: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        unknown = self.observes - set(CAPABILITY_NAMES)
        if unknown:
            raise ValueError(f"unknown capabilities: {sorted(unknown)}")
