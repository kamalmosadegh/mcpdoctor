"""Stage checks: parse, schema, command resolution, then the live run.

Diagnosis is strictly ordered — a file that does not parse is never
spawned, a command that a GUI app cannot see is never launched — because
the first failing stage is the cause the user has to fix.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit, urlunsplit

from . import models, runner
from .discovery import ConfigSource

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    tomllib = None  # type: ignore

# The PATH a GUI-launched app typically inherits (not your shell's PATH).
GUI_PATHS = {
    "darwin": "/usr/local/bin:/usr/bin:/bin:/opt/homebrew/bin",
    "linux": "/usr/local/bin:/usr/bin:/bin",
    "linux2": "/usr/local/bin:/usr/bin:/bin",
}


def gui_path(platform: Optional[str] = None) -> str:
    platform = platform or sys.platform
    if platform == "win32":
        # No meaningful "minimal PATH" simulation on Windows; use the real one.
        return os.environ.get("PATH", "")
    return GUI_PATHS.get(platform, "/usr/local/bin:/usr/bin:/bin")


# --------------------------------------------------------------------------
# Stage 1: parse
# --------------------------------------------------------------------------

def _mask_strings(text: str) -> str:
    """Replace string contents with spaces (positions/newlines preserved),
    so comment / trailing-comma heuristics never look inside strings."""
    out: List[str] = []
    i, n = 0, len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if in_str:
            if ch == "\\":
                out.append(" ")
                if i + 1 < n:
                    out.append(" " if text[i + 1] != "\n" else "\n")
                    i += 2
                    continue
                i += 1
                continue
            if ch == '"':
                in_str = False
                out.append('"')
            else:
                out.append(" " if ch != "\n" else "\n")
            i += 1
        else:
            if ch == '"':
                in_str = True
            out.append(ch)
            i += 1
    return "".join(out)


def _parse_json(text: str, path: Path) -> Tuple[Optional[Any], Optional[models.Finding], List[str]]:
    """Parse a JSON config.  Returns (data, finding, duplicate_keys).

    ``duplicate_keys`` lists keys that appeared more than once in the same
    JSON object (JSON silently keeps the last value — including when the
    repeated key is a server name, which silently shadows a definition).
    """
    if text.startswith("\ufeff"):
        return None, _parse_finding(
            path, models.CONFIG_PARSE_ERROR,
            "The file starts with a UTF-8 byte-order mark (BOM) — strict "
            "JSON parsers (and most MCP clients) reject the file outright.",
            f"Re-save {path} as plain UTF-8 without a BOM (in most "
            "editors: \"Save with encoding → UTF-8\"), then the client "
            "will read it again."), []
    if not text.strip():
        return None, _parse_finding(
            path, models.CONFIG_PARSE_ERROR,
            "The config file is empty — the client loads zero servers from it.",
            models.FIXES[models.CONFIG_PARSE_ERROR].format(
                line=1, col=1, err="empty file", path=str(path))), []
    duplicates: List[str] = []

    def _pairs_hook(pairs):
        seen: Dict[str, Any] = {}
        for key, value in pairs:
            if key in seen:
                duplicates.append(key)
            seen[key] = value
        return seen

    try:
        return json.loads(text, object_pairs_hook=_pairs_hook), None, duplicates
    except json.JSONDecodeError as exc:
        masked = _mask_strings(text)
        if re.search(r",\s*[}\]]", masked):
            return None, _parse_finding(
                path, models.TRAILING_COMMA,
                f"JSON syntax error at line {exc.lineno}, column {exc.colno}: "
                f"{exc.msg}. The pattern is a trailing comma — a comma "
                "directly before a closing brace/bracket.",
                models.FIXES[models.TRAILING_COMMA].format(
                    line=exc.lineno, path=str(path))), []
        if "//" in masked or "/*" in masked:
            return None, _parse_finding(
                path, models.COMMENT_IN_JSON,
                f"JSON syntax error at line {exc.lineno}, column {exc.colno}: "
                f"{exc.msg}. The file contains a // or /* */ comment, which "
                "plain JSON does not allow.",
                models.FIXES[models.COMMENT_IN_JSON].format(path=str(path))), []
        return None, _parse_finding(
            path, models.CONFIG_PARSE_ERROR,
            f"JSON syntax error at line {exc.lineno}, column {exc.colno}: {exc.msg}.",
            models.FIXES[models.CONFIG_PARSE_ERROR].format(
                line=exc.lineno, col=exc.colno, err=exc.msg, path=str(path))), []


def _parse_toml(text: str, path: Path) -> Tuple[Optional[Any], Optional[models.Finding], List[str]]:
    if tomllib is None:
        return None, _parse_finding(
            path, models.CONFIG_PARSE_ERROR,
            "TOML configs need Python 3.11+ (tomllib); this interpreter is older.",
            "Run mcpdoctor with Python 3.11 or newer to check TOML configs."), []
    try:
        return tomllib.loads(text), None, []
    except tomllib.TOMLDecodeError as exc:
        return None, _parse_finding(
            path, models.CONFIG_PARSE_ERROR,
            f"TOML syntax error in {path}: {exc}.",
            f"Fix the TOML syntax error in {path}: {exc}"), []


def _parse_finding(path: Path, cause: str, message: str, fix: str) -> models.Finding:
    return models.Finding(
        client="", client_key="", config_path=str(path), server="(config file)",
        ok=False, stage=models.STAGE_PARSE, cause=cause, message=message, fix=fix)


# --------------------------------------------------------------------------
# Stage 2: schema
# --------------------------------------------------------------------------

def _schema_finding(source: ConfigSource, server: str, cause: str,
                    message: str, fix: str) -> models.Finding:
    return models.Finding(
        client=source.client_name, client_key=source.client_key,
        config_path=str(source.path), server=server, ok=False,
        stage=models.STAGE_SCHEMA, cause=cause, message=message, fix=fix)


def _extract_entries(source: ConfigSource, data: Any) -> Tuple[Optional[Dict[str, Any]], Optional[models.Finding]]:
    """Return {server_name: entry} or a file-level schema finding."""
    path = source.path
    if source.fmt == "toml":
        if not isinstance(data, dict):
            return None, _schema_finding(source, "(config file)", models.SCHEMA_ERROR,
                                         "The TOML config did not parse to a table.",
                                         models.FIXES[models.SCHEMA_ERROR].format(
                                             path=str(path), detail="top level is not a table"))
        entries = data.get("mcp_servers")
        if entries is None:
            return None, _schema_finding(
                source, "(config file)", models.WRONG_TOP_LEVEL_KEY,
                "No [mcp_servers] table found — Codex only reads servers "
                "defined under [mcp_servers.<name>].",
                "Add your servers as [mcp_servers.<name>] tables in "
                f"{path}, each with a \"command\" string.")
        if not isinstance(entries, dict):
            return None, _schema_finding(source, "(config file)", models.SCHEMA_ERROR,
                                         "[mcp_servers] is not a table of server tables.",
                                         models.FIXES[models.SCHEMA_ERROR].format(
                                             path=str(path), detail="[mcp_servers] must be a table"))
        return entries, None

    if not isinstance(data, dict):
        return None, _schema_finding(
            source, "(config file)", models.SCHEMA_ERROR,
            "The config's top level is not a JSON object.",
            models.FIXES[models.SCHEMA_ERROR].format(
                path=str(path), detail="the top level must be a JSON object"))
    expected = source.top_key or "mcpServers"
    if expected not in data:
        other = "servers" if expected == "mcpServers" else "mcpServers"
        found = other if other in data else "(none)"
        return None, _schema_finding(
            source, "(config file)", models.WRONG_TOP_LEVEL_KEY,
            f"{source.client_name} reads its servers from the top-level key "
            f"\"{expected}\", but this file "
            + (f"uses \"{found}\" instead." if found != "(none)"
               else "does not contain it."),
            models.FIXES[models.WRONG_TOP_LEVEL_KEY].format(
                found=found, expected=expected, client=source.client_name,
                path=str(path)))
    entries = data[expected]
    if not isinstance(entries, dict):
        return None, _schema_finding(
            source, "(config file)", models.SCHEMA_ERROR,
            f"\"{expected}\" must be an object mapping server names to entries.",
            models.FIXES[models.SCHEMA_ERROR].format(
                path=str(path),
                detail=f"\"{expected}\" must be an object of server entries"))
    return entries, None


def _entry_schema_problem(source: ConfigSource, name: str,
                          entry: Any) -> Optional[models.Finding]:
    path = str(source.path)
    if not isinstance(entry, dict):
        return _schema_finding(
            source, name, models.SCHEMA_ERROR,
            f"The \"{name}\" entry is not an object.",
            models.FIXES[models.SCHEMA_ERROR].format(
                path=path, detail=f"the \"{name}\" entry must be an object "
                                   "with \"command\"/\"args\"/\"env\""))
    if "url" in entry and "command" not in entry:
        return None  # remote server — handled by the caller as skipped
    command = entry.get("command")
    if command is None or (isinstance(command, str) and not command.strip()):
        return _schema_finding(
            source, name, models.MISSING_COMMAND,
            f"The \"{name}\" entry has no \"command\" — the client has "
            "nothing to launch.",
            models.FIXES[models.MISSING_COMMAND].format(server=name, path=path))
    if not isinstance(command, str):
        return _schema_finding(
            source, name, models.INVALID_FIELD,
            f"The \"command\" of \"{name}\" is a {type(command).__name__}, "
            "not a string.",
            models.FIXES[models.INVALID_FIELD].format(
                field="command", server=name, path=path,
                detail="\"command\" must be a single string (the executable), "
                       "with arguments in \"args\""))
    if "/" not in command and os.sep not in command and len(command.split()) > 1:
        # "npx -y some-server" written as one string — the single most
        # common hand-written config mistake.  Clients do not shell-split
        # it, so it can never be found as a program name.
        try:
            parts = shlex.split(command)
        except ValueError:
            parts = command.split()
        if len(parts) > 1:
            raw_args = entry.get("args", [])
            extra = ([a for a in raw_args if isinstance(a, str)]
                     if isinstance(raw_args, list) else [])
            return _schema_finding(
                source, name, models.COMMAND_EMBEDDED_ARGS,
                f"The \"command\" of \"{name}\" contains spaces — it is a "
                "whole command line in one string, not a single executable.",
                models.FIXES[models.COMMAND_EMBEDDED_ARGS].format(
                    command=command, exe=parts[0],
                    args=json.dumps(parts[1:] + extra), path=path))
    args = entry.get("args", [])
    if not isinstance(args, list) or any(not isinstance(a, str) for a in args):
        detail = ("\"args\" must be a list of strings, e.g. \"args\": "
                  "[\"-y\", \"my-server\"] — not a single string. Split the "
                  "string into separate list items.")
        return _schema_finding(
            source, name, models.INVALID_FIELD,
            f"The \"args\" of \"{name}\" is not a list of strings.",
            models.FIXES[models.INVALID_FIELD].format(
                field="args", server=name, path=path, detail=detail))
    env = entry.get("env", {})
    if not isinstance(env, dict):
        return _schema_finding(
            source, name, models.INVALID_FIELD,
            f"The \"env\" of \"{name}\" is not an object.",
            models.FIXES[models.INVALID_FIELD].format(
                field="env", server=name, path=path,
                detail="\"env\" must be an object of \"KEY\": \"value\" pairs"))
    # Numbers and booleans are accepted: every client has to stringify
    # env values to spawn a process anyway (a process environment is
    # strings only), so e.g. "PORT": 8080 genuinely works — flagging it
    # would be a false positive.  null / arrays / objects have no string
    # form a client could pass, so those stay invalid.
    bad_values = [k for k, v in env.items()
                  if not isinstance(v, (str, int, float, bool))]
    if bad_values:
        return _schema_finding(
            source, name, models.INVALID_FIELD,
            f"The \"env\" values for {', '.join(bad_values)} in \"{name}\" "
            "are null, arrays or objects — a process environment cannot "
            "carry them.",
            models.FIXES[models.INVALID_FIELD].format(
                field="env", server=name, path=path,
                detail="every \"env\" value must be a string (numbers and "
                       "booleans are fine — clients stringify them); "
                       "remove or replace the null/array/object values"))
    return None


# --------------------------------------------------------------------------
# Stage 3: command resolution
# --------------------------------------------------------------------------

def _resolve(source: ConfigSource, name: str, command: str,
             shell_path: str, gui_path_str: str) -> Tuple[Optional[str], Optional[models.Finding]]:
    """Resolve ``command``; return (absolute_path, None) or (None, finding)."""
    path = str(source.path)
    if "/" in command or (os.sep != "/" and os.sep in command):
        candidate = Path(command).expanduser()
        if not candidate.exists():
            return None, models.Finding(
                client=source.client_name, client_key=source.client_key,
                config_path=path, server=name, ok=False,
                stage=models.STAGE_RESOLVE, cause=models.COMMAND_NOT_FOUND,
                message=f"\"{command}\" does not exist on this machine.",
                fix=models.FIXES[models.COMMAND_NOT_FOUND].format(
                    command=command, path=path))
        if not os.access(candidate, os.X_OK):
            return None, models.Finding(
                client=source.client_name, client_key=source.client_key,
                config_path=path, server=name, ok=False,
                stage=models.STAGE_RESOLVE, cause=models.NOT_EXECUTABLE,
                message=f"\"{command}\" exists but is not executable.",
                fix=models.FIXES[models.NOT_EXECUTABLE].format(
                    command=command, path=path))
        return str(candidate), None

    shell_resolved = shutil.which(command, path=shell_path)
    gui_resolved = shutil.which(command, path=gui_path_str)
    if gui_resolved:
        return gui_resolved, None
    if shell_resolved:
        return None, models.Finding(
            client=source.client_name, client_key=source.client_key,
            config_path=path, server=name, ok=False,
            stage=models.STAGE_RESOLVE, cause=models.GUI_PATH,
            message=(f"\"{command}\" resolves in your shell (at "
                     f"{shell_resolved}) but is invisible on the minimal "
                     "PATH a GUI app inherits — the classic silent "
                     "spawn ENOENT."),
            fix=models.FIXES[models.GUI_PATH].format(
                command=command, resolved=shell_resolved,
                client=source.client_name, path=path),
            details={"resolved_shell_path": shell_resolved})
    return None, models.Finding(
        client=source.client_name, client_key=source.client_key,
        config_path=path, server=name, ok=False,
        stage=models.STAGE_RESOLVE, cause=models.COMMAND_NOT_FOUND,
        message=f"\"{command}\" was found neither on your shell PATH nor "
                "on the minimal GUI-app PATH.",
        fix=models.FIXES[models.COMMAND_NOT_FOUND].format(
            command=command, path=path))


def _safe_url(url: Any) -> Any:
    """Strip any password from a URL's userinfo before it reaches a
    report (``https://user:secret@host`` is a real config pattern)."""
    if not isinstance(url, str):
        return url
    try:
        parts = urlsplit(url)
        if parts.password:
            host = parts.hostname or ""
            if parts.port:
                host += f":{parts.port}"
            netloc = f"{parts.username or ''}:***@{host}"
            return urlunsplit((parts.scheme, netloc, parts.path,
                               parts.query, parts.fragment))
    except ValueError:
        pass
    return url


# --------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------

def diagnose_source(source: ConfigSource, timeout: float = 10.0,
                    shell_path: Optional[str] = None,
                    gui_path_str: Optional[str] = None) -> List[models.Finding]:
    """Run every stage for one config source; one finding per server."""
    shell_path = shell_path if shell_path is not None else os.environ.get("PATH", "")
    gui_path_str = gui_path_str if gui_path_str is not None else gui_path()

    if not source.exists:
        return []
    try:
        text = source.path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        return [models.Finding(
            client=source.client_name, client_key=source.client_key,
            config_path=str(source.path), server="(config file)", ok=False,
            stage=models.STAGE_PARSE, cause=models.CONFIG_PARSE_ERROR,
            message=f"The config file is not valid UTF-8 ({exc}) — no "
                    "client can parse it either.",
            fix=f"Re-save {source.path} with UTF-8 encoding.")]
    except OSError as exc:
        return [models.Finding(
            client=source.client_name, client_key=source.client_key,
            config_path=str(source.path), server="(config file)", ok=False,
            stage=models.STAGE_DISCOVERY, cause=models.CONFIG_PARSE_ERROR,
            message=f"Could not read the config file: {exc}",
            fix=f"Check the permissions on {source.path}.")]

    if source.fmt == "toml":
        data, parse_finding, duplicates = _parse_toml(text, source.path)
    else:
        data, parse_finding, duplicates = _parse_json(text, source.path)
    if parse_finding is not None:
        parse_finding.client = source.client_name
        parse_finding.client_key = source.client_key
        return [parse_finding]

    entries, schema_finding = _extract_entries(source, data)
    if schema_finding is not None:
        return [schema_finding]
    assert entries is not None

    findings: List[models.Finding] = []
    # A repeated server name (or a repeated top-level key) means one
    # definition silently shadows the other in every JSON parser — flag
    # it, then keep diagnosing the surviving entries.
    dup_names = sorted({d for d in duplicates
                        if d in entries or d == (source.top_key or "")})
    if dup_names:
        findings.append(_schema_finding(
            source, "(config file)", models.SCHEMA_ERROR,
            f"The key(s) {', '.join(dup_names)} appear more than once in "
            f"{source.path} — JSON objects keep only the last occurrence, "
            "so the earlier definition is silently ignored by every "
            "client (this report checks the surviving one).",
            models.FIXES[models.SCHEMA_ERROR].format(
                path=str(source.path),
                detail=f"remove the duplicate {', '.join(dup_names)} "
                       "definition(s) and keep one entry per name")))
    for name in sorted(entries):
        entry = entries[name]
        problem = _entry_schema_problem(source, name, entry)
        if problem is not None:
            findings.append(problem)
            continue
        if isinstance(entry, dict) and "url" in entry and "command" not in entry:
            findings.append(models.Finding(
                client=source.client_name, client_key=source.client_key,
                config_path=str(source.path), server=name, ok=True,
                skipped=True,
                message="Remote (URL) server — stdio checks skipped in v0.1.",
                details={"url": _safe_url(entry.get("url"))}))
            continue

        command = entry["command"]
        args = [str(a) for a in entry.get("args", [])]
        env = entry.get("env", {}) or {}
        resolved, resolve_finding = _resolve(source, name, command,
                                             shell_path, gui_path_str)
        if resolve_finding is not None:
            findings.append(resolve_finding)
            continue
        assert resolved is not None

        cause, message, fix, details = runner.probe_server(
            [resolved] + args, env, gui_path_str, timeout, name)
        finding = models.Finding(
            client=source.client_name, client_key=source.client_key,
            config_path=str(source.path), server=name, ok=cause is None,
            stage=models.STAGE_RUN if cause else None, cause=cause,
            message=message, fix=fix, details=details)
        if cause in (models.INIT_ERROR,):
            finding.fix = models.FIXES[models.INIT_ERROR].format(
                error=(details.get("init_error") or ""), path=str(source.path))
        findings.append(finding)
    return findings
