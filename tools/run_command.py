import json
import logging
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Annotated

from pydantic import Field

TRUNCATE_LINES = 500
HEAD_LINES = 250

# Default working directory resolution.
# Precedence (high -> low): the per-call ``working_directory`` argument >
# ``config.local.json`` in the repo root > the built-in %TEMP%/pwsh-exec.
# The config file is git-ignored, so each user can point scratch output
# wherever they like without touching tracked code or leaking the path upstream.
_REPO_ROOT = Path(__file__).resolve().parent.parent
_CONFIG_FILE = _REPO_ROOT / "config.local.json"
_FALLBACK_WORKING_DIR = str(Path(tempfile.gettempdir()) / "pwsh-exec")


def _resolve_default_working_dir(config_path: Path = _CONFIG_FILE) -> str:
    """Return the configured default working directory, else the built-in
    %TEMP%/pwsh-exec fallback. A missing, unreadable, malformed, or key-less
    config file silently falls back -- a broken config must never stop the
    server from starting."""
    try:
        if config_path.is_file():
            data = json.loads(config_path.read_text(encoding="utf-8"))
            value = data.get("default_working_directory")
            if isinstance(value, str) and value.strip():
                return value.strip()
    except (OSError, ValueError):
        pass
    return _FALLBACK_WORKING_DIR


def _ensure_dir(path: str) -> str:
    """Create ``path`` (with parents) if missing; on any OS error fall back to
    the built-in temp dir so a bad config never bricks startup. Returns the
    directory that actually exists."""
    try:
        Path(path).mkdir(parents=True, exist_ok=True)
        return path
    except OSError:
        Path(_FALLBACK_WORKING_DIR).mkdir(parents=True, exist_ok=True)
        return _FALLBACK_WORKING_DIR


DEFAULT_WORKING_DIR = _resolve_default_working_dir()
UTF8_PREAMBLE = (
    "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
    "[Console]::InputEncoding = [System.Text.Encoding]::UTF8; "
    "$OutputEncoding = [System.Text.Encoding]::UTF8; "
    "$env:PYTHONIOENCODING = 'utf-8'; "
)

# Shared logger configured in server.py. When tests import this module
# directly without server.py, the logger has no handlers and log calls
# are no-ops.
logger = logging.getLogger("pwsh-exec")


def _read_user_env() -> dict:
    """Read HKCU\\Environment at call time so User-scope env vars set/changed
    after Claude Desktop startup are still picked up. REG_EXPAND_SZ values
    (e.g. TEMP=%USERPROFILE%\\AppData\\Local\\Temp) are expanded against the
    current process env — winreg itself returns them raw. Windows-only;
    returns empty dict on other platforms or on any failure."""
    if sys.platform != "win32":
        return {}
    try:
        import winreg
        result = {}
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            i = 0
            while True:
                try:
                    name, value, value_type = winreg.EnumValue(key, i)
                    if value_type == winreg.REG_EXPAND_SZ and isinstance(value, str):
                        value = os.path.expandvars(value)
                    result[name] = value
                    i += 1
                except OSError:
                    break
        return result
    except OSError:
        return {}


def _build_env() -> dict:
    """Merge fresh User-scope registry env over the inherited process env.
    PATH gets User entries prepended (deduped); other keys get overridden
    so the freshest User-scope value wins."""
    env = os.environ.copy()
    user_env = _read_user_env()
    if not user_env:
        return env

    # PATH is case-insensitive on Windows; registry key is typically "Path"
    user_path = None
    for k in list(user_env.keys()):
        if k.lower() == "path":
            user_path = user_env.pop(k)
            break

    if user_path:
        existing = env.get("PATH", "") or env.get("Path", "")
        existing_parts = [p for p in existing.split(os.pathsep) if p]
        existing_lower = {p.lower().rstrip("\\") for p in existing_parts}
        new_parts = [
            p for p in user_path.split(os.pathsep)
            if p and p.lower().rstrip("\\") not in existing_lower
        ]
        env["PATH"] = os.pathsep.join(new_parts + existing_parts) if new_parts else existing

    # Other User vars: override with freshest registry value
    for k, v in user_env.items():
        env[k] = v

    return env


def run_command(
    command: str,
    timeout: Annotated[int, Field(description="Timeout in SECONDS (not milliseconds). Integer between 1 and 300.")],
    working_directory: str = DEFAULT_WORKING_DIR,
) -> str:
    """Execute a command in a new PowerShell (pwsh 7) process. Stateless — no state persists between calls.

    NOT for long-running tasks. Hard cap is 300 seconds (5 minutes); there is no background mode.
    Do NOT use for: installers (Ollama, VS, .NET SDK, etc.), large builds, package managers that
    may exceed 5 minutes (npm install on cold cache, pip install torch, etc.), dev servers, or
    anything interactive.
    """
    start_time = time.monotonic()
    logger.info(f"REQUEST_IN command={command!r} timeout={timeout} cwd={working_directory!r}")

    def _log_out(outcome: str) -> None:
        elapsed_ms = int((time.monotonic() - start_time) * 1000)
        logger.info(f"REQUEST_OUT {outcome} elapsed={elapsed_ms}ms")

    if not (1 <= timeout <= 300):
        _log_out("exit_code=param_error")
        return "error: timeout must be between 1 and 300"

    full_command = UTF8_PREAMBLE + command

    try:
        proc = subprocess.Popen(
            ["pwsh", "-NoProfile", "-Command", full_command],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=working_directory,
            env=_build_env(),
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            encoding="utf-8",
            errors="replace",
        )
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)])
            proc.wait()
            _log_out("exit_code=timeout")
            return f"error: timeout after {timeout}s -- process killed\n\n{_diag(start_time)}"

        stdout_section = _format_field("stdout", stdout)
        stderr_section = _format_field("stderr", stderr)
        _log_out(f"exit_code={proc.returncode}")
        return f"exit_code: {proc.returncode}\n\n{stdout_section}\n\n{stderr_section}\n\n{_diag(start_time)}"

    except Exception as e:
        _log_out(f"exit_code=exception error={type(e).__name__}")
        return f"error: {type(e).__name__}: {e}\n\n{_diag(start_time)}"


def _diag(start_time: float) -> str:
    elapsed_ms = int((time.monotonic() - start_time) * 1000)
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return f"[{timestamp} | {elapsed_ms}ms]"


def _truncate(text: str) -> str:
    lines = text.splitlines()
    total = len(lines)
    if total <= TRUNCATE_LINES:
        return text

    omitted = total - TRUNCATE_LINES
    head = "\n".join(lines[:HEAD_LINES])
    tail = "\n".join(lines[-HEAD_LINES:])
    return f"{head}\n--- [{omitted} lines omitted] ---\n{tail}"


def _format_field(name: str, content: str) -> str:
    if not content:
        return f"{name}:\n(empty)"

    lines = content.splitlines()
    total = len(lines)
    if total > TRUNCATE_LINES:
        omitted = total - TRUNCATE_LINES
        body = _truncate(content)
        return f"{name} ({total} lines total -- showing first {HEAD_LINES} + last {HEAD_LINES}, {omitted} lines omitted):\n{body}"

    return f"{name}:\n{content}"
