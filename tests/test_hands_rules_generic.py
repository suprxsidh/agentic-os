"""M6/M7: RULES must teach behaviour with made-up examples, never copy an eval case word for word."""
import json
from pathlib import Path

from agentic_os import hands

CASES = json.loads((Path(__file__).resolve().parents[1] / "scripts" / "hands_eval_cases.json").read_text())


def test_rules_do_not_quote_eval_phrases():
    rules = hands.RULES.lower()
    quoted = [c["id"] for c in CASES if len(c["say"].split()) >= 3 and c["say"].lower().rstrip(".") in rules]
    assert quoted == []


def test_rules_keep_ask_path_for_unmappable_short_phrases():
    assert "keep the ask path" in hands.RULES
    assert "never none and never a question" not in hands.RULES


def test_new_generalisation_cases_exist_with_unique_ids():
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids))
    new = [c for c in CASES if c["id"].startswith("n") and c["id"][1:].isdigit()]
    assert len(new) >= 10
    assert any(c["expect"].get("or_none") for c in new)  # M7: a non-media phrase may be a question or none
