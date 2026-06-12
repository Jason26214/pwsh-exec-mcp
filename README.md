# pwsh-exec

![version](https://img.shields.io/badge/version-1.0.0-blue)
![license](https://img.shields.io/badge/license-MIT-green)
![python](https://img.shields.io/badge/python-3.11%2B-blue)
![platform](https://img.shields.io/badge/platform-Windows-blue)
![PowerShell](https://img.shields.io/badge/PowerShell-7-5391FE)

> A minimal, transparent PowerShell 7 MCP for Windows — one tool: run a command, get raw exit code / stdout / stderr back.

**pwsh-exec** is a minimal, transparent PowerShell 7 MCP server for Windows. It exposes a single tool, `run_command`, that runs a command in a fresh `pwsh` process and returns the raw `exit_code`, `stdout`, and `stderr` — nothing parsed, filtered, or reformatted.

- **One tool, three inputs** — `command`, `timeout` (seconds), optional `working_directory`.
- **Transparent** — exit code + stdout + stderr returned verbatim, errors and all.
- **Stateless** — every call is a new process; no session state persists.
- **Bounded** — 1–300 s timeout per call; on timeout the whole process tree is killed.
- **Windows-hardened** — UTF-8 output on any locale, PATH read fresh from the registry, no stdin hangs.
- **Not for** — persistent shells, admin-elevated tasks, or long-running / background jobs.

It gives any AI agent on Windows a real terminal: you send a command, you get back exactly what the terminal produced.

## Status — stable & complete

Feature-complete and stable. One tool, a frozen **v1.0.0** API, **40 passing tests**, in daily use driving real agent work since **April 2026** with no known bugs. Reproducible bugs get fixed; the scope stays intentionally small — it does one thing.

## Requirements

- **Windows**
- **PowerShell 7** (`pwsh`) on `PATH` — this is the modern cross-platform PowerShell, **not** the built-in Windows PowerShell 5.1 (`powershell.exe`). Install it via `winget install Microsoft.PowerShell` or from the [official install guide](https://learn.microsoft.com/powershell/scripting/install/installing-powershell-on-windows).
- **[uv](https://docs.astral.sh/uv/)** — provides the `uvx` runner used below.

## Install

No clone required — `uvx` fetches and runs it on demand. Register it with your MCP client (stdio transport):

### Any MCP client

Use this as the server's launch command:

```bash
uvx pwsh-exec
```

### Claude Desktop

Edit `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "pwsh-exec": {
      "command": "cmd",
      "args": ["/c", "uvx", "pwsh-exec"]
    }
  }
}
```

> The `cmd /c` wrapper is recommended on Claude Desktop: as an Electron app it has no console of its own, and launching a console program directly can leave child processes (pwsh → git and other external `.exe`s) without a working console — flickering windows, lost stdout, PATH lookups failing. `cmd.exe` acquires the hidden console first and every child inherits it. This is the same pattern Desktop Commander and other Windows MCP servers use.

### Claude Code

```bash
claude mcp add pwsh-exec -- uvx pwsh-exec
```

## The tool: `run_command`

| Parameter | Type | Required | Description |
| --- | --- | --- | --- |
| `command` | string | yes | The PowerShell command or script to run. |
| `timeout` | integer | yes | Timeout in **seconds** (not milliseconds). 1–300. |
| `working_directory` | string | no | Absolute path. Defaults to the resolved working directory (see [Configuration](#configuration)). |

The output is plain text: the exit code first, then labelled `stdout` and `stderr` sections (empty ones still show, so the two streams are never ambiguous), then a diagnostic footer with a timestamp and elapsed time.

```
exit_code: 0

stdout:
Hello from pwsh

stderr:
(empty)

[2026-06-13 02:55:59 | 142ms]
```

Nothing is summarised or filtered. A non-zero exit code, a syntax error written to stderr, an empty result — all of it comes back as the terminal produced it. Output longer than 500 lines per stream is trimmed to the first and last 250 lines so it never floods the context window.

## Why it's robust on Windows

Running a shell on Windows from a host process is full of small traps. pwsh-exec handles them so the agent doesn't have to:

- **UTF-8 on any locale** — output encoding is forced to UTF-8 end to end, so text isn't mangled even on non-English Windows. It was hardened on zh-CN / GBK systems, where these encoding bugs bite hardest; the fix is universal.
- **Always-fresh PATH** — User-scope environment variables are read from the registry on every call, so CLIs you installed *after* the host started are still found (and `REG_EXPAND_SZ` values like `%USERPROFILE%\...` are expanded correctly).
- **Clean process-tree kills** — on timeout the whole tree is terminated (`pwsh` plus any children it spawned, e.g. `node`, `python`), leaving no orphans.
- **No stdin hangs** — stdin is detached, so tools that probe it (git and other MSYS2 programs) don't deadlock.
- **Sane truncation** — very long output is head+tail trimmed instead of blowing up the model's context.

## What it's not for

The small scope is the design. pwsh-exec deliberately does **not** do:

- **Persistent sessions** — each call is stateless; `cd` and variables don't carry over. Pass `working_directory`, or combine dependent steps into one command.
- **Admin-elevated tasks** — it runs as the host user, with no elevation.
- **Long-running / background jobs** — the hard cap is 300 s and calls are synchronous. Installers, large builds, dev servers, and watchers are out of scope.

If you need those, see [Alternatives](#alternatives).

## Configuration

`working_directory` defaults to a resolved directory, chosen in this order (highest priority first):

1. The `working_directory` argument passed on the call.
2. The `PWSH_EXEC_DEFAULT_DIR` environment variable, if set.
3. The built-in fallback: `%TEMP%\pwsh-exec`.

To change the default, set `PWSH_EXEC_DEFAULT_DIR` in your MCP client's config:

```json
{
  "mcpServers": {
    "pwsh-exec": {
      "command": "cmd",
      "args": ["/c", "uvx", "pwsh-exec"],
      "env": { "PWSH_EXEC_DEFAULT_DIR": "D:\\scratch" }
    }
  }
}
```

An unset or blank value falls back to the built-in default. The default lives under `%TEMP%` (its own subfolder, so you can wipe it wholesale) rather than scattering files into the shared temp directory.

## Alternatives

pwsh-exec is the minimal, stateless, single-shot end of the spectrum. Reach for something else when your needs are different:

- Need a **persistent console** with shared state across calls? Look at a stateful PowerShell MCP (e.g. PowerShell.MCP) or a terminal manager (e.g. Desktop Commander).
- Need **many built-in Windows-management tools** (registry, services, firewall, …) as separate tools? Look at a full management suite.
- Need **multiple shells or SSH** behind an allow-list? Look at a multi-shell CLI server.

If you just want an AI agent to run a PowerShell command on Windows and get the raw result back, this is the smallest thing that does it well.

## License

[MIT](LICENSE) © 2026 Jason26214
