"""Friction engine: finds repeated, high-friction tasks from local activity events.

Rules for every module in this package:
- No imports from agentic_os (the package must be extractable).
- No network code in engine modules. Only friction_engine/sender.py may ever
  hold network code, and it ships disabled.
- Raw personal strings never reach the store: collectors pass them through
  tokens.Tokenizer at capture time.
Spec: docs/superpowers/specs/2026-11-30-friction-engine-ideation.md
"""
