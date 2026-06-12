import pytest

from pwsh_exec.run_command import DEFAULT_WORKING_DIR, _ensure_dir


@pytest.fixture(scope="session", autouse=True)
def _ensure_default_working_dir():
    """server.py creates the default working directory at startup; tests that
    call run_command without an explicit working_directory need the same
    precondition."""
    _ensure_dir(DEFAULT_WORKING_DIR)
