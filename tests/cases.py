"""The 20 benchmark/test cases: builders + expected verdicts.

Each builder takes a fresh directory and returns a case dict.  The same
cases drive the pytest suite (tests/test_mcpdoctor.py) and the benchmark
(benchmarks/run_benchmark.py), so the published accuracy number is the
test suite's accuracy, not a separate claim.

Case dict (kind == "config"):
    path, client, server (expected entry name, or None for a file-level
    finding), ok, cause, stage, timeout, diagnose_kwargs
Case dict (kind == "home"):
    home, expect {(client_key, server): (ok, cause)}, exit
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List

from mcpdoctor import discovery

PY = sys.executable
SERVERS = Path(__file__).parent / "fixtures" / "servers"
TOKENSLIM_MCP = Path("/home/hatch/workspace/tools/tokenslim-venv/bin/tokenslim-mcp")


def _write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _entry(script: str, **extra: Any) -> Dict[str, Any]:
    entry: Dict[str, Any] = {"command": PY, "args": [str(SERVERS / script)]}
    entry.update(extra)
    return entry


def _config(root: Path, servers: Dict[str, Any], top_key: str = "mcpServers",
            name: str = "config.json") -> Path:
    return _write(root, name, json.dumps({top_key: servers}, indent=2))


def _case(root: Path, name: str, path: Path, client: str, server,
          ok: bool, cause, stage, timeout: float = 3.0, **kwargs) -> Dict[str, Any]:
    case = {"name": name, "kind": "config", "path": path, "client": client,
            "server": server, "ok": ok, "cause": cause, "stage": stage,
            "timeout": timeout, "diagnose_kwargs": kwargs.get("diagnose_kwargs", {})}
    return case


# ---------------------------------------------------------------------------
# Healthy cases
# ---------------------------------------------------------------------------

def case_01(root: Path) -> Dict[str, Any]:
    path = _config(root, {"srv": _entry("healthy_server.py")})
    return _case(root, "01_healthy_minimal", path, "claude-code", "srv",
                 True, None, None)


def case_02(root: Path) -> Dict[str, Any]:
    if not TOKENSLIM_MCP.is_file():
        return {"name": "02_real_tokenslim_mcp", "kind": "skip",
                "skip": f"tokenslim-mcp entry point not found at {TOKENSLIM_MCP}"}
    path = _config(root, {"tokenslim": {"command": str(TOKENSLIM_MCP)}})
    return _case(root, "02_real_tokenslim_mcp", path, "claude-code",
                 "tokenslim", True, None, None, timeout=20.0)


def case_03(root: Path) -> Dict[str, Any]:
    path = _config(root, {"srv": _entry("healthy_server.py")},
                   top_key="servers")
    return _case(root, "03_healthy_vscode_format", path, "vscode", "srv",
                 True, None, None)


# ---------------------------------------------------------------------------
# Planted faults: parse stage
# ---------------------------------------------------------------------------

def case_04(root: Path) -> Dict[str, Any]:
    text = ('{\n  "mcpServers": {\n    "srv": {"command": "python3"},\n  }\n}\n')
    path = _write(root, "config.json", text)
    return _case(root, "04_trailing_comma", path, "claude-desktop", None,
                 False, "TRAILING_COMMA", "parse")


def case_05(root: Path) -> Dict[str, Any]:
    text = ('{\n  // my servers\n  "mcpServers": {\n'
            '    "srv": {"command": "python3"}\n  }\n}\n')
    path = _write(root, "config.json", text)
    return _case(root, "05_comment_in_json", path, "claude-desktop", None,
                 False, "COMMENT_IN_JSON", "parse")


def case_06(root: Path) -> Dict[str, Any]:
    text = '{"mcpServers": {"srv": {"command": "python3", "args": ['
    path = _write(root, "config.json", text)
    return _case(root, "06_truncated_json", path, "claude-desktop", None,
                 False, "CONFIG_PARSE_ERROR", "parse")


# ---------------------------------------------------------------------------
# Planted faults: schema stage
# ---------------------------------------------------------------------------

def case_07(root: Path) -> Dict[str, Any]:
    path = _config(root, {"srv": _entry("healthy_server.py")}, top_key="servers")
    return _case(root, "07_wrong_top_level_key", path, "claude-desktop", None,
                 False, "WRONG_TOP_LEVEL_KEY", "schema")


def case_08(root: Path) -> Dict[str, Any]:
    path = _config(root, {"srv": {"command": PY, "args": "-m some_server"}})
    return _case(root, "08_args_as_string", path, "claude-code", "srv",
                 False, "INVALID_FIELD", "schema")


def case_09(root: Path) -> Dict[str, Any]:
    path = _config(root, {"srv": {"args": []}})
    return _case(root, "09_missing_command", path, "claude-code", "srv",
                 False, "MISSING_COMMAND", "schema")


# ---------------------------------------------------------------------------
# Planted faults: resolve stage
# ---------------------------------------------------------------------------

def case_10(root: Path) -> Dict[str, Any]:
    path = _config(root, {"srv": {"command": "no-such-command-mcpdoctor-xyz"}})
    return _case(root, "10_command_not_found", path, "claude-code", "srv",
                 False, "COMMAND_NOT_FOUND", "resolve")


def case_11(root: Path) -> Dict[str, Any]:
    bin_dir = root / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = bin_dir / "mcp-fixture-server-xyz"
    body = (SERVERS / "healthy_server.py").read_text(encoding="utf-8")
    script.write_text("#!" + PY + "\n" + body, encoding="utf-8")
    script.chmod(0o755)
    path = _config(root, {"srv": {"command": "mcp-fixture-server-xyz"}})
    shell_path = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
    return _case(root, "11_gui_path", path, "claude-desktop", "srv",
                 False, "GUI_PATH", "resolve",
                 diagnose_kwargs={"shell_path": shell_path})


def case_18(root: Path) -> Dict[str, Any]:
    target = root / "not_executable.py"
    shutil.copy(SERVERS / "healthy_server.py", target)
    target.chmod(0o644)
    path = _config(root, {"srv": {"command": str(target)}})
    return _case(root, "18_non_executable", path, "claude-code", "srv",
                 False, "NOT_EXECUTABLE", "resolve")


# ---------------------------------------------------------------------------
# Planted faults: live-run stage
# ---------------------------------------------------------------------------

def case_12(root: Path) -> Dict[str, Any]:
    path = _config(root, {"srv": _entry("exit_early.py")})
    return _case(root, "12_exits_early_traceback", path, "claude-code", "srv",
                 False, "PROCESS_EXITED_EARLY", "run")


def case_13(root: Path) -> Dict[str, Any]:
    path = _config(root, {"srv": _entry("stdout_polluter.py")})
    return _case(root, "13_stdout_pollution", path, "claude-code", "srv",
                 False, "STDOUT_POLLUTION", "run")


def case_14(root: Path) -> Dict[str, Any]:
    path = _config(root, {"srv": _entry("sleeper.py")})
    return _case(root, "14_timeout", path, "claude-code", "srv",
                 False, "TIMEOUT", "run", timeout=2.0)


def case_15(root: Path) -> Dict[str, Any]:
    path = _config(root, {"srv": _entry("garbage.py")})
    return _case(root, "15_invalid_response", path, "claude-code", "srv",
                 False, "INVALID_RESPONSE", "run")


def case_16(root: Path) -> Dict[str, Any]:
    path = _config(root, {"srv": _entry("init_error.py")})
    return _case(root, "16_init_error", path, "claude-code", "srv",
                 False, "INIT_ERROR", "run")


def case_17(root: Path) -> Dict[str, Any]:
    path = _config(root, {"srv": _entry("env_crash.py", env={})})
    return _case(root, "17_missing_env_var", path, "claude-code", "srv",
                 False, "PROCESS_EXITED_EARLY", "run")


# ---------------------------------------------------------------------------
# Discovery / end-to-end
# ---------------------------------------------------------------------------

def case_19(root: Path) -> Dict[str, Any]:
    home = root / "empty-home"
    home.mkdir(parents=True, exist_ok=True)
    return {"name": "19_no_config_found", "kind": "home", "home": home,
            "expect": {}, "exit": 2}


def case_20(root: Path) -> Dict[str, Any]:
    home = root / "home"
    sources = {s.client_key: s for s in
               discovery.collect_sources(home=home, include_project=False)}
    claude = sources["claude-code"].path
    claude.parent.mkdir(parents=True, exist_ok=True)
    claude.write_text(json.dumps({"mcpServers": {
        "good": _entry("healthy_server.py"),
        "big": _entry("big_server.py"),
        "badcmd": {"command": "no-such-command-mcpdoctor-xyz"},
    }}, indent=2), encoding="utf-8")
    cursor = sources["cursor"].path
    cursor.parent.mkdir(parents=True, exist_ok=True)
    cursor.write_text('{\n  "mcpServers": {\n    "srv": {"command": "python3"},\n  }\n}\n',
                      encoding="utf-8")
    vscode = sources["vscode"].path
    vscode.parent.mkdir(parents=True, exist_ok=True)
    vscode.write_text(json.dumps(
        {"servers": {"vsgood": _entry("healthy_server.py")}}, indent=2),
        encoding="utf-8")
    expect = {
        ("claude-code", "good"): (True, None),
        ("claude-code", "big"): (True, None),
        ("claude-code", "badcmd"): (False, "COMMAND_NOT_FOUND"),
        ("cursor", "(config file)"): (False, "TRAILING_COMMA"),
        ("vscode", "vsgood"): (True, None),
    }
    return {"name": "20_end_to_end_mixed", "kind": "home", "home": home,
            "expect": expect, "exit": 1, "timeout": 5.0}


BUILDERS = [case_01, case_02, case_03, case_04, case_05, case_06, case_07,
            case_08, case_09, case_10, case_11, case_12, case_13, case_14,
            case_15, case_16, case_17, case_18, case_19, case_20]


def build_all(base: Path) -> List[Dict[str, Any]]:
    cases = []
    for builder in BUILDERS:
        root = base / builder.__name__
        root.mkdir(parents=True, exist_ok=True)
        cases.append(builder(root))
    return cases
