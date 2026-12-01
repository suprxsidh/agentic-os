"""Event record. Free text is never allowed: only tokens."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

ACTIONS = frozenset({"FOCUS", "EDIT", "COPY", "PASTE", "SEND", "RECEIVE",
                     "QUERY", "CREATE", "MOVE"})
_TOK = re.compile(r"^tok_[0-9a-f]{12}$")
_SRC = re.compile(r"^[a-z_]{1,20}$")


class InvalidEvent(ValueError):
    pass


@dataclass(frozen=True)
class Event:
    t: float
    app: str
    action: str
    source: str
    object: str | None = None
    actor: str | None = None
    shape: str | None = None
    dwell: float | None = None
    value: str | None = None

    def validate(self) -> None:
        if isinstance(self.t, bool) or not isinstance(self.t, (int, float)):
            raise InvalidEvent("t must be a number")
        if self.action not in ACTIONS:
            raise InvalidEvent(f"bad action: {self.action!r}")
        if not isinstance(self.source, str) or not _SRC.match(self.source):
            raise InvalidEvent("bad source label")
        if not isinstance(self.app, str) or not _TOK.match(self.app):
            raise InvalidEvent("app must be a token")
        for f in ("object", "actor", "shape", "value"):
            v = getattr(self, f)
            if v is not None and (not isinstance(v, str) or not _TOK.match(v)):
                raise InvalidEvent(f"{f} must be a token or None")
        if self.dwell is not None and (isinstance(self.dwell, bool)
                or not isinstance(self.dwell, (int, float))):
            raise InvalidEvent("dwell must be a number or None")

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Event":
        try:
            return cls(**d)
        except TypeError as e:
            raise InvalidEvent(str(e)) from e
