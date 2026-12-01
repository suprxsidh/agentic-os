"""Shared output type for all detectors.

A detector is a pure function:
    detect_<primitive>(events: list[Event], now: float, **params) -> list[Finding]
It reads only tokens, actions and times. It holds no domain words (no app,
site or person names) and does no I/O.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from friction_engine.allowlist import bucket

PRIMITIVES = ("open-loop", "poll-check", "repeat-sequence", "carry", "re-type",
              "re-query", "relocate", "rebuild", "converge")
COUNT_KEYS = ("runs", "days", "touches", "visits", "repeats", "gap_hours", "span_hours", "minutes")


@dataclass(frozen=True)
class Finding:
    primitive: str
    score: float
    tokens: tuple = ()            # the tokens that identify the case (actor, object, app, shape)
    actions: tuple = ()           # actions involved, from events.ACTIONS
    counts: dict = field(default_factory=dict)  # keys from COUNT_KEYS, raw numbers
    first_t: float = 0.0
    last_t: float = 0.0

    def __post_init__(self):
        if self.primitive not in PRIMITIVES:
            raise ValueError(f"unknown primitive {self.primitive}")
        bad = set(self.counts) - set(COUNT_KEYS)
        if bad:
            raise ValueError(f"unknown count keys {sorted(bad)}")

    @property
    def key(self) -> str:
        """Stable id of the case, for de-duplication and muting."""
        return self.primitive + ":" + ",".join(sorted(set(self.tokens)))

    def to_payload(self) -> dict:
        """The only form that may ever be proposed to the outbox."""
        return {
            "v": 1,
            "primitive": self.primitive,
            "tokens": list(dict.fromkeys(self.tokens))[:20],
            "actions": list(dict.fromkeys(self.actions))[:10],
            "counts": {k: bucket(int(v)) for k, v in self.counts.items()},
        }
