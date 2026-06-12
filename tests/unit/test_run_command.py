import re
from tools.run_command import run_command, TRUNCATE_LINES, HEAD_LINES


class TestTimeoutValidation:
    def test_timeout_zero(self):
        result = run_command("exit 0", timeout=0)
        assert result == "error: timeout must be between 1 and 300"

    def test_timeout_negative(self):
        result = run_command("exit 0", timeout=-1)
        assert result == "error: timeout must be between 1 and 300"

    def test_timeout_over_limit(self):
        result = run_command("exit 0", timeout=301)
        assert result == "error: timeout must be between 1 and 300"

    def test_timeout_boundary_low(self):
        result = run_command("exit 0", timeout=1)
        assert not result.startswith("error: timeout must be")

    def test_timeout_boundary_high(self):
        result = run_command("exit 0", timeout=300)
        assert not result.startswith("error: timeout must be")


class TestBasicExecution:
    def test_basic_stdout(self):
        result = run_command("Write-Output 'hello'", timeout=10)
        assert "exit_code: 0" in result
        assert "hello" in result
        assert "stderr:\n(empty)" in result

    def test_exit_code_nonzero(self):
        result = run_command("exit 1", timeout=10)
        assert "exit_code: 1" in result

    def test_stderr_output(self):
        result = run_command("Write-Error 'oops'", timeout=10)
        assert "oops" in result
        assert "stderr:" in result

    def test_empty_output(self):
        result = run_command("$null", timeout=10)
        assert "stdout:\n(empty)" in result
        assert "stderr:\n(empty)" in result

    def test_multiline_command(self):
        script = "$a = 'foo'\n$b = 'bar'\nWrite-Output \"$a$b\""
        result = run_command(script, timeout=10)
        assert "exit_code: 0" in result
        assert "foobar" in result


class TestWorkingDirectory:
    def test_working_directory(self, tmp_path):
        result = run_command("(Get-Location).Path", timeout=10, working_directory=str(tmp_path))
        assert "exit_code: 0" in result
        assert str(tmp_path) in result

    def test_default_working_directory(self):
        from tools.run_command import DEFAULT_WORKING_DIR, _ensure_dir
        _ensure_dir(DEFAULT_WORKING_DIR)
        result = run_command("(Get-Location).Path", timeout=10)
        assert "exit_code: 0" in result
        assert DEFAULT_WORKING_DIR in result


class TestEncoding:
    def test_chinese_output(self):
        result = run_command("Write-Output '\u4f60\u597d'", timeout=10)
        assert "exit_code: 0" in result
        assert "\u4f60\u597d" in result

    def test_python_chinese_stdio(self):
        """Python on Chinese Windows defaults sys.stdout.encoding to GBK when
        stdout is a pipe (locale-based, ignores console codepage). Without
        PYTHONIOENCODING=utf-8 in the preamble, Chinese print() output gets
        mangled when read back via UTF-8. Regression for the cp936/UTF-8
        mismatch reported 2026-04-29."""
        result = run_command("python -c \"print('\u4f60\u597d\u4e16\u754c')\"", timeout=10)
        assert "exit_code: 0" in result
        assert "\u4f60\u597d\u4e16\u754c" in result, \
            f"Expected '\u4f60\u597d\u4e16\u754c' in output, got: {result!r}"


class TestTruncation:
    def test_no_truncation(self):
        script = f"1..{TRUNCATE_LINES} | ForEach-Object {{ Write-Output $_ }}"
        result = run_command(script, timeout=30)
        assert "lines omitted" not in result
        assert "exit_code: 0" in result

    def test_truncation_triggered(self):
        total = TRUNCATE_LINES + 1
        script = f"1..{total} | ForEach-Object {{ Write-Output $_ }}"
        result = run_command(script, timeout=30)
        assert f"{total} lines total" in result
        assert "1 lines omitted" in result
        assert "1\n" in result
        assert str(total) in result

    def test_truncation_large(self):
        total = 1000
        script = f"1..{total} | ForEach-Object {{ Write-Output $_ }}"
        result = run_command(script, timeout=30)
        omitted = total - TRUNCATE_LINES
        assert f"{omitted} lines omitted" in result
        assert str(HEAD_LINES) in result

    def test_stderr_truncation_independent(self):
        total = TRUNCATE_LINES + 10
        script = f"1..{total} | ForEach-Object {{ Write-Error $_ }}"
        result = run_command(script, timeout=30)
        assert "lines omitted" in result
        assert "stdout:\n(empty)" in result


