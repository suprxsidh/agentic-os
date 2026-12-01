"""LLM gateway: builds a placeholder-only prompt. Makes NO network call.

The prompt holds the primitive name, bucketed counts and placeholders such as
<PERSON_1>. A leak scan against every raw string in the token map runs on the
final text. Any hit raises Blocked, and only the hit count is logged.
A later build may wire the cloud sender to this, after the audit view is checked.
"""
from __future__ import annotations

import logging

from . import leakscan
from .allowlist import bucket
from .findings import COUNT_KEYS, PRIMITIVES

_log = logging.getLogger("friction_engine.llm_gateway")
_PERSON_KINDS = {"person", "contact", "actor", "name", "sender", "recipient"}


class Blocked(Exception):
    """Prompt refused. The message holds a count, never a string."""


def _check(text: str, raws) -> None:
    hits = leakscan.scan(text, list(raws))
    if hits:
        _log.warning("gateway blocked prompt: %d leak hit(s)", len(hits))
        raise Blocked(f"{len(hits)} leak hit(s)")


def prepare(summary: dict, mapping: dict | None = None) -> str:
    """summary: {"primitive", "counts", "tokens"}. mapping: tok -> (kind, raw).

    If mapping is None the local token map is loaded from the encrypted store.
    """
    if mapping is None:
        from .present import load_token_map
        mapping = load_token_map()
    raws = {v[1] for v in mapping.values() if v and isinstance(v[1], str)}
    prim = summary.get("primitive")
    if prim not in PRIMITIVES:
        _log.warning("gateway blocked prompt: unknown primitive")
        raise Blocked("1 leak hit(s)")
    counts = []
    for k in COUNT_KEYS:
        if k in (summary.get("counts") or {}):
            try:
                counts.append(f"{k}={bucket(int(summary['counts'][k]))}")
            except (TypeError, ValueError):
                continue
    places: dict[str, str] = {}
    n = {"PERSON": 0, "ITEM": 0}
    for t in summary.get("tokens") or []:
        if t in places:
            continue
        kind = str((mapping.get(t) or ("", ""))[0]).lower()
        label = "PERSON" if kind in _PERSON_KINDS else "ITEM"
        n[label] += 1
        places[t] = f"<{label}_{sum(n.values())}>"
    text = (f"Pattern: {prim}. Counts: {', '.join(counts) or 'none'}. "
            f"Involves: {', '.join(places.values()) or 'none'}.")
    _check(text, raws)
    return text
