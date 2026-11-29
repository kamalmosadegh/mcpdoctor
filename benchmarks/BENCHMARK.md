# mcpdoctor benchmark — 20 fixture cases

Each case is a real config file (and, for the live-run cases, a real server process) with a known planted truth. The doctor's verdict counts as correct only if healthy/broken, the failing stage, and the exact cause code all match. The same cases are the pytest suite (tests/test_mcpdoctor.py).

| # | Case | Verdict | Time |
|---|------|---------|------|
| 1 | 01_healthy_minimal | correct | 0.43s |
| 2 | 02_real_tokenslim_mcp | correct | 1.42s |
| 3 | 03_healthy_vscode_format | correct | 0.43s |
| 4 | 04_trailing_comma | correct | 0.00s |
| 5 | 05_comment_in_json | correct | 0.00s |
| 6 | 06_truncated_json | correct | 0.00s |
| 7 | 07_wrong_top_level_key | correct | 0.00s |
| 8 | 08_args_as_string | correct | 0.00s |
| 9 | 09_missing_command | correct | 0.00s |
| 10 | 10_command_not_found | correct | 0.00s |
| 11 | 11_gui_path | correct | 0.00s |
| 12 | 12_exits_early_traceback | correct | 0.17s |
| 13 | 13_stdout_pollution | correct | 0.43s |
| 14 | 14_timeout | correct | 2.41s |
| 15 | 15_invalid_response | correct | 0.17s |
| 16 | 16_init_error | correct | 0.43s |
| 17 | 17_missing_env_var | correct | 0.17s |
| 18 | 18_non_executable | correct | 0.00s |
| 19 | 19_no_config_found | correct | 0.00s |
| 20 | 20_end_to_end_mixed | correct | 2.58s |

**Accuracy: 20/20 cases correct.** Median diagnosis time 0.08s; total 8.64s across 20 scored cases (timeouts planted at 2s account for part of the total).

Framing note: the "up to 3 hours" figure for manual MCP setup is the install guides' claim for a first-time manual install (mcpindex.dev, *How to Install MCP Servers — The Installation Trap*), not a measurement made here. What is measured here is only the doctor's accuracy and speed on these fixtures.

---

**0.1.1 re-verification (2026-11-29):** the benchmark was re-run after the hardening pass — still **20/20 correct**, median **0.08s** (total 8.93s this run; per-case times above are the original 0.1.0 run and are left as recorded). The 31 added hardening regression tests (tests/test_hardening.py) are deliberately *not* part of this table: they pin robustness behaviour (no crash, no leak, bounded memory), not diagnosis accuracy on planted faults.