class TestTimeout:
    def test_timeout_kills_process(self):
        result = run_command("Start-Sleep 10", timeout=1)
        assert "error: timeout after 1s -- process killed" in result


DIAG_PATTERN = re.compile(r"\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} \| \d+ms\]$")


class TestDiagnosticFooter:
    def test_normal_output_has_footer(self):
        result = run_command("Write-Output 'hello'", timeout=10)
        assert DIAG_PATTERN.search(result)

    def test_timeout_has_footer(self):
        result = run_command("Start-Sleep 10", timeout=1)
        assert DIAG_PATTERN.search(result)

    def test_footer_elapsed_is_positive(self):
        result = run_command("Write-Output 'hello'", timeout=10)
        match = DIAG_PATTERN.search(result)
        assert match
        ms = int(re.search(r"\| (\d+)ms\]", match.group()).group(1))
        assert ms > 0


class TestUserEnvInjection:
    """Verify HKCU\\Environment is merged into child pwsh process env."""

    def test_user_path_reaches_child(self, monkeypatch):
        from tools import run_command as rc
        monkeypatch.setattr(rc, "_read_user_env", lambda: {"Path": r"C:\fake\shim\dir"})
        result = run_command("$env:PATH", timeout=10)
        assert r"C:\fake\shim\dir" in result

    def test_user_var_reaches_child(self, monkeypatch):
        from tools import run_command as rc
        monkeypatch.setattr(rc, "_read_user_env", lambda: {"PWSH_EXEC_TEST_VAR": "marker_xyz"})
        result = run_command("$env:PWSH_EXEC_TEST_VAR", timeout=10)
        assert "marker_xyz" in result

    def test_user_path_deduped(self, monkeypatch):
        """User PATH entry already present in process PATH should not be added again."""
        import os
        from tools import run_command as rc
        existing = os.environ.get("PATH", "").split(os.pathsep)[0]
        if not existing:
            return
        before = os.environ["PATH"].split(os.pathsep).count(existing)
        monkeypatch.setattr(rc, "_read_user_env", lambda: {"Path": existing})
        env = rc._build_env()
        after = env["PATH"].split(os.pathsep).count(existing)
        assert after == before

    def test_build_env_no_user_env(self, monkeypatch):
        """Empty user env should return a copy of process env unchanged."""
        import os
        from tools import run_command as rc
        monkeypatch.setattr(rc, "_read_user_env", lambda: {})
        env = rc._build_env()
        assert env["PATH"] == os.environ.get("PATH", "")

    def test_reg_expand_sz_is_expanded(self, monkeypatch):
        """REG_EXPAND_SZ values (e.g. TEMP=%USERPROFILE%\\...) must be expanded,
        otherwise child processes get literal %VAR% paths and file operations
        end up in nonsense locations. Regression test for the bug where the
        comment claimed 'winreg auto-expands' but it actually doesn't."""
        import os
        import winreg
        from tools import run_command as rc

        class FakeKey:
            def __enter__(self): return self
            def __exit__(self, *a): pass

        fake_entries = [
            ("MY_EXPAND", r"%USERPROFILE%\foo", winreg.REG_EXPAND_SZ),
            ("MY_PLAIN", r"literal_value", winreg.REG_SZ),
        ]

        def fake_enum(key, i):
            if i < len(fake_entries):
                return fake_entries[i]
            raise OSError("end of enumeration")

        monkeypatch.setattr(winreg, "OpenKey", lambda *a, **kw: FakeKey())
        monkeypatch.setattr(winreg, "EnumValue", fake_enum)

        result = rc._read_user_env()

        # REG_EXPAND_SZ must be expanded
        assert "%USERPROFILE%" not in result["MY_EXPAND"], \
            f"REG_EXPAND_SZ not expanded: {result['MY_EXPAND']!r}"
        assert result["MY_EXPAND"] == os.path.join(os.environ["USERPROFILE"], "foo")

        # REG_SZ left alone
        assert result["MY_PLAIN"] == "literal_value"


