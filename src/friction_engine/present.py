"""Local presenter. Runs on the Mac, outside the engine sandbox.

Shows real details to the user on his own device. No network code, no network
imports. A resolved real string goes only to the local notification, never to
a file, a log, the store or stdout. Unknown tokens fall back to the generic text.
"""
from __future__ import annotations

from .offers import offer_id, offer_text, osascript_notify, with_id

_TAIL = " Open the audit view?"


def load_token_map() -> dict:
    """tok -> (kind, raw). Read-only from the encrypted store; empty if no store.

    The key comes from the Keychain (keys.py). The map stays in memory only.
    """
    from . import paths
    db = paths.data_dir() / "events.db"
    if not db.exists():
        return {}
    from .keys import load_or_create_key
    from .store import Store
    st = Store(db, load_or_create_key("store"))
    try:
        return dict(st.load_tokens())
    finally:
        st.close()


def _num(counts: dict, *keys) -> int:
    for k in keys:
        if k in counts:
            try:
                return int(counts[k])
            except (TypeError, ValueError):
                pass
    return 0


def detailed_text(payload: dict, mapping: dict):
    """Detailed sentence, or None if any shown token cannot be resolved."""
    toks = list(payload.get("tokens") or [])[:2]
    if not toks:
        return None
    names = []
    for t in toks:
        v = mapping.get(t)
        if not v or not v[1]:
            return None
        names.append(v[1])
    who = " and ".join(names)
    prim = payload.get("primitive", "")
    c = payload.get("counts") or {}
    if prim in ("open-loop", "poll-check"):
        return (f"You have waited about {_num(c, 'gap_hours', 'span_hours')} h on {who} "
                f"after {_num(c, 'touches', 'visits', 'repeats')} touches.")
    base = offer_text(prim, c).removesuffix(_TAIL).rstrip(".")
    return f"{base}, involving {who}."


def present(key: str, payload: dict, mapping: dict, notify_fn=None) -> str:
    """Send the detailed (or generic) text to the local notification. Returns nothing real.

    The return value is "detailed" or "generic". The resolved text is never returned.
    """
    notify = notify_fn or osascript_notify
    text = detailed_text(payload, mapping)
    kind = "detailed"
    if text is None:
        kind = "generic"
        text = offer_text(payload.get("primitive", ""), payload.get("counts") or {})
    else:
        text += _TAIL
    notify(with_id(text, key))
    return kind


__all__ = ["present", "detailed_text", "load_token_map", "offer_id"]
