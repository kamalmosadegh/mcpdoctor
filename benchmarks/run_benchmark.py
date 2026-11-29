#!/usr/bin/env python3
"""Benchmark: run mcpdoctor over all 20 fixture cases and score it.

For every case in tests/cases.py (the same cases the pytest suite runs)
this records the wall-clock diagnosis time and whether the verdict —
healthy/broken plus the exact cause code — matches the planted truth.

Usage:
    python benchmarks/run_benchmark.py [--out benchmarks/BENCHMARK.md]

The framing matters: the "up to 3 hours" figure sometimes quoted for
manual MCP setup is the install guides' claim for a first-time manual
install (mcpindex.dev, "How to Install MCP Servers — The Installation
Trap"), NOT something measured here.  What is measured here is only:
diagnosis accuracy on these 20 fixtures, and how long the doctor takes.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import cases  # noqa: E402
from mcpdoctor import checks, cli, discovery  # noqa: E402


def evaluate_config_case(case) -> bool:
    cdef = discovery.CLIENTS[case["client"]]
    source = discovery.ConfigSource(cdef.key, cdef.name, case["path"],
                                    cdef.fmt, cdef.top_key, True)
    findings = checks.diagnose_source(source, timeout=case["timeout"],
                                      **case.get("diagnose_kwargs", {}))
    if case["server"] is None:
        matches = findings
    else:
        matches = [f for f in findings if f.server == case["server"]]
    if len(matches) != 1:
        return False
    f = matches[0]
    return f.ok is case["ok"] and f.cause == case["cause"] and (
        case["stage"] is None or f.stage == case["stage"])


def evaluate_home_case(case) -> bool:
    sources = discovery.collect_sources(home=case["home"], include_project=False)
    verdicts = {}
    for source in sources:
        if not source.exists:
            continue
        for finding in checks.diagnose_source(
                source, timeout=case.get("timeout", 10.0)):
            verdicts[(finding.client_key, finding.server)] = (
                finding.ok, finding.cause)
    if verdicts != case["expect"]:
        return False
    with contextlib.redirect_stdout(io.StringIO()):
        code = cli.main(["--home", str(case["home"])])
    return code == case["exit"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", metavar="PATH",
                        help="also write the markdown report to PATH")
    args = parser.parse_args()

    rows = []
    with tempfile.TemporaryDirectory(prefix="mcpdoctor-bench-") as tmp:
        built = cases.build_all(Path(tmp))
        for case in built:
            if case["kind"] == "skip":
                rows.append((case["name"], "SKIPPED", None, case["skip"]))
                continue
            start = time.perf_counter()
            try:
                if case["kind"] == "config":
                    correct = evaluate_config_case(case)
                else:
                    correct = evaluate_home_case(case)
            except Exception as exc:  # a crash is an incorrect diagnosis
                rows.append((case["name"], "ERROR", time.perf_counter() - start,
                             f"{type(exc).__name__}: {exc}"))
                continue
            elapsed = time.perf_counter() - start
            rows.append((case["name"], "correct" if correct else "WRONG",
                         elapsed, ""))

    scored = [r for r in rows if r[1] in ("correct", "WRONG", "ERROR")]
    correct_count = sum(1 for r in scored if r[1] == "correct")
    times = [r[2] for r in scored if r[2] is not None]
    median = statistics.median(times) if times else 0.0
    total = sum(times)

    lines = []
    lines.append("# mcpdoctor benchmark — 20 fixture cases")
    lines.append("")
    lines.append("Each case is a real config file (and, for the live-run "
                 "cases, a real server process) with a known planted truth. "
                 "The doctor's verdict counts as correct only if healthy/"
                 "broken, the failing stage, and the exact cause code all "
                 "match. The same cases are the pytest suite "
                 "(tests/test_mcpdoctor.py).")
    lines.append("")
    lines.append("| # | Case | Verdict | Time |")
    lines.append("|---|------|---------|------|")
    for i, (name, verdict, elapsed, note) in enumerate(rows, 1):
        t = f"{elapsed:.2f}s" if elapsed is not None else "—"
        label = verdict + (f" ({note})" if note else "")
        lines.append(f"| {i} | {name} | {label} | {t} |")
    lines.append("")
    lines.append(f"**Accuracy: {correct_count}/{len(scored)} cases correct.** "
                 f"Median diagnosis time {median:.2f}s; total {total:.2f}s "
                 f"across {len(scored)} scored cases (timeouts planted at "
                 "2s account for part of the total).")
    lines.append("")
    lines.append("Framing note: the \"up to 3 hours\" figure for manual "
                 "MCP setup is the install guides' claim for a first-time "
                 "manual install (mcpindex.dev, *How to Install MCP "
                 "Servers — The Installation Trap*), not a measurement "
                 "made here. What is measured here is only the doctor's "
                 "accuracy and speed on these fixtures.")
    lines.append("")
    report = "\n".join(lines)
    print(report)
    if args.out:
        Path(args.out).write_text(report, encoding="utf-8")
    return 0 if correct_count == len(scored) else 1


if __name__ == "__main__":
    sys.exit(main())
