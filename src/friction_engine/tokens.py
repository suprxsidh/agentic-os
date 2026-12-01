"""Deterministic HMAC tokens. Raw strings stay in memory (and the encrypted store)."""
from __future__ import annotations

import hashlib
import hmac
import re

TOKEN_RE = re.compile(r"^tok_[0-9a-f]{12}$")


class Tokenizer:
    def __init__(self, hmac_key: bytes, on_new=None):
        self._key = hmac_key
        self._on_new = on_new
        self._map: dict[str, tuple[str, str]] = {}

    def tok(self, kind: str, raw: str) -> str:
        digest = hmac.new(self._key, (kind + "\0" + raw).encode(),
                          hashlib.sha256).hexdigest()
        t = "tok_" + digest[:12]
        if t not in self._map:
            self._map[t] = (kind, raw)
            if self._on_new:
                self._on_new(t, kind, raw)
        return t

    def lookup(self, tok: str):
        v = self._map.get(tok)
        return v[1] if v else None

    def raw_strings(self) -> set[str]:
        return {raw for _, raw in self._map.values()}

    def load(self, mapping) -> None:
        for t, (kind, raw) in dict(mapping).items():
            self._map[t] = (kind, raw)
