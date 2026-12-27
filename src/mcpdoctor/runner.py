"""Live run: spawn a stdio MCP server and speak raw JSON-RPC to it.

Sends ``initialize`` (protocolVersion 2024-11-05), then
``notifications/initialized`` and ``tools/list``.  Stdout and stderr are
drained on separate threads; every failure mode the troubleshooting guides
warn about is classified into a cause code.  The child process is always
terminated cleanly, whatever happens.
"""

from __future__ import annotations

import codecs
import io
import json
import math
import os
import queue
import re
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from . import __version__, models

PROTOCOL_VERSION = "2024-11-05"
_STDERR_KEEP = 40          # lines of stderr retained for diagnostics
_STDERR_LINE_CAP = 2000    # chars kept per stored stderr line
_LINE_CAP = 300            # chars per reported line
_LINE_READ_CAP = 1_000_000  # chars per readline chunk (giant-line guard)
_QUEUE_MAX = 4096          # drained-line queue bound (flood guard)
_LIST_CAP = 50             # pollution / anomaly lines retained

_ENV_PATTERNS = [
    re.compile(r"KeyError:\s*['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]"),
    re.compile(r"[Mm]issing(?:\s+required)?\s+(?:env(?:ironment)?\s+variable\s+)?['\"]?([A-Z][A-Z0-9_]{2,})"),
    re.compile(r"([A-Z][A-Z0-9_]{2,})\s+(?:environment\s+variable\s+)?(?:is\s+)?(?:not\s+set|missing|required)"),
    re.compile(r"environ(?:ment)?\s+variable\s+['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]"),
]


def _detect_missing_env(stderr_text: str) -> Optional[str]:
    for pattern in _ENV_PATTERNS:
        m = pattern.search(stderr_text)
        if m:
            return m.group(1)
    return None


def _drain(stream, sink: "queue.Queue", tag: str) -> None:
    """Drain one stream into the queue, line by capped line.

    Two flood guards: lines are read with a size cap (one 30 MB line
    must not become a 30 MB buffer), and stderr lines are *dropped*
    when the queue is full — the stream must keep draining or the
    child blocks on a full pipe, but the doctor's memory must not be
    the thing that grows.
    """
    try:
        while True:
            line = stream.readline(_LINE_READ_CAP)
            if line == "":
                break
            if tag == "err":
                try:
                    sink.put_nowait((tag, line))
                except queue.Full:
                    continue
            else:
                sink.put((tag, line))
    except Exception:
        pass
    finally:
        try:
            sink.put((tag, None))
        except Exception:
            pass


def _drain_stdout(session: "_Session") -> None:
    """Like :func:`_drain`, but text with no newline yet stays visible.

    ``readline`` only returns at a newline, so a prompt or half a message
    would look like silence.  The same size cap per line applies.
    """
    decoder = io.IncrementalNewlineDecoder(
        codecs.getincrementaldecoder("utf-8")(errors="replace"), translate=True)
    pending = ""
    try:
        while True:
            chunk = session.proc.stdout.buffer.read1(65536)
            *lines, pending = (pending + decoder.decode(chunk, final=not chunk)).split("\n")
            for line in lines:
                session.q.put(("out", line + "\n"))
            if pending and (not chunk or len(pending) >= _LINE_READ_CAP):
                session.q.put(("out", pending))
                pending = ""
            session.unfinished = pending[:_LINE_CAP]
            if not chunk:
                break
    except Exception:
        pass
    finally:
        session.q.put(("out", None))