class TestLogging:
    """Verify REQUEST_IN / REQUEST_OUT event instrumentation (spec §3.7)."""

    def test_success_logs_in_and_out(self, caplog):
        import logging
        with caplog.at_level(logging.INFO, logger="pwsh-exec"):
            run_command("Write-Output 'hi'", timeout=10)
        messages = [r.message for r in caplog.records]
        assert any(m.startswith("REQUEST_IN") for m in messages)
        assert any(m.startswith("REQUEST_OUT exit_code=0") for m in messages)

    def test_request_in_contains_command_timeout_cwd(self, caplog, tmp_path):
        import logging
        with caplog.at_level(logging.INFO, logger="pwsh-exec"):
            run_command("Write-Output 'hi'", timeout=10, working_directory=str(tmp_path))
        in_lines = [r.message for r in caplog.records if r.message.startswith("REQUEST_IN")]
        assert in_lines
        assert "timeout=10" in in_lines[0]
        assert "cwd=" in in_lines[0]
        assert "Write-Output" in in_lines[0]

    def test_param_error_logs_out(self, caplog):
        import logging
        with caplog.at_level(logging.INFO, logger="pwsh-exec"):
            run_command("exit 0", timeout=0)
        messages = [r.message for r in caplog.records]
        assert any(m.startswith("REQUEST_IN") for m in messages)
        assert any(m == "REQUEST_OUT exit_code=param_error elapsed=0ms" or
                   m.startswith("REQUEST_OUT exit_code=param_error") for m in messages)

    def test_timeout_logs_out(self, caplog):
        import logging
        with caplog.at_level(logging.INFO, logger="pwsh-exec"):
            run_command("Start-Sleep 10", timeout=1)
        messages = [r.message for r in caplog.records]
        assert any(m.startswith("REQUEST_OUT exit_code=timeout") for m in messages)

    def test_request_out_has_elapsed_ms(self, caplog):
        import logging
        import re
        with caplog.at_level(logging.INFO, logger="pwsh-exec"):
            run_command("Write-Output 'hi'", timeout=10)
        out_lines = [r.message for r in caplog.records if r.message.startswith("REQUEST_OUT")]
        assert out_lines
        assert re.search(r"elapsed=\d+ms", out_lines[0])


class TestDefaultWorkingDirResolution:
    """config.local.json override + fallback for the default working dir.
    Resolution is a pure function, tested against temp config files so the
    real repo config is never touched."""

    def test_no_config_uses_fallback(self, tmp_path):
        from tools.run_command import _resolve_default_working_dir, _FALLBACK_WORKING_DIR
        assert _resolve_default_working_dir(tmp_path / "config.local.json") == _FALLBACK_WORKING_DIR

    def test_valid_config_overrides(self, tmp_path):
        from tools.run_command import _resolve_default_working_dir
        cfg = tmp_path / "config.local.json"
        cfg.write_text('{"default_working_directory": "D:\\\\custom"}', encoding="utf-8")
        assert _resolve_default_working_dir(cfg) == r"D:\custom"

    def test_malformed_json_falls_back(self, tmp_path):
        from tools.run_command import _resolve_default_working_dir, _FALLBACK_WORKING_DIR
        cfg = tmp_path / "config.local.json"
        cfg.write_text("{ not valid json", encoding="utf-8")
        assert _resolve_default_working_dir(cfg) == _FALLBACK_WORKING_DIR

    def test_missing_key_falls_back(self, tmp_path):
        from tools.run_command import _resolve_default_working_dir, _FALLBACK_WORKING_DIR
        cfg = tmp_path / "config.local.json"
        cfg.write_text('{"something_else": "x"}', encoding="utf-8")
        assert _resolve_default_working_dir(cfg) == _FALLBACK_WORKING_DIR

    def test_empty_value_falls_back(self, tmp_path):
        from tools.run_command import _resolve_default_working_dir, _FALLBACK_WORKING_DIR
        cfg = tmp_path / "config.local.json"
        cfg.write_text('{"default_working_directory": "   "}', encoding="utf-8")
        assert _resolve_default_working_dir(cfg) == _FALLBACK_WORKING_DIR

    def test_fallback_is_temp_subdir(self):
        import os
        import tempfile
        from tools.run_command import _FALLBACK_WORKING_DIR
        assert _FALLBACK_WORKING_DIR == os.path.join(tempfile.gettempdir(), "pwsh-exec")


class TestEnsureDir:
    def test_creates_dir(self, tmp_path):
        from tools.run_command import _ensure_dir
        target = tmp_path / "scratch"
        result = _ensure_dir(str(target))
        assert result == str(target)
        assert target.is_dir()

    def test_bad_path_falls_back(self, tmp_path, monkeypatch):
        """An un-creatable path (dir under an existing file) must fall back to
        the temp dir, not raise -- a broken config can't brick startup."""
        from tools import run_command as rc
        fallback = tmp_path / "fallback"
        monkeypatch.setattr(rc, "_FALLBACK_WORKING_DIR", str(fallback))
        afile = tmp_path / "afile"
        afile.write_text("x", encoding="utf-8")
        result = rc._ensure_dir(str(afile / "nope" / "deeper"))
        assert result == str(fallback)
        assert fallback.is_dir()

