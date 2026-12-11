Debug a SelfRepair failure: $ARGUMENTS (a failing test id, error message, or CI run/PR).

1. Read CLAUDE.md. Confirm you are on a task branch from `ultimate`, not `master`.
2. Reproduce: run the narrowest failing command (`.venv/bin/pytest <id> -x -vv`). For CI, use the `ecosystem-debug` MCP tools `ci_status` / `ci_failure_log` if available, else `gh api` for the check run's annotations and job log. If the job never started, report the infrastructure cause and stop.
3. Locate the root cause by reading the code path and recent changes (`git log -p -- <file>`). State the cause before changing anything.
4. Add a regression test that fails, make the smallest fix, re-run that test, then the full unit suite and `ruff check selfrepair tests`.
5. Keep fail-closed auth defaults (runtime_mode, service key, session-only org) intact.
6. Summarize cause, fix, commands and results. Commit/PR only when asked; PRs target `ultimate`.
