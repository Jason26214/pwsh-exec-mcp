import logging
import logging.handlers
import os
import traceback
from pathlib import Path

from fastmcp import FastMCP

# File-based logging for diagnosing silent MCP disconnects.
# Pairs of REQUEST_IN / REQUEST_OUT help locate whether a drop happened
# inside run_command or above it in the FastMCP / stdio layer.
# See docs/pwsh-exec-spec.md §3.7.
_LOG_DIR = Path(__file__).parent / "logs"
_LOG_DIR.mkdir(parents=True, exist_ok=True)

logger = logging.getLogger("pwsh-exec")
logger.setLevel(logging.INFO)
logger.propagate = False

_handler = logging.handlers.RotatingFileHandler(
    _LOG_DIR / "pwsh-exec.log",
    maxBytes=5 * 1024 * 1024,
    backupCount=2,
    encoding="utf-8",
)
_handler.setFormatter(logging.Formatter("[%(asctime)s] %(levelname)s %(message)s"))
logger.addHandler(_handler)

mcp = FastMCP(name="pwsh-exec")

from tools.run_command import run_command, DEFAULT_WORKING_DIR, _ensure_dir

# Ensure the resolved default working directory exists (config.local.json
# override, or the built-in %TEMP%/pwsh-exec fallback). A bad config falls
# back rather than crashing.
_ensure_dir(DEFAULT_WORKING_DIR)

mcp.tool(name="run_command")(run_command)

if __name__ == "__main__":
    logger.info(f"SERVER_START pid={os.getpid()}")
    try:
        mcp.run()
    except Exception:
        # Top-level catcher so silent crashes leave a traceable record.
        logger.critical(f"FATAL\n{traceback.format_exc()}")
        raise
