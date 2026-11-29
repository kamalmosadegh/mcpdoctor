"""The 20 real tests for mcpdoctor.

Fixtures are real files and real server processes on disk — the live-run
cases spawn actual stdio servers and speak actual JSON-RPC to them.
Case construction/expectations live in tests/cases.py, shared with the
benchmark so the published accuracy is the suite's accuracy.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import cases  # noqa: E402
from mcpdoctor import checks, cli, discovery, models  # noqa: E402


def _source_for(case) -> discovery.ConfigSource:
    cdef = discovery.CLIENTS[case["client"]]
    return discovery.ConfigSource(cdef.key, cdef.name, case["path"],
                                  cdef.fmt, cdef.top_key, True)


def _diagnose(case):
    return checks.diagnose_source(_source_for(case), timeout=case["timeout"],
                                  **case.get("diagnose_kwargs", {}))


def _finding(case):
    findings = _diagnose(case)
    assert findings, "expected at least one finding"
    if case["server"] is None:
        assert len(findings) == 1
        return findings[0]
    matches = [f for f in findings if f.server == case["server"]]
    assert len(matches) == 1, f"findings: {findings}"
    return matches[0]


def _assert_verdict(case, finding):
    assert finding.ok is case["ok"], finding
    assert finding.cause == case["cause"], finding
    if case["stage"] is not None:
        assert finding.stage == case["stage"], finding


# --- healthy -----------------------------------------------------------------

def test_01_healthy_minimal_server(tmp_path):
    case = cases.case_01(tmp_path)
    finding = _finding(case)
    _assert_verdict(case, finding)
    assert finding.details["tool_count"] == 2
    assert finding.details["server_name"] == "fixture-healthy"
    assert finding.details["server_version"] == "1.2.3"
    assert finding.details["tool_definition_tokens_est"] > 0
    assert "rough estimate" in finding.message


def test_02_real_tokenslim_mcp_server(tmp_path):
    case = cases.case_02(tmp_path)
    if case["kind"] == "skip":
        pytest.skip(case["skip"])
    finding = _finding(case)
    _assert_verdict(case, finding)
    assert finding.details["tool_count"] >= 1
    assert finding.details["server_name"]


def test_03_healthy_vscode_format(tmp_path):
    case = cases.case_03(tmp_path)
    finding = _finding(case)
    _assert_verdict(case, finding)
    assert finding.details["tool_count"] == 2


# --- parse stage ---------------------------------------------------------------

def test_04_trailing_comma(tmp_path):
    case = cases.case_04(tmp_path)
    finding = _finding(case)
    _assert_verdict(case, finding)
    assert "trailing comma" in finding.message.lower()
    assert "Remove the trailing comma" in finding.fix


def test_05_comment_in_json(tmp_path):
    case = cases.case_05(tmp_path)
    finding = _finding(case)
    _assert_verdict(case, finding)
    assert "comment" in finding.message.lower()
    assert "Remove the comment" in finding.fix


def test_06_truncated_json(tmp_path):
    case = cases.case_06(tmp_path)
    finding = _finding(case)
    _assert_verdict(case, finding)
    assert "line" in finding.message and "column" in finding.message


# --- schema stage --------------------------------------------------------------

def test_07_wrong_top_level_key(tmp_path):
    case = cases.case_07(tmp_path)
    finding = _finding(case)
    _assert_verdict(case, finding)
    assert '"mcpServers"' in finding.fix and '"servers"' in finding.fix


def test_08_args_as_string(tmp_path):
    case = cases.case_08(tmp_path)
    finding = _finding(case)
    _assert_verdict(case, finding)
    assert '"args"' in finding.fix
    assert "list of strings" in finding.fix


def test_09_missing_command(tmp_path):
    case = cases.case_09(tmp_path)
    finding = _finding(case)
    _assert_verdict(case, finding)
    assert '"command"' in finding.fix


# --- resolve stage -------------------------------------------------------------

def test_10_command_not_found(tmp_path):
    case = cases.case_10(tmp_path)
    finding = _finding(case)
    _assert_verdict(case, finding)
    assert "no-such-command-mcpdoctor-xyz" in finding.message


@pytest.mark.skipif(sys.platform == "win32", reason="GUI PATH simulation is POSIX-only")
def test_11_gui_path(tmp_path):
    case = cases.case_11(tmp_path)
    finding = _finding(case)
    _assert_verdict(case, finding)
    resolved = finding.details["resolved_shell_path"]
    assert resolved.endswith("mcp-fixture-server-xyz")
    # the fix must name the absolute path to use instead
    assert resolved in finding.fix


# --- live-run stage --------------------------------------------------------------

def test_12_server_exits_early_with_traceback(tmp_path):
    case = cases.case_12(tmp_path)
    finding = _finding(case)
    _assert_verdict(case, finding)
    assert finding.details["exit_code"] == 1
    tail = "\n".join(finding.details["stderr_tail"])
    assert "ModuleNotFoundError" in tail


def test_13_stdout_pollution(tmp_path):
    case = cases.case_13(tmp_path)
    finding = _finding(case)
    _assert_verdict(case, finding)
    # the handshake itself succeeded — pollution is the only fault
    assert finding.details["server_name"] == "fixture-healthy"
    assert "stderr" in finding.fix


def test_14_timeout(tmp_path):
    case = cases.case_14(tmp_path)
    finding = _finding(case)
    _assert_verdict(case, finding)
    assert "2s" in finding.fix


def test_15_invalid_response_garbage(tmp_path):
    case = cases.case_15(tmp_path)
    finding = _finding(case)
    _assert_verdict(case, finding)
    assert "not valid JSON-RPC" in finding.message


def test_16_init_error(tmp_path):
    case = cases.case_16(tmp_path)
    finding = _finding(case)
    _assert_verdict(case, finding)
    assert "API key invalid" in finding.message


def test_17_missing_env_var(tmp_path):
    case = cases.case_17(tmp_path)
    assert "MCPDOCTOR_TEST_SECRET_KEY" not in os.environ
    finding = _finding(case)
    _assert_verdict(case, finding)
    assert finding.details["missing_env_var"] == "MCPDOCTOR_TEST_SECRET_KEY"
    assert "MCPDOCTOR_TEST_SECRET_KEY" in finding.fix


@pytest.mark.skipif(sys.platform == "win32", reason="exec bit is POSIX-only")
def test_18_non_executable_command(tmp_path):
    case = cases.case_18(tmp_path)
    finding = _finding(case)
    _assert_verdict(case, finding)
    assert "chmod +x" in finding.fix


# --- discovery / end-to-end ------------------------------------------------------

def test_19_no_config_found(tmp_path, capsys, monkeypatch):
    case = cases.case_19(tmp_path)
    monkeypatch.chdir(tmp_path)  # no project .mcp.json either
    code = cli.main(["--home", str(case["home"])])
    out = capsys.readouterr().out
    assert code == case["exit"] == 2
    assert "No MCP client configs found" in out


def test_20_end_to_end_mixed_directory(tmp_path, capsys):
    case = cases.case_20(tmp_path)
    sources = discovery.collect_sources(home=case["home"], include_project=False)
    verdicts = {}
    tool_counts = {}
    for source in sources:
        if not source.exists:
            continue
        for finding in checks.diagnose_source(source, timeout=case["timeout"]):
            verdicts[(finding.client_key, finding.server)] = (finding.ok, finding.cause)
            if finding.details.get("tool_count") is not None:
                tool_counts[(finding.client_key, finding.server)] = finding.details["tool_count"]
    assert verdicts == case["expect"]
    assert tool_counts[("claude-code", "big")] == 8
    assert tool_counts[("claude-code", "good")] == 2
    code = cli.main(["--home", str(case["home"])])
    capsys.readouterr()
    assert code == case["exit"] == 1