class _Session:
    """One spawned server process with drained stdout/stderr."""

    def __init__(self, argv: List[str], env: Dict[str, str]):
        self.proc = subprocess.Popen(
            argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8",
            errors="replace", env=env, bufsize=1)
        self.q: "queue.Queue" = queue.Queue(maxsize=_QUEUE_MAX)
        self.stderr_lines: List[str] = []
        self.unfinished = ""       # stdout text still waiting for its newline
        self._threads = [
            threading.Thread(target=_drain_stdout, args=(self,), daemon=True),
            threading.Thread(target=_drain, args=(self.proc.stderr, self.q, "err"), daemon=True),
        ]
        for t in self._threads:
            t.start()
        self._stdout_eof = False

    def send(self, payload: Dict[str, Any]) -> None:
        self.proc.stdin.write(json.dumps(payload) + "\n")
        self.proc.stdin.flush()

    def read_until(self, want_id: int, deadline: float,
                   pollution: List[str], anomalies: List[str]) -> Optional[Dict[str, Any]]:
        """Read stdout until the JSON-RPC response with ``want_id`` arrives.

        Non-JSON lines are appended to ``pollution``; JSON messages that are
        not the wanted response (and not notifications/requests from the
        server) are appended to ``anomalies``.  Returns the response dict,
        or None on timeout / EOF / process exit.
        """
        while time.time() < deadline:
            if self._stdout_eof and self.q.empty():
                return None
            try:
                tag, line = self.q.get(timeout=0.1)
            except queue.Empty:
                if self.proc.poll() is not None and self._stdout_eof:
                    return None
                continue
            if tag == "err":
                if line is None:
                    continue
                self.stderr_lines.append(line.rstrip("\n")[:_STDERR_LINE_CAP])
                del self.stderr_lines[:-_STDERR_KEEP]
                continue
            if line is None:            # stdout EOF
                self._stdout_eof = True
                continue
            text = line.strip()
            if not text:
                continue
            try:
                msg = json.loads(text)
            except ValueError:
                if len(pollution) < _LIST_CAP:
                    pollution.append(text[:_LINE_CAP])
                continue
            if isinstance(msg, dict) and msg.get("id") == want_id and (
                    "result" in msg or "error" in msg):
                return msg
            if isinstance(msg, dict) and "method" in msg:
                continue                # notification or server->client request
            if len(anomalies) < _LIST_CAP:
                anomalies.append(text[:_LINE_CAP])
        return None

    def drain_pending(self, grace: float = 0.4) -> None:
        """Pull whatever the reader threads have queued (post-exit stderr)."""
        end = time.time() + grace
        while time.time() < end:
            try:
                tag, line = self.q.get(timeout=0.05)
            except queue.Empty:
                if self.proc.poll() is not None:
                    # give the threads a beat to deliver the EOF markers
                    try:
                        tag, line = self.q.get(timeout=0.1)
                    except queue.Empty:
                        return
                else:
                    continue
            if tag == "err" and line is not None:
                self.stderr_lines.append(line.rstrip("\n")[:_STDERR_LINE_CAP])
                del self.stderr_lines[:-_STDERR_KEEP]
            elif tag == "out" and line is None:
                self._stdout_eof = True

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.terminate()
            self.proc.wait(timeout=2)
        except Exception:
            try:
                self.proc.kill()
                self.proc.wait(timeout=2)
            except Exception:
                pass


def _stderr_tail(session: _Session) -> List[str]:
    tail = [ln for ln in session.stderr_lines if ln.strip()]
    return [ln[:_LINE_CAP] for ln in tail[-5:]]


# --- secret scrubbing ---------------------------------------------------------
# A finding must never echo a secret back at the user: servers print
# their argv and environment to stderr when they crash, and the fix
# texts quote the command line.  Scrub (a) every env value from the
# config entry and (b) every argument that follows / fills a
# secret-looking flag (--api-key, --token=..., ...).  Values shorter
# than 4 chars are not scrubbed — replacing them would mangle
# unrelated text (documented limitation).

_SECRET_FLAG = re.compile(
    r"^--?[A-Za-z0-9_-]*(key|token|secret|pass(?:word)?|auth|cred)"
    r"[A-Za-z0-9_-]*$", re.IGNORECASE)
_SECRET_KV = re.compile(
    r"^--?[A-Za-z0-9_-]*(key|token|secret|pass(?:word)?|auth|cred)"
    r"[A-Za-z0-9_-]*=(.+)$", re.IGNORECASE)
_MIN_SECRET_LEN = 4


def _collect_secrets(argv: List[str], env_extra: Dict[str, str]) -> List[str]:
    secrets = set()
    for value in (env_extra or {}).values():
        text = str(value)
        if len(text) >= _MIN_SECRET_LEN:
            secrets.add(text)
    args = argv[1:]
    for i, arg in enumerate(args):
        match = _SECRET_KV.match(arg)
        if match and len(match.group(2)) >= _MIN_SECRET_LEN:
            secrets.add(match.group(2))
        if (_SECRET_FLAG.match(arg) and i + 1 < len(args)
                and len(args[i + 1]) >= _MIN_SECRET_LEN):
            secrets.add(args[i + 1])
    return sorted(secrets, key=len, reverse=True)


