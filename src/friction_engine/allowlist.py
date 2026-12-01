"""Allowlist schema: the only payload shape that may ever leave the machine.

No free strings. Every value is a token, a fixed name, or a bucketed count.
"""
from __future__ import annotations

import re

TOKEN_RE = re.compile(r"^tok_[0-9a-f]{12}$")
ACTIONS = ("FOCUS", "EDIT", "COPY", "PASTE", "SEND", "RECEIVE", "QUERY", "CREATE", "MOVE")
PRIMITIVES = ("open-loop", "poll-check", "repeat-sequence", "carry", "re-type",
              "re-query", "relocate", "rebuild", "converge")
COUNT_KEYS = ("runs", "days", "touches", "visits", "repeats", "gap_hours",
              "span_hours", "minutes")
BUCKETS = (0, 1, 2, 3, 5, 10, 20, 50, 100, 200, 500, 1000)
TOP_KEYS = {"v", "primitive", "tokens", "actions", "counts"}


class PayloadRejected(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def bucket(n) -> int:
    """Round a number down to the nearest bucket (negative gives 0)."""
    best = 0
    for b in BUCKETS:
        if n >= b:
            best = b
    return best


def _is_int(x) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def validate_payload(obj) -> None:
    if type(obj) is not dict:
        raise PayloadRejected("payload is not a dict")
    keys = set(obj.keys())
    if any(not isinstance(k, str) for k in keys):
        raise PayloadRejected("non-string key")
    if keys != TOP_KEYS:
        raise PayloadRejected("top-level keys do not match the schema")
    if not _is_int(obj["v"]) or obj["v"] != 1:
        raise PayloadRejected("v must be int 1")
    p = obj["primitive"]
    if type(p) is not str or p not in PRIMITIVES:
        raise PayloadRejected("primitive not in allowlist")
    toks = obj["tokens"]
    if type(toks) is not list or len(toks) > 20:
        raise PayloadRejected("tokens must be a list of at most 20")
    for t in toks:
        if type(t) is not str or not TOKEN_RE.match(t):
            raise PayloadRejected("token has bad format")
    acts = obj["actions"]
    if type(acts) is not list or len(acts) > 10:
        raise PayloadRejected("actions must be a list of at most 10")
    for a in acts:
        if type(a) is not str or a not in ACTIONS:
            raise PayloadRejected("action not in allowlist")
    counts = obj["counts"]
    if type(counts) is not dict:
        raise PayloadRejected("counts must be a dict")
    for k, v in counts.items():
        if type(k) is not str or k not in COUNT_KEYS:
            raise PayloadRejected("count key not in allowlist")
        if not _is_int(v) or v not in BUCKETS:
            raise PayloadRejected("count value not in bucket set")
