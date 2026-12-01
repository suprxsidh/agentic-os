"""Leak scanner: checks outgoing text for raw private strings and PII shapes.

Findings never contain the matched value.
"""
from __future__ import annotations

import re

_TOKEN = re.compile(r"tok_[0-9a-f]{12}")
_TLDS = ("com|org|net|io|co|edu|gov|app|dev|ai|me|in|uk|de|us|info|biz|xyz|ly|tv|"
         "fr|jp|cn|ru|ca|au|ch|nl|se|es|it|sh|cc|to|so|gg|fm|ws|mil|int|tech|online|site")
_RULES = [
    ("email", re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)+")),
    ("unix path", re.compile(r"(/Users/|/home/|~/|/private/|/Volumes/)", re.I)),
    ("url or domain", re.compile(
        r"(https?://|ftp://|\bwww\.|\b[a-z0-9][a-z0-9\-]*(\.[a-z0-9\-]+)*\.(?:%s)\b)" % _TLDS, re.I)),
    ("ipv4", re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")),
]
_PHONE_CAND = re.compile(r"\+?\d[\d \-]*\d|\d")


class Leak(Exception):
    def __init__(self, findings):
        super().__init__("; ".join(findings))
        self.findings = list(findings)


def scan(text: str, raw_strings) -> list:
    findings = []
    low = text.lower()
    for k, raw in enumerate(raw_strings or []):
        if isinstance(raw, str) and len(raw) >= 4 and raw.lower() in low:
            findings.append(f"raw string #{k}: found in text")
    stripped = _TOKEN.sub(" ", text)
    for name, rx in _RULES:
        if rx.search(stripped):
            findings.append(f"rule {name}: matched")
    for m in _PHONE_CAND.finditer(stripped):
        if sum(c.isdigit() for c in m.group()) >= 7:
            findings.append("rule phone: matched")
            break
    return findings


def assert_clean(text: str, raw_strings) -> None:
    f = scan(text, raw_strings)
    if f:
        raise Leak(f)