def _scrub(value: Any, secrets: List[str]) -> Any:
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, "***")
        return value
    if isinstance(value, list):
        return [_scrub(item, secrets) for item in value]
    if isinstance(value, dict):
        return {key: _scrub(item, secrets) for key, item in value.items()}
    return value


def probe_server(argv: List[str], env_extra: Dict[str, str], path_env: str,
                 timeout: float, server_label: str) -> Tuple[Optional[str], str, str, Dict[str, Any]]:
    """Run one server.  Returns (cause, message, fix, details).

    ``cause`` is None when the server is healthy.
    """
    env = dict(os.environ)
    env["PATH"] = path_env
    for key, value in (env_extra or {}).items():
        env[str(key)] = str(value)
    command_line = " ".join(argv)

    try:
        session = _Session(argv, env)
    except FileNotFoundError:
        if os.path.exists(argv[0]):
            # The file is right there — the ENOENT is for the
            # interpreter named in its #! line, which does not exist.
            return (models.COMMAND_NOT_FOUND,
                    f"\"{argv[0]}\" exists, but it could not be launched: "
                    "the interpreter named in its first line (the #! "
                    "shebang) does not exist on this machine — the "
                    "'no such file' is about the interpreter, not the "
                    "script.",
                    f"Fix the shebang line of {argv[0]} to name an "
                    "interpreter that exists (e.g. #!/usr/bin/env "
                    "python3), or set \"command\" to the interpreter "
                    "and pass the script in \"args\".", {})
        return (models.COMMAND_NOT_FOUND,
                f"\"{argv[0]}\" could not be launched: no such file.",
                models.FIXES[models.COMMAND_NOT_FOUND].format(
                    command=argv[0], path="(config)"), {})
    except PermissionError:
        return (models.NOT_EXECUTABLE,
                f"\"{argv[0]}\" exists but is not executable.",
                models.FIXES[models.NOT_EXECUTABLE].format(
                    command=argv[0], path="(config)"), {})
    except OSError as exc:
        # e.g. ENOEXEC — an executable file the kernel cannot run at
        # all, classically a script with no #! line.
        return (models.NOT_EXECUTABLE,
                f"\"{argv[0]}\" could not be executed ({exc.strerror or exc}). "
                "For a script, the usual cause is a missing #! first "
                "line (shebang) naming its interpreter.",
                f"Add a shebang line to {argv[0]} (e.g. "
                "#!/usr/bin/env python3) and keep it executable "
                "(chmod +x), or set \"command\" to the interpreter "
                "and pass the script in \"args\".", {})

    secrets = _collect_secrets(argv, env_extra)
    try:
        cause, message, fix, details = _handshake(session, timeout,
                                                  command_line)
    finally:
        session.close()
    if secrets:
        message = _scrub(message, secrets)
        fix = _scrub(fix, secrets)
        details = _scrub(details, secrets)
    return cause, message, fix, details


