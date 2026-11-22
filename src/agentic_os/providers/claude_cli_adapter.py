from __future__ import annotations

import json
import os
import selectors
import subprocess
import time
import tempfile
from pathlib import Path

from . import ChatMessage, ProviderError, ProviderTimeoutError, safe_reason
from ..obs import get_logger
from .config import ProviderConfig

# Same idea as builds._job_env (copied, not imported: builds pulls in dispatch/managers).
_ENV_KEEP = ("HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "LANG", "LC_ALL", "TERM")
_TIMEOUT_S = 60


def _timeout_s() -> float:
    try:
        return float(os.environ.get("CLAUDE_CLI_TIMEOUT_S", _TIMEOUT_S))
    except ValueError:
        return _TIMEOUT_S
_MAX_BUDGET_USD = "0.10"


def _env() -> dict[str, str]:
    """Allowlist env: no provider keys, so claude uses the owner's login."""
    env = {k: os.environ[k] for k in _ENV_KEEP if k in os.environ}
    front = [str(Path.home() / ".local" / "bin"), "/opt/homebrew/bin"]
    env["PATH"] = os.pathsep.join(front + [p for p in os.environ.get("PATH", "").split(os.pathsep) if p])
    return env


def _run_until_json(argv, input, cwd, timeout, env, capture_output=True, text=True):
    """Like subprocess.run, but returns as soon as stdout holds one complete JSON value.

    `claude -p` prints its answer, then takes about 1 s more to exit. We stop it once the answer is whole."""
    proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    try:
        proc.stdin.write(input)
        proc.stdin.close()
    except (OSError, ValueError):
        pass
    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ)
    out, deadline = "", time.monotonic() + timeout
    try:
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise subprocess.TimeoutExpired(argv, timeout)
            if not sel.select(min(left, 0.2)):
                if proc.poll() is not None:
                    break
                continue
            chunk = os.read(proc.stdout.fileno(), 65536).decode("utf-8", "replace")
            if not chunk:
                break
            out += chunk
            try:
                json.loads(out)
            except ValueError:
                continue
            proc.kill()  # the answer is whole: do not wait for the slow exit
            return subprocess.CompletedProcess(argv, 0, out, "")
        proc.wait(timeout=max(0.1, deadline - time.monotonic()))
        return subprocess.CompletedProcess(argv, proc.returncode, out, proc.stderr.read() or "")
    except BaseException:
        proc.kill()
        raise
    finally:
        sel.close()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass


class ClaudeCliAdapter:
    """Runs `claude -p` with the owner's login. No API key, no tools, no session saved."""

    def __init__(self, config: ProviderConfig, runner=None, warm=None):
        self._config = config
        self._runner = runner or _run_until_json
        # Warm process: only on the real path (an injected runner means a test), off with CLAUDE_CLI_WARM=0.
        if warm is None and runner is None and os.environ.get("CLAUDE_CLI_WARM", "1") != "0":
            from .claude_warm import shared
            warm = shared()
        self._warm = warm

    def _try_warm(self, model: str, system: str, text: str) -> str | None:
        """The warm answer, or None when the warm path failed (the caller then runs the cold call)."""
        try:
            # a share of the budget, so a stuck warm process leaves time for the cold call
            out = self._warm.ask(model, system, text, _timeout_s() * 0.6)
        except Exception as exc:  # any warm failure: a command must not fail because of it
            get_logger().warning("claude warm path failed, using cold call: %s: %s", type(exc).__name__, exc)
            return None
        return out if out.strip() else None

    def complete(self, tier: str, system: str, messages: list[ChatMessage]) -> str:
        model = self._config.model_smart if tier == "smart" else self._config.model_cheap
        if len(messages) == 1:
            text = messages[0].content
        else:
            text = "\n".join(f"{m.role}: {m.content}" for m in messages)
        if self._warm is not None and tier != "smart" and len(messages) == 1:
            warm_out = self._try_warm(model, system, text)
            if warm_out is not None:
                return warm_out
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
        timeout_s = _timeout_s()
        with tempfile.TemporaryDirectory(prefix="kai-claude-") as cwd:
            try:
                proc = self._runner(
                    argv, input=text, cwd=cwd, timeout=timeout_s,
                    env=_env(), capture_output=True, text=True,
                )
            except subprocess.TimeoutExpired as exc:
                raise ProviderTimeoutError(f"claude timed out after {timeout_s:g}s") from exc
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
