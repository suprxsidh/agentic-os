# Kai Providers: Claude Login Backend and Visible Errors

> **For agentic workers:** Use superpowers:subagent-driven-development. Steps use `- [ ]`.

**Goal:** Kai answers again without an Anthropic API key, by calling `claude -p` (Suprasidh's Claude login). When every model provider fails, the room shows the real reason.

**Spec:** this file. Source: on 2026-11-10 the room said "I could not route that right now." All 3 providers failed: Anthropic 401 (no valid API key; Suprasidh has none), Gemini 503 (busy), NVIDIA 410 (model retired 2026-08-26). Suprasidh has a Gemini key and a Claude login only.

**Tech:** Python (`uv run pytest -q`; CLI tests with `PYTHONPATH=src ~/agentic-os/.venv/bin/python -m pytest tests/test_cli_managers.py tests/test_managers_cli.py -q`), Swift 6 (`swift test` in `meeting-room/`).

## Global constraints

- Branch `kai-providers`, worktree `~/agentic-os-kai-providers`. Stage named files only. Commits end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- Never print, log or commit an API key. Error text must never contain `key=`, `sk-`, `AQ.` or any URL with a query string. Do not read values from `~/agentic-os/.env`. Never run `build-app.sh`.
- EEN (work) projects never reach any provider (already enforced upstream; do not weaken).
- Tests never call a real model, never run a real `claude`, never touch `~/brain`.

## Review focus

| Condition | Expected |
|-----------|----------|
| `claude` missing, times out (60 s), exits non-zero, or prints non-JSON | `ProviderError` with a short plain reason; chain falls through to the next provider |
| Parent env holds `ANTHROPIC_API_KEY` | Not passed to `claude` (allowlist env) |
| Kai hooks in `~/.claude/settings.json` (Stop hook, etc.) | Not run for these calls (`--bare`) |
| All providers fail | `error` text lists each provider and a short reason, no secrets |
| Gemini returns 503 once, then 200 | Chain retries once after 1.5 s and succeeds |

## Task 1: Claude login provider, retry, failure details (Python)

**Files:** create `src/agentic_os/providers/claude_cli_adapter.py`, `tests/test_claude_cli_adapter.py`; modify `src/agentic_os/providers/config.py`, `providers/chain.py`, `providers/__init__.py`, `cli.py` (`_build_chain`) if needed; tests `tests/test_provider_chain.py` (find the existing chain tests).

**Produces:**
```python
class ClaudeCliAdapter:                       # name "claude_cli"
    def __init__(self, config: ProviderConfig, runner=subprocess.run)
    def complete(self, tier: str, system: str, messages: list[ChatMessage]) -> str
ProviderChain.failures: list[tuple[str, str]]   # (provider name, short safe reason), reset on each complete()
def safe_reason(exc: Exception) -> str          # one line, max 120 chars, secrets and URLs removed
```

- [ ] Failing tests: the argv holds `claude`, `-p`, the user text, `--bare`, `--no-session-persistence`, `--output-format json`, `--model haiku` for tier `cheap` and `sonnet` for `smart`, `--system-prompt <system>`, `--max-budget-usd 0.10`, and an empty tool list (`--tools ""` or the closest form `claude --help` shows). The run uses `cwd` = a fresh temp dir, `timeout=60`, `stdin=DEVNULL`, and `env` built from an allowlist (HOME, USER, LOGNAME, SHELL, TMPDIR, LANG, LC_ALL, TERM, PATH with `~/.local/bin` and `/opt/homebrew/bin` first); with `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` and `ANTHROPIC_BASE_URL` set in the parent they are absent. Multi-message input joins as `role: text` lines. Output JSON with `is_error` true or non-zero exit raises `ProviderError` with the CLI's `result` text clipped by `safe_reason`; invalid JSON, timeout and missing binary each raise `ProviderError` with a plain reason. A good run returns the `result` string.
- [ ] `config.py`: `claude_cli` is always available when named in `PROVIDER_ORDER` (no key); default order becomes `claude_cli,gemini,openai_compat`; models from `CLAUDE_CLI_MODEL_CHEAP` (default `haiku`) and `CLAUDE_CLI_MODEL_SMART` (default `sonnet`). `ProviderConfig.api_key` may be empty for it.
- [ ] `chain.py`: record `failures` per provider using `safe_reason`; retry the same adapter once after 1.5 s (use an injectable `sleep`) when the error is a `ProviderError` whose text starts with `HTTP 429`, `HTTP 500`, `HTTP 502`, `HTTP 503` or `HTTP 504` (tests pass a no-op sleep). `safe_reason` drops `key=...` values, any `http(s)://...` URL, and strings starting `sk-` or `AQ.`.
- [ ] Run `uv run pytest tests/test_claude_cli_adapter.py tests/test_provider_chain.py -q`: FAIL, implement, PASS. Full suite with `--continue-on-collection-errors` (known base: 4 failures, 6 EventKit errors). Commit.

## Task 2: Show the reason (Python CLI) and in the room (Swift)

**Files:** modify `src/agentic_os/meeting.py` (`_complete`), `src/agentic_os/cli.py` (`say`, `broadcast`, `kai` verbs), tests; Swift: `Models.swift`, `RoomViewModel.swift`, `MessageRow.swift`, `Engine.swift`, tests.

- [ ] Python: `_complete` keeps its return contract (`""` on failure). When it returns `""` because the chain raised, store the chain's `failures` on the chain object (`chain.failures`); the CLI verbs add `"error": "<provider1>: <reason>; <provider2>: <reason>"` to their JSON when the chain failed and nothing else answered, otherwise `"error": ""`. The room's fixed lines (`ROUTE_FAIL_NOTE`, `NO_ANSWER_LINE`, `FALLBACK_LINE`) stay for old consumers. Tests: a fake chain whose `complete` raises with `failures` set yields `error` text with each provider name; no secret patterns; a successful call gives `error == ""`; JSON keys otherwise unchanged.
- [ ] Swift: decode optional `error` (default `""`) in `KaiReply`, `SayReply` and the broadcast reply. In `submit()`, when `error` is non-empty, append a `.failure` thread message with text `"Models unavailable. <error>"` and `retryText` set to the sent text; the fixed Kai fallback line is not appended in that case. `MessageRow` shows a red chip with a Retry button (disabled while `busy`) that restores the text and calls `submit()`. Tests: decoding with and without `error`; failure path appends one failure message with `retryText`; Retry resubmits the same text once.
- [ ] `swift test` passes; `swift build` has no new warnings. Commit.

## Task 3: Live check (controller)

- [ ] Set `PROVIDER_ORDER=claude_cli,gemini` in `~/agentic-os/.env` (that line only; show the line, not other lines). Run a Kai question through `agentic` with a clean environment like the room app's; confirm an answer and the 0% secrets. Restart `agentd`. Install the app after merge.
