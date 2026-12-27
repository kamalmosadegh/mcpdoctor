"""Hardening regression tests (21+) — adversarial cases beyond the
original 20 planted fixtures, added in 0.1.1.

Each test pins a behaviour found by probing the real tool: crashes on
malformed input, secret leakage, memory floods, silent shadowing, and
misleading diagnoses.  Fixtures are real files and real processes,
same as the original suite.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

from mcpdoctor import checks, cli, discovery, models

PY = sys.executable
SERVERS = Path(__file__).parent / "fixtures" / "servers"
HEALTHY = str(SERVERS / "healthy_server.py")
SECRET = "PLANTED-SECRET-VALUE-12345"

try:
    import tomllib  # noqa: F401
    HAVE_TOMLLIB = True
except ModuleNotFoundError:
    HAVE_TOMLLIB = False


def _source(path: Path, client: str = "claude-code") -> discovery.ConfigSource:
    cdef = discovery.CLIENTS[client]
    return discovery.ConfigSource(cdef.key, cdef.name, path, cdef.fmt,
                                  cdef.top_key, True)


def _diagnose(path: Path, client: str = "claude-code", timeout: float = 3.0):
    return checks.diagnose_source(_source(path, client), timeout=timeout)


def _write(tmp_path: Path, text, name: str = "config.json") -> Path:
    path = tmp_path / name
    if isinstance(text, str):
        text = text.encode("utf-8")
    path.write_bytes(text)
    return path


def _config(servers, top: str = "mcpServers") -> str:
    return json.dumps({top: servers})


def _entry(script: str, **extra):
    entry = {"command": PY, "args": [str(SERVERS / script)]}
    entry.update(extra)
    return entry


def _one(findings, server: str = "srv"):
    matches = [f for f in findings if f.server == server]
    assert len(matches) == 1, findings
    return matches[0]


# --- parse-stage robustness ---------------------------------------------------

def test_21_bom_config(tmp_path):
    path = _write(tmp_path, b"\xef\xbb\xbf" + _config({"srv": _entry("healthy_server.py")}).encode())
    finding = _one(_diagnose(path), "(config file)")
    assert finding.cause == models.CONFIG_PARSE_ERROR
    assert "BOM" in finding.message
    assert "BOM" in finding.fix


def test_22_invalid_utf8_config_does_not_crash(tmp_path):
    path = _write(tmp_path, b'{"mcpServers": {"srv": {"command": "caf\xe9"}}}')
    finding = _one(_diagnose(path), "(config file)")
    assert finding.cause == models.CONFIG_PARSE_ERROR
    assert "UTF-8" in finding.message


def test_23_duplicate_server_name_flagged(tmp_path):
    text = ('{"mcpServers": {"srv": {"command": "no-such-cmd-aaa"}, "srv": '
            + json.dumps(_entry("healthy_server.py")) + "}}")
    findings = _diagnose(_write(tmp_path, text))
    dup = [f for f in findings if f.server == "(config file)"]
    assert len(dup) == 1
    assert dup[0].cause == models.SCHEMA_ERROR
    assert "more than once" in dup[0].message
    # the surviving (last) definition is still diagnosed
    assert _one(findings).ok is True


def test_24_duplicate_top_level_key_flagged(tmp_path):
    text = ('{"mcpServers": {"a": {"command": "no-such-cmd-bbb"}}, '
            '"mcpServers": ' + json.dumps({"srv": _entry("healthy_server.py")}) + "}")
    findings = _diagnose(_write(tmp_path, text))
    dup = [f for f in findings if f.server == "(config file)"]
    assert len(dup) == 1 and dup[0].cause == models.SCHEMA_ERROR
    assert _one(findings).ok is True


def test_25_config_path_is_a_directory(tmp_path):
    # read_text on a directory raises IsADirectoryError (an OSError) —
    # it must become a finding, not a traceback, even when running as
    # root (where permission-based tests are meaningless).
    src = _source(tmp_path)  # the directory itself as the "config"
    findings = checks.diagnose_source(src, timeout=3.0)
    assert len(findings) == 1
    assert findings[0].cause == models.CONFIG_PARSE_ERROR


# --- schema-stage behaviour -----------------------------------------------------

def test_26_env_number_and_bool_values_coerced(tmp_path):
    path = _write(tmp_path, _config({"srv": _entry(
        "healthy_server.py", env={"PORT": 8080, "DEBUG": True, "RATIO": 1.5})}))
    assert _one(_diagnose(path)).ok is True


def test_27_env_null_value_still_invalid(tmp_path):
    path = _write(tmp_path, _config({"srv": _entry(
        "healthy_server.py", env={"KEY": None})}))
    finding = _one(_diagnose(path))
    assert finding.cause == models.INVALID_FIELD
    assert '"env"' in finding.fix


def test_28_args_with_non_string_item_still_invalid(tmp_path):
    path = _write(tmp_path, _config({"srv": {
        "command": PY, "args": [HEALTHY, 42]}}))
    finding = _one(_diagnose(path))
    assert finding.cause == models.INVALID_FIELD
    assert '"args"' in finding.fix


def test_29_command_with_embedded_args(tmp_path):
    path = _write(tmp_path, _config({"srv": {
        "command": "npx -y some-mcp-server", "args": ["--flag"]}}))
    finding = _one(_diagnose(path))
    assert finding.cause == models.COMMAND_EMBEDDED_ARGS
    assert finding.stage == models.STAGE_SCHEMA
    assert '"command": "npx"' in finding.fix
    assert "some-mcp-server" in finding.fix
    assert "--flag" in finding.fix  # existing args are kept in the split


# --- resolve / spawn robustness ----------------------------------------------

def test_30_no_shebang_executable_does_not_crash(tmp_path):
    target = tmp_path / "noshebang.py"
    target.write_text((SERVERS / "noshebang.py").read_text())
    target.chmod(0o755)
    path = _write(tmp_path, _config({"srv": {"command": str(target)}}))
    finding = _one(_diagnose(path))
    assert finding.cause == models.NOT_EXECUTABLE
    assert "shebang" in finding.message or "shebang" in finding.fix


def test_31_bad_shebang_reports_interpreter(tmp_path):
    target = tmp_path / "bad_shebang.py"
    target.write_text((SERVERS / "bad_shebang.py").read_text())
    target.chmod(0o755)
    path = _write(tmp_path, _config({"srv": {"command": str(target)}}))
    finding = _one(_diagnose(path))
    assert finding.cause == models.COMMAND_NOT_FOUND
    assert "shebang" in finding.message


# --- secret hygiene --------------------------------------------------------------

def test_32_secret_in_env_not_leaked_by_crash_stderr(tmp_path):
    path = _write(tmp_path, _config({"srv": _entry(
        "secret_crash.py", env={"MY_API_KEY": SECRET})}))
    finding = _one(_diagnose(path))
    assert finding.cause == models.PROCESS_EXITED_EARLY
    blob = json.dumps(finding.to_dict())
    assert SECRET not in blob
    assert "***" in blob  # the echo was scrubbed, not just dropped


def test_33_secret_in_args_not_leaked(tmp_path):
    path = _write(tmp_path, _config({"srv": {
        "command": PY,
        "args": [str(SERVERS / "secret_crash.py"), "--api-key", SECRET],
        "env": {"MY_API_KEY": "unrelated"}}}))
    finding = _one(_diagnose(path))
    assert finding.cause == models.PROCESS_EXITED_EARLY
    blob = json.dumps(finding.to_dict())
    assert SECRET not in blob  # neither stderr echo nor the quoted command line


def test_34_remote_url_password_stripped(tmp_path):
    path = _write(tmp_path, _config({"srv": {
        "url": "https://user:sup3r-secret-pw@example.com/mcp"}}))
    finding = _one(_diagnose(path))
    assert finding.skipped is True
    assert "sup3r-secret-pw" not in json.dumps(finding.to_dict())
    assert "***" in finding.details["url"]


# --- live-run classification ------------------------------------------------------

def test_35_tools_list_hang_is_tools_list_failed(tmp_path):
    path = _write(tmp_path, _config({"srv": _entry("tools_hang.py")}))
    finding = _one(_diagnose(path, timeout=2.0))
    assert finding.cause == models.TOOLS_LIST_FAILED
    assert "no tools/list response" in finding.details["tools_list_error"]


def test_36_tools_list_error_is_tools_list_failed(tmp_path):
    path = _write(tmp_path, _config({"srv": _entry("tools_error.py")}))
    finding = _one(_diagnose(path))
    assert finding.cause == models.TOOLS_LIST_FAILED
    assert "tool registry exploded" in finding.details["tools_list_error"]


def test_37_wrong_id_response_is_invalid_response(tmp_path):
    path = _write(tmp_path, _config({"srv": _entry("wrong_id.py")}))
    finding = _one(_diagnose(path))
    assert finding.cause == models.INVALID_RESPONSE


def test_38_notification_before_response_is_healthy(tmp_path):
    path = _write(tmp_path, _config({"srv": _entry("notif_first.py")}))
    assert _one(_diagnose(path)).ok is True


def test_39_crlf_server_is_healthy(tmp_path):
    path = _write(tmp_path, _config({"srv": _entry("crlf_server.py")}))
    finding = _one(_diagnose(path))
    assert finding.ok is True
    assert finding.details["tool_count"] == 1


def test_40_slow_server_within_timeout_is_healthy(tmp_path):
    path = _write(tmp_path, _config({"srv": _entry("slow_server.py")}))
    assert _one(_diagnose(path, timeout=5.0)).ok is True


@pytest.mark.skipif(sys.platform == "win32", reason="fork semantics are POSIX")
def test_41_double_fork_bounded_and_classified(tmp_path):
    path = _write(tmp_path, _config({"srv": _entry("forker.py")}))
    start = time.time()
    finding = _one(_diagnose(path, timeout=2.0))
    wall = time.time() - start
    assert finding.cause == models.PROCESS_EXITED_EARLY
    assert finding.details["exit_code"] == 0
    assert "forks/daemonizes" in finding.message
    assert wall < 2.0 + 5.0  # bounded: timeout + drain/close grace


def test_42_giant_stderr_line_bounded(tmp_path):
    path = _write(tmp_path, _config({"srv": _entry("giant_line.py")}))
    start = time.time()
    finding = _one(_diagnose(path, timeout=5.0))
    assert time.time() - start < 5.0
    assert finding.ok is True  # the flood does not break the diagnosis
    for line in finding.details.get("stderr_tail", []):
        assert len(line) <= 300  # reported lines stay capped


def test_43_first_server_hangs_second_still_diagnosed(tmp_path):
    path = _write(tmp_path, _config({
        "a-hang": {"command": PY, "args": [str(SERVERS / "sleeper.py")]},
        "b-good": _entry("healthy_server.py"),
    }))
    start = time.time()
    findings = _diagnose(path, timeout=1.5)
    wall = time.time() - start
    by_name = {f.server: f for f in findings}
    assert by_name["a-hang"].cause == models.TIMEOUT
    assert by_name["b-good"].ok is True
    assert wall < 8.0


# --- Codex TOML (previously only smoke-tested) --------------------------------

@pytest.mark.skipif(not HAVE_TOMLLIB, reason="tomllib needs Python 3.11+")
def test_44_codex_toml_healthy(tmp_path):
    path = _write(tmp_path,
                  f'[mcp_servers.srv]\ncommand = "{PY}"\nargs = ["{HEALTHY}"]\n',
                  name="config.toml")
    assert _one(_diagnose(path, client="codex")).ok is True


@pytest.mark.skipif(not HAVE_TOMLLIB, reason="tomllib needs Python 3.11+")
def test_45_codex_toml_syntax_error(tmp_path):
    path = _write(tmp_path, '[mcp_servers.srv\ncommand = "x"\n',
                  name="config.toml")
    finding = _one(_diagnose(path, client="codex"), "(config file)")
    assert finding.cause == models.CONFIG_PARSE_ERROR


@pytest.mark.skipif(not HAVE_TOMLLIB, reason="tomllib needs Python 3.11+")
def test_46_codex_toml_missing_table(tmp_path):
    path = _write(tmp_path, "[other]\nx = 1\n", name="config.toml")
    finding = _one(_diagnose(path, client="codex"), "(config file)")
    assert finding.cause == models.WRONG_TOP_LEVEL_KEY


# --- CLI robustness ----------------------------------------------------------------

def test_47_cli_config_missing_file(tmp_path, capsys):
    code = cli.main(["--config", str(tmp_path / "nope.json")])
    captured = capsys.readouterr()
    assert code == 2
    assert "not found" in captured.err


def test_48_cli_config_missing_file_json_stays_valid(tmp_path, capsys):
    code = cli.main(["--config", str(tmp_path / "nope.json"), "--json"])
    captured = capsys.readouterr()
    assert code == 2
    payload = json.loads(captured.out)  # must not raise
    assert "error" in payload and payload["servers"] == []


def test_49_cli_config_is_a_directory(tmp_path, capsys):
    code = cli.main(["--config", str(tmp_path)])
    capsys.readouterr()
    assert code == 2


def test_50_cli_timeout_must_be_positive(tmp_path):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--home", str(tmp_path), "--timeout", "0"])
    assert excinfo.value.code == 2


def test_51_tilde_command_resolves(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = bin_dir / "mysrv"
    script.write_text("#!" + PY + "\n" + (SERVERS / "healthy_server.py").read_text())
    script.chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path))
    path = _write(tmp_path, _config({"srv": {"command": "~/bin/mysrv"}}))
    assert _one(_diagnose(path)).ok is True


# --- unfinished stdout ---------------------------------------------------------------

def test_52_prompt_without_newline_is_shown(tmp_path):
    path = _write(tmp_path, _config({"srv": {
        "command": PY, "args": [str(SERVERS / "prompt_waits.py")]}}))
    finding = _one(_diagnose(path, timeout=2.0))
    assert finding.cause == models.UNFINISHED_OUTPUT
    assert "Enter API key:" in finding.message
    assert "env" in finding.fix


def test_53_half_a_message_is_shown(tmp_path):
    path = _write(tmp_path, _config({"srv": {
        "command": PY, "args": [str(SERVERS / "half_message.py")]}}))
    finding = _one(_diagnose(path, timeout=2.0))
    assert finding.cause == models.UNFINISHED_OUTPUT
    assert finding.details["unfinished_output"].startswith('{"jsonrpc"')
    assert "newline" in finding.fix


def test_54_unfinished_output_is_scrubbed(tmp_path):
    script = _write(tmp_path, (
        "import os, sys, time\n"
        "sys.stdout.write('key ' + os.environ['MY_API_KEY'] + ' ok? ')\n"
        "sys.stdout.flush()\ntime.sleep(3600)\n"), name="srv.py")
    path = _write(tmp_path, _config({"srv": {
        "command": PY, "args": [str(script)], "env": {"MY_API_KEY": SECRET}}}))
    finding = _one(_diagnose(path, timeout=2.0))
    assert finding.cause == models.UNFINISHED_OUTPUT
    assert SECRET not in json.dumps(finding.to_dict())


def test_55_silent_server_is_still_a_timeout(tmp_path):
    path = _write(tmp_path, _config({"srv": {
        "command": PY, "args": [str(SERVERS / "sleeper.py")]}}))
    assert _one(_diagnose(path, timeout=1.0)).cause == models.TIMEOUT


def test_56_long_and_split_stdout_lines_survive(tmp_path):
    script = _write(tmp_path, (
        "import json, sys, time\n"
        "for line in sys.stdin:\n"
        "    msg = json.loads(line)\n"
        "    if 'id' not in msg: continue\n"
        "    result = {'serverInfo': {'name': 'split'}, 'tools': [{'name': 'é' * 200000}]}\n"
        "    raw = json.dumps({'jsonrpc': '2.0', 'id': msg['id'], 'result': result}, ensure_ascii=False).encode() + b'\\r\\n'\n"
        "    for part in (raw[:70001], raw[70001:-1], raw[-1:]):\n"
        "        sys.stdout.buffer.write(part); sys.stdout.buffer.flush(); time.sleep(0.05)\n"),
        name="srv.py")
    path = _write(tmp_path, _config({"srv": {"command": PY, "args": [str(script)]}}))
    finding = _one(_diagnose(path))
    assert finding.ok is True
    assert finding.details["tool_names"] == ["é" * 200000]
