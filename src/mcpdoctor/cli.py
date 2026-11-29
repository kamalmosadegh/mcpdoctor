"""Command-line interface for mcpdoctor.

Exit codes: 0 = every checked server is healthy, 1 = at least one
server is broken, 2 = no client configs found (nothing to check).
Env values from configs are never printed — key names only.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__, checks, discovery, models


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mcpdoctor",
        description="Diagnose why your MCP servers won't connect. "
                    "Read-only: never modifies your configs.")
    parser.add_argument("--config", metavar="PATH",
                        help="check one config file instead of discovering "
                             "client configs")
    parser.add_argument("--client", choices=sorted(discovery.CLIENTS),
                        help="which client the --config file belongs to "
                             "(default: inferred from the path/content)")
    parser.add_argument("--home", metavar="DIR",
                        help="use DIR as the home directory to search "
                             "(default: your real home)")
    parser.add_argument("--timeout", type=float, default=10.0, metavar="SEC",
                        help="per-server handshake timeout (default: 10)")
    parser.add_argument("--json", action="store_true",
                        help="print a machine-readable JSON report")
    parser.add_argument("--version", action="version",
                        version=f"mcpdoctor {__version__}")
    return parser


def _sources_for(args) -> List[discovery.ConfigSource]:
    if args.config:
        path = Path(args.config).expanduser()
        if args.client:
            cdef = discovery.CLIENTS[args.client]
        else:
            cdef = discovery.infer_client(path)
        return [discovery.ConfigSource(cdef.key, cdef.name, path, cdef.fmt,
                                       cdef.top_key, path.is_file())]
    home = Path(args.home).expanduser() if args.home else None
    return discovery.collect_sources(home=home)


def _format_human(sources: List[discovery.ConfigSource],
                  findings: List[models.Finding],
                  checked_files: int) -> str:
    lines: List[str] = []
    lines.append(f"mcpdoctor {__version__} — read-only diagnosis")
    lines.append("")
    if checked_files == 0:
        lines.append("No MCP client configs found. Looked in:")
        for src in sources:
            lines.append(f"  - {src.client_name}: {src.path}")
        lines.append("")
        lines.append("Nothing to check — add a server to one of these "
                     "clients first, or point --config at a file.")
        return "\n".join(lines)

    by_config: dict = {}
    for finding in findings:
        by_config.setdefault(finding.config_path, []).append(finding)

    for config_path, group in by_config.items():
        first = group[0]
        lines.append(f"{first.client} — {config_path}")
        for f in group:
            if f.skipped:
                lines.append(f"  – {f.server}: skipped — {f.message}")
            elif f.ok:
                lines.append(f"  ✓ {f.server}: {f.message}")
            else:
                lines.append(f"  ✗ {f.server} [{f.stage}/{f.cause}] {f.message}")
                if f.details.get("stderr_tail"):
                    lines.append("      stderr (last lines):")
                    for ln in f.details["stderr_tail"]:
                        lines.append(f"        {ln}")
                if f.fix:
                    lines.append(f"      Fix: {f.fix}")
        lines.append("")

    healthy = sum(1 for f in findings if f.ok and not f.skipped)
    broken = sum(1 for f in findings if not f.ok)
    skipped = sum(1 for f in findings if f.skipped)
    lines.append(f"Summary: {healthy} healthy, {broken} broken, "
                 f"{skipped} skipped — across {checked_files} config file(s).")
    return "\n".join(lines)


def run(args: argparse.Namespace) -> int:
    sources = _sources_for(args)
    existing = [s for s in sources if s.exists]

    if args.config and not existing:
        # An explicit --config that is missing (or a directory) is a
        # user error, not "no configs found" — say so plainly.
        problem = (f"config file not found (or not a file): "
                   f"{Path(args.config).expanduser()}")
        if args.json:
            payload = {
                "version": __version__,
                "error": problem,
                "configs_checked": [],
                "configs_looked_for": [
                    {"client": s.client_name, "path": str(s.path),
                     "found": s.exists} for s in sources],
                "servers": [],
                "summary": {"healthy": 0, "broken": 0, "skipped": 0},
            }
            print(json.dumps(payload, indent=2))
        else:
            print(f"mcpdoctor: {problem}", file=sys.stderr)
        return 2
    findings: List[models.Finding] = []
    for source in existing:
        findings.extend(checks.diagnose_source(source, timeout=args.timeout))

    if args.json:
        payload = {
            "version": __version__,
            "configs_checked": [str(s.path) for s in existing],
            "configs_looked_for": [
                {"client": s.client_name, "path": str(s.path), "found": s.exists}
                for s in sources],
            "servers": [f.to_dict() for f in findings],
            "summary": {
                "healthy": sum(1 for f in findings if f.ok and not f.skipped),
                "broken": sum(1 for f in findings if not f.ok),
                "skipped": sum(1 for f in findings if f.skipped),
            },
        }
        print(json.dumps(payload, indent=2))
    else:
        print(_format_human(sources, findings, len(existing)))

    if not existing:
        return 2
    return 1 if any(not f.ok for f in findings) else 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout must be a positive number of seconds")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
