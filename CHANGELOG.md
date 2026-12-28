# Changelog

## Unreleased

- New cause `UNFINISHED_OUTPUT`: a server that writes a prompt such as
  `Enter API key: `, or half a message, and then waits was reported as
  `TIMEOUT`, "alive but silent". The unfinished text is now shown, with
  the matching fix. Two fixture servers and five regression tests added
  (cases 52–56).

## 0.1.1 — 2026-11-29

Pre-publish hardening pass: adversarial probing beyond the original 20
fixtures found and fixed two crashes, one secret-leak, one memory
hazard, and several misleading or missing diagnoses. 31 regression
tests added (tests/test_hardening.py, cases 21–51); the original 20
tests are unchanged and still pass, and the benchmark still scores
20/20.

Fixed:
- **Crash** on a config file that is not valid UTF-8 — now a
  parse-stage finding instead of a traceback.
- **Crash** (unhandled `OSError: Exec format error`) on an executable
  script with no `#!` line — now `NOT_EXECUTABLE` with the shebang fix.
- **Secret leakage**: a crashing server could echo its `env` values or
  argv into its stderr and mcpdoctor quoted both back (stderr tail and
  the command line in fix texts), in human and `--json` output. All
  run-stage output is now scrubbed of config env values and of
  arguments given to secret-looking flags (`--api-key`, `--token=…`);
  passwords in remote-server URLs are stripped too.
- **Memory**: one giant stderr line (30 MB, no newline) grew the
  doctor's RSS by ~60 MB. Stream reads are now size-capped, the
  drain queue is bounded (stderr drops under flood, never blocks the
  child), and stored/reported lines are truncated. Same probe now
  costs ~4 MB.
- **Silent shadowing**: duplicate JSON keys — a repeated server name
  or a repeated top-level key — were silently collapsed by the parser,
  hiding one definition. They are now flagged as a file-level schema
  finding; the surviving entries are still diagnosed.
- **Embedded arguments**: `"command": "npx -y some-server"` (a whole
  command line in one string) got a generic COMMAND_NOT_FOUND. New
  cause `COMMAND_EMBEDDED_ARGS` with the exact split into
  `command` + `args` as the fix.
- **Misleading message**: an existing script whose shebang interpreter
  is missing was reported as "no such file" (about the script). The
  message now names the interpreter as the missing piece.
- **False positive**: numeric/boolean `env` values were flagged
  invalid, but every client stringifies env values when spawning —
  `"PORT": 8080` genuinely works. Scalars are now accepted and
  coerced; null/array/object values stay `INVALID_FIELD`.
- **CLI**: an explicit `--config` that is missing or a directory said
  "No MCP client configs found"; it now reports the actual problem
  (and `--json` stays valid, with an `error` field). `--timeout`
  must now be positive.
- `PROCESS_EXITED_EARLY` with exit code 0 now explains that a clean
  exit with no answer usually means the entry point forks/daemonizes
  or is not a stdio server.
- The handshake's `clientInfo` version now tracks the package version.

Also: Codex TOML configs (healthy / syntax error / missing table)
are now covered by the test suite, as are `tools/list` hangs and
errors (`TOOLS_LIST_FAILED`), wrong-id responses, notifications sent
before the initialize response, CRLF-speaking servers, slow servers,
and double-forking servers.

## 0.1.0 — 2026-11-29

First release (local, unpublished).

- Config discovery for Claude Desktop, Claude Code (user + project
  `.mcp.json`), Cursor, VS Code, and Codex (TOML), on macOS/Linux with
  the Windows path table included.
- Stage-by-stage diagnosis per server entry: parse (with trailing-comma
  and comment detection), per-client schema, dual command resolution
  (shell PATH vs simulated GUI-app PATH), and a live stdio JSON-RPC
  handshake (`initialize` + `tools/list`) with stderr capture.
- 16 cause codes, each with a plain-English explanation and the exact fix.
- Healthy verdicts include the tool tax: tool count, definition size,
  and a clearly-labelled rough token estimate (chars/4).
- Human-readable and `--json` output; exit codes 0/1/2; env values are
  never printed.
- 20 real tests (real files, real server processes) — all passing;
  benchmark 20/20 diagnoses correct, median 0.08s per case.
