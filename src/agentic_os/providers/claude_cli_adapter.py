from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

from . import ChatMessage, ProviderError, ProviderTimeoutError, safe_reason
from .config import ProviderConfig

# Same idea as builds._job_env (copied, not imported: builds pulls in dispatch/managers).
_ENV_KEEP = ("HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "LANG", "LC_ALL", "TERM")
_TIMEOUT_S = 60
_MAX_BUDGET_USD = "0.10"


def _env() -> dict[str, str]:
    """Allowlist env: no provider keys, so claude uses the owner's login."""
    env = {k: os.environ[k] for k in _ENV_KEEP if k in os.environ}
    front = [str(Path.home() / ".local" / "bin"), "/opt/homebrew/bin"]
    env["PATH"] = os.pathsep.join(front + [p for p in os.environ.get("PATH", "").split(os.pathsep) if p])
    return env


class ClaudeCliAdapter:
    """Runs `claude -p` with the owner's login. No API key, no tools, no session saved."""

    def __init__(self, config: ProviderConfig, runner=subprocess.run):
        self._config = config
        self._runner = runner

    def complete(self, tier: str, system: str, messages: list[ChatMessage]) -> str:
        model = self._config.model_smart if tier == "smart" else self._config.model_cheap
        if len(messages) == 1:
            text = messages[0].content
        else:
            text = "\n".join(f"{m.role}: {m.content}" for m in messages)
        argv = [
            "claude", "-p",
            # --bare would skip hooks, but it also stops reading the login ("Not logged in"),
            # so isolate user settings/hooks/plugins/skills/MCP with these instead.
            "--setting-sources", "", "--disable-slash-commands", "--strict-mcp-config",
            "--settings", '{"disableAllHooks":true}',
            "--no-session-persistence",
            "--output-format", "json",
            "--model", model,
            "--system-prompt", system,
            "--max-budget-usd", _MAX_BUDGET_USD,
            "--tools", "",
        ]
        with tempfile.TemporaryDirectory(prefix="kai-claude-") as cwd:
            try:
                proc = self._runner(
                    argv, input=text, cwd=cwd, timeout=_TIMEOUT_S,
                    env=_env(), capture_output=True, text=True,
                )
            except subprocess.TimeoutExpired as exc:
                raise ProviderTimeoutError(f"claude timed out after {_TIMEOUT_S}s") from exc
            except FileNotFoundError as exc:
                raise ProviderError("claude binary not found") from exc
            except OSError as exc:
                raise ProviderError(f"could not run claude: {type(exc).__name__}") from exc
        out = proc.stdout or ""
        try:
            data = json.loads(out)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            if proc.returncode != 0:
                raise ProviderError(safe_reason(ProviderError(
                    f"claude exited {proc.returncode}: {proc.stderr or out}")))
            raise ProviderError("claude output was not valid JSON")
        result = str(data.get("result", ""))
        if data.get("is_error") or proc.returncode != 0:
            raise ProviderError(safe_reason(ProviderError(result or f"claude exited {proc.returncode}")))
        if not result.strip():
            raise ProviderError("claude returned no text")
        return result