def _handshake(session: _Session, timeout: float,
               command_line: str) -> Tuple[Optional[str], str, str, Dict[str, Any]]:
    pollution: List[str] = []
    anomalies: List[str] = []
    deadline = time.time() + timeout
    try:
        session.send({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "mcpdoctor", "version": __version__},
            },
        })
    except (BrokenPipeError, OSError):
        pass

    response = session.read_until(1, deadline, pollution, anomalies)
    session.drain_pending()
    exit_code = session.proc.poll()
    details: Dict[str, Any] = {}
    if session.stderr_lines:
        details["stderr_tail"] = _stderr_tail(session)
    if exit_code is not None:
        details["exit_code"] = exit_code

    if response is None:
        stderr_text = "\n".join(session.stderr_lines)
        if pollution or anomalies:
            seen = (pollution + anomalies)[0]
            return (models.INVALID_RESPONSE,
                    "The server answered the initialize handshake with output "
                    "that is not valid JSON-RPC.",
                    models.FIXES[models.INVALID_RESPONSE].format(
                        detail=f"first output line was {seen!r}",
                        command_line=command_line),
                    details)
        if exit_code is not None:
            missing_env = _detect_missing_env(stderr_text)
            fix = models.FIXES[models.PROCESS_EXITED_EARLY].format(
                exit_code=exit_code, command_line=command_line)
            message = (f"The server process exited with code {exit_code} "
                       "before answering the initialize handshake.")
            if exit_code == 0:
                message += (" A clean exit with no answer usually means "
                            "the entry point forks/daemonizes, waits for "
                            "something else, or is not a stdio MCP server "
                            "at all.")
            if missing_env:
                details["missing_env_var"] = missing_env
                message += (f" Its stderr names the missing environment "
                            f"variable {missing_env}.")
                fix = (f"Set {missing_env} in the \"env\" block of this "
                       f"server's config entry (the server crashes without "
                       f"it). Full error: run {command_line} by hand. ") + fix
            return (models.PROCESS_EXITED_EARLY, message, fix, details)
        unfinished = session.unfinished.strip()
        if unfinished:
            details["unfinished_output"] = unfinished
            if unfinished.startswith(("{", "[")):
                what = "the start of a message"
                detail = ("Every JSON-RPC message must end with a newline. "
                          "Check that the server writes the whole message, "
                          "ends it with \"\\n\", and flushes stdout.")
            else:
                what = "text"
                detail = ("If it is a prompt, nobody can answer it: stdin "
                          "carries JSON-RPC. Pass the value in \"env\" or "
                          "\"args\" instead. If it is a log, write it to "
                          "stderr.")
            return (models.UNFINISHED_OUTPUT,
                    f"No response to initialize within {timeout:g}s — the "
                    f"server wrote {what} to stdout without a newline and "
                    f"then went quiet: {unfinished!r}.",
                    models.FIXES[models.UNFINISHED_OUTPUT].format(
                        text=unfinished, detail=detail),
                    details)
        return (models.TIMEOUT,
                f"No response to initialize within {timeout:g}s — the "
                "process is alive but silent.",
                models.FIXES[models.TIMEOUT].format(timeout=f"{timeout:g}"),
                details)

    if "error" in response:
        err = response.get("error") or {}
        err_text = f"code {err.get('code')}: {err.get('message')}"
        details["init_error"] = err_text
        return (models.INIT_ERROR,
                f"The server rejected initialize with a JSON-RPC error ({err_text}).",
                models.FIXES[models.INIT_ERROR].format(
                    error=err_text, path="(config)"),
                details)

    result = response.get("result") or {}
    server_info = result.get("serverInfo") or {}
    details["server_name"] = server_info.get("name")
    details["server_version"] = server_info.get("version")
    details["protocol_version"] = result.get("protocolVersion")

    if pollution:
        details["stdout_pollution"] = pollution[:5]
        return (models.STDOUT_POLLUTION,
                f"The server answered initialize, but printed "
                f"{len(pollution)} non-JSON line(s) to stdout first — "
                "strict clients refuse the connection.",
                models.FIXES[models.STDOUT_POLLUTION].format(
                    lines=len(pollution), first=pollution[0]),
                details)

    # --- tools/list ---------------------------------------------------------
    try:
        session.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        session.send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    except (BrokenPipeError, OSError):
        return (models.TOOLS_LIST_FAILED, "The connection dropped before tools/list.",
                models.FIXES[models.TOOLS_LIST_FAILED].format(detail="connection dropped"),
                details)

    tools_pollution: List[str] = []
    tools_anomalies: List[str] = []
    tools_response = session.read_until(2, time.time() + timeout,
                                        tools_pollution, tools_anomalies)
    if tools_response is None or "error" in (tools_response or {}):
        if tools_response and "error" in tools_response:
            err = tools_response.get("error") or {}
            detail = f"JSON-RPC error {err.get('code')}: {err.get('message')}"
        else:
            detail = f"no tools/list response within {timeout:g}s"
        details["tools_list_error"] = detail
        return (models.TOOLS_LIST_FAILED,
                f"initialize succeeded but tools/list failed ({detail}).",
                models.FIXES[models.TOOLS_LIST_FAILED].format(detail=detail),
                details)

    tools = (tools_response.get("result") or {}).get("tools") or []
    details["tool_count"] = len(tools)
    details["tool_names"] = [t.get("name") for t in tools if isinstance(t, dict)]
    blob = json.dumps(tools)
    details["tool_definition_chars"] = len(blob)
    details["tool_definition_tokens_est"] = int(math.ceil(len(blob) / 4))
    name = server_info.get("name") or "server"
    version = server_info.get("version") or "?"
    message = (f"Healthy — {name} {version} answered initialize and "
               f"tools/list with {len(tools)} tool(s); tool definitions are "
               f"{len(blob)} chars ≈ ~{details['tool_definition_tokens_est']} "
               "tokens (rough estimate, chars/4).")
    return (None, message, "", details)
