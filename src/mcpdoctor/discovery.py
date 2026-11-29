"""Discovery of MCP client config files.

Knows where each supported client keeps its MCP configuration on macOS,
Linux and Windows.  Discovery never creates or modifies anything — it only
reports which candidate files exist.

Windows paths (included in the table; on Windows they are resolved through
%APPDATA% / the user profile):

===================  ==========================================================
Client               Windows path
===================  ==========================================================
Claude Desktop       %APPDATA%\\Claude\\claude_desktop_config.json
Claude Code          %USERPROFILE%\\.claude.json  (+ project .mcp.json)
Cursor               %USERPROFILE%\\.cursor\\mcp.json
VS Code              %APPDATA%\\Code\\User\\mcp.json
Codex                %USERPROFILE%\\.codex\\config.toml
===================  ==========================================================
"""

from __future__ import annotations

import dataclasses
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional


@dataclasses.dataclass(frozen=True)
class ClientDef:
    key: str
    name: str
    top_key: Optional[str]      # JSON top-level key holding the servers
    fmt: str                    # "json" or "toml"


CLIENTS: Dict[str, ClientDef] = {
    "claude-desktop": ClientDef("claude-desktop", "Claude Desktop", "mcpServers", "json"),
    "claude-code": ClientDef("claude-code", "Claude Code", "mcpServers", "json"),
    "cursor": ClientDef("cursor", "Cursor", "mcpServers", "json"),
    "vscode": ClientDef("vscode", "VS Code", "servers", "json"),
    "codex": ClientDef("codex", "Codex", None, "toml"),
}


@dataclasses.dataclass
class ConfigSource:
    client_key: str
    client_name: str
    path: Path
    fmt: str
    top_key: Optional[str]
    exists: bool


def _appdata(environ: Dict[str, str]) -> Path:
    appdata = environ.get("APPDATA")
    if appdata:
        return Path(appdata)
    return Path.home() / "AppData" / "Roaming"


def client_config_path(client_key: str, home: Path, platform: str,
                       environ: Dict[str, str]) -> Path:
    """The canonical config path for one client on one platform."""
    if client_key == "claude-desktop":
        if platform == "darwin":
            return home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
        if platform == "win32":
            return _appdata(environ) / "Claude" / "claude_desktop_config.json"
        return home / ".config" / "Claude" / "claude_desktop_config.json"
    if client_key == "claude-code":
        return home / ".claude.json"
    if client_key == "cursor":
        return home / ".cursor" / "mcp.json"
    if client_key == "vscode":
        if platform == "darwin":
            return home / "Library" / "Application Support" / "Code" / "User" / "mcp.json"
        if platform == "win32":
            return _appdata(environ) / "Code" / "User" / "mcp.json"
        return home / ".config" / "Code" / "User" / "mcp.json"
    if client_key == "codex":
        return home / ".codex" / "config.toml"
    raise KeyError(client_key)


def collect_sources(home: Optional[Path] = None, platform: Optional[str] = None,
                    environ: Optional[Dict[str, str]] = None,
                    include_project: bool = True,
                    cwd: Optional[Path] = None) -> List[ConfigSource]:
    """All candidate config sources for a home directory (existing or not)."""
    home = home or Path.home()
    platform = platform or sys.platform
    environ = environ if environ is not None else dict(os.environ)
    sources: List[ConfigSource] = []
    for key, cdef in CLIENTS.items():
        path = client_config_path(key, home, platform, environ)
        sources.append(ConfigSource(key, cdef.name, path, cdef.fmt,
                                    cdef.top_key, path.is_file()))
        if key == "claude-code" and include_project:
            project = (cwd or Path.cwd()) / ".mcp.json"
            sources.append(ConfigSource(
                "claude-code", "Claude Code (project)", project, "json",
                "mcpServers", project.is_file()))
    return sources


def infer_client(path: Path) -> ClientDef:
    """Best-effort client identification for an explicit --config path."""
    name = path.name.lower()
    if path.suffix == ".toml":
        return CLIENTS["codex"]
    if name == "claude_desktop_config.json":
        return CLIENTS["claude-desktop"]
    if ".cursor" in [p.lower() for p in path.parts]:
        return CLIENTS["cursor"]
    # Peek at the top-level key: VS Code is the odd one out ("servers").
    try:
        import json
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and "servers" in data and "mcpServers" not in data:
            return CLIENTS["vscode"]
    except Exception:
        pass
    return CLIENTS["claude-code"]
