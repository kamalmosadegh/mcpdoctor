"""Data model for mcpdoctor findings.

Every check produces a :class:`Finding`.  A finding is either healthy
(``ok=True``, ``cause=None``) or it names exactly one stage and one cause
code, a plain-English explanation, and the exact fix.
"""

from __future__ import annotations

import dataclasses
from typing import Any, Dict, Optional

# --- stages (in the order they run) -----------------------------------------
STAGE_DISCOVERY = "discovery"
STAGE_PARSE = "parse"
STAGE_SCHEMA = "schema"
STAGE_RESOLVE = "resolve"
STAGE_RUN = "run"

# --- cause codes --------------------------------------------------------------
CONFIG_PARSE_ERROR = "CONFIG_PARSE_ERROR"      # generic JSON/TOML syntax failure
TRAILING_COMMA = "TRAILING_COMMA"              # , before } or ] — JSON forbids it
COMMENT_IN_JSON = "COMMENT_IN_JSON"            # // or /* */ in a .json config
WRONG_TOP_LEVEL_KEY = "WRONG_TOP_LEVEL_KEY"    # e.g. "mcpServers" in a VS Code file
SCHEMA_ERROR = "SCHEMA_ERROR"                  # top level / container has wrong shape
MISSING_COMMAND = "MISSING_COMMAND"            # entry has no usable "command"
COMMAND_EMBEDDED_ARGS = "COMMAND_EMBEDDED_ARGS"  # "npx -y srv" as one string
INVALID_FIELD = "INVALID_FIELD"                # a field has the wrong type
COMMAND_NOT_FOUND = "COMMAND_NOT_FOUND"        # resolves on no PATH at all
GUI_PATH = "GUI_PATH"                          # shell PATH yes, GUI-app PATH no
NOT_EXECUTABLE = "NOT_EXECUTABLE"              # file exists but cannot be executed
PROCESS_EXITED_EARLY = "PROCESS_EXITED_EARLY"  # died before answering initialize
STDOUT_POLLUTION = "STDOUT_POLLUTION"          # non-JSON lines on stdout
TIMEOUT = "TIMEOUT"                            # no answer within the timeout
UNFINISHED_OUTPUT = "UNFINISHED_OUTPUT"        # text on stdout, but no newline after it
INVALID_RESPONSE = "INVALID_RESPONSE"          # answered, but not valid JSON-RPC
INIT_ERROR = "INIT_ERROR"                      # JSON-RPC error object to initialize
TOOLS_LIST_FAILED = "TOOLS_LIST_FAILED"        # initialize OK, tools/list failed


@dataclasses.dataclass
class Finding:
    client: str                 # human client name, e.g. "Claude Desktop"
    client_key: str             # machine key, e.g. "claude-desktop"
    config_path: str            # path of the config file checked
    server: str                 # server entry name ("(config file)" for file-level)
    ok: bool
    stage: Optional[str] = None         # failing stage (None when ok/skipped)
    cause: Optional[str] = None         # cause code (None when ok/skipped)
    message: str = ""                   # plain-English explanation
    fix: str = ""                       # the exact remedy
    skipped: bool = False               # e.g. remote (URL) servers in v0.1
    details: Dict[str, Any] = dataclasses.field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)


# --- fix texts ------------------------------------------------------------------
# One entry per cause; ``str.format`` placeholders are filled by the checks.
FIXES = {
    TRAILING_COMMA: (
        "Remove the trailing comma at line {line} of {path} — JSON does not "
        "allow a comma before a closing brace/bracket, and most clients "
        "respond by silently loading zero servers."
    ),
    COMMENT_IN_JSON: (
        "Remove the comment from {path} — plain JSON has no comments, and "
        "most clients respond to a comment by silently loading zero servers. "
        "If you need notes, keep them in a separate file."
    ),
    CONFIG_PARSE_ERROR: (
        "Fix the syntax error at line {line}, column {col} of {path} "
        "({err}). Until the file parses, the client loads none of its servers."
    ),
    WRONG_TOP_LEVEL_KEY: (
        "Rename the top-level key in {path} from \"{found}\" to \"{expected}\" "
        "— {client} only reads \"{expected}\", so every server under "
        "\"{found}\" is invisible to it."
    ),
    SCHEMA_ERROR: "Fix the structure of {path}: {detail}",
    MISSING_COMMAND: (
        "Add a \"command\" string to the \"{server}\" entry in {path}, e.g. "
        "\"command\": \"npx\" or an absolute path to the server executable. "
        "Without it the client has nothing to launch."
    ),
    COMMAND_EMBEDDED_ARGS: (
        "\"command\" must be a single executable — clients do not run it "
        "through a shell, so the whole string \"{command}\" is treated as "
        "one program name and never found. Split it in {path} into "
        "\"command\": \"{exe}\" and \"args\": {args}."
    ),
    INVALID_FIELD: (
        "Fix the \"{field}\" field of the \"{server}\" entry in {path}: {detail}"
    ),
    COMMAND_NOT_FOUND: (
        "\"{command}\" was not found on your shell PATH or on the minimal "
        "PATH a GUI app sees. Install it, or replace \"command\" in {path} "
        "with the absolute path to the executable."
    ),
    GUI_PATH: (
        "\"{command}\" resolves in your terminal (at {resolved}) but is NOT "
        "on the minimal PATH that GUI apps like {client} inherit, so the "
        "client fails with a silent spawn ENOENT. Replace \"command\" in "
        "{path} with the absolute path \"{resolved}\"."
    ),
    NOT_EXECUTABLE: (
        "\"{command}\" exists but is not executable. Run: chmod +x "
        "\"{command}\" — or point \"command\" in {path} at the real executable."
    ),
    PROCESS_EXITED_EARLY: (
        "The server process exits (code {exit_code}) before answering. Run "
        "it by hand to see the crash: {command_line}. Last stderr lines are "
        "shown above; fix that error first (missing dependency, bad flag, "
        "or missing environment variable are the usual causes)."
    ),
    STDOUT_POLLUTION: (
        "The server prints non-JSON text to stdout ({lines} line(s), first: "
        "{first!r}). Stdout is the JSON-RPC channel — move all logging to "
        "stderr (or a file); strict clients drop the connection when the "
        "first line is not JSON."
    ),
    TIMEOUT: (
        "The server produced no response to initialize within {timeout}s. "
        "Run it by hand and check it is a stdio MCP server waiting on stdin "
        "(not an HTTP server, not waiting for interactive input, not stuck "
        "downloading packages — if it uses npx, pre-run it once so the "
        "package is cached)."
    ),
    UNFINISHED_OUTPUT: (
        "The server wrote {text!r} to stdout and never ended the line. "
        "{detail}"
    ),
    INVALID_RESPONSE: (
        "The server answered, but its output is not valid JSON-RPC "
        "({detail}). Check that {command_line} really starts an MCP stdio "
        "server and that nothing else (a shell banner, a wrapper script, a "
        "debug print) writes to its stdout."
    ),
    INIT_ERROR: (
        "The server rejected the initialize handshake: {error}. Fix that "
        "server-side error (commonly a missing/invalid API key in the "
        "\"env\" block of {path}, or an incompatible protocol version)."
    ),
    TOOLS_LIST_FAILED: (
        "The server answered initialize but tools/list failed ({detail}). "
        "It connects, but clients will show it with no tools — fix the "
        "server-side error in its tools/list handler."
    ),
}
