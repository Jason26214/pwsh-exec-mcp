import logging
import logging.handlers
import os
import tempfile
import traceback
from pathlib import Path

from fastmcp import FastMCP

from pwsh_exec import __version__
from pwsh_exec.run_command import run_command, DEFAULT_WORKING_DIR, _ensure_dir

# File-based logging for diagnosing silent MCP disconnects.
# Pairs of REQUEST_IN / REQUEST_OUT help locate whether a drop happened
# inside run_command or above it in the FastMCP / stdio layer. Logs go to a
# per-user writable location, never into the installed package directory.
logger = logging.getLogger("pwsh-exec")
logger.setLevel(logging.INFO)
logger.propagate = False

try:
    _log_dir = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "pwsh-exec" / "logs"
    _log_dir.mkdir(parents=True, exist_ok=True)
    _handler = logging.handlers.RotatingFileHandler(
        _log_dir / "pwsh-exec.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=2,
        encoding="utf-8",
    )
    _handler.setFormatter(logging.Formatter("[%(asctime)s] %(levelname)s %(message)s"))
    logger.addHandler(_handler)
except OSError:
    # Never let a logging-setup failure stop the server from starting.
    logger.addHandler(logging.NullHandler())

# Ensure the resolved default working directory exists (PWSH_EXEC_DEFAULT_DIR
# override, or the built-in %TEMP%/pwsh-exec fallback). A bad value falls back.
_ensure_dir(DEFAULT_WORKING_DIR)

mcp = FastMCP(name="pwsh-exec", version=__version__)
mcp.tool(name="run_command")(run_command)


def main() -> None:
    logger.info(f"SERVER_START pid={os.getpid()}")
    try:
        mcp.run()
    except Exception:
        # Top-level catcher so silent crashes leave a traceable record.
        logger.critical(f"FATAL\n{traceback.format_exc()}")
        raise


if __name__ == "__main__":
    main()
