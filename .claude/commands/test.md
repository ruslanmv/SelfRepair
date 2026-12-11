Run SelfRepair's CI-equivalent checks and report exact results. Arguments: $ARGUMENTS (optional test path or -k expression).

1. Ensure `.venv` exists (`make install-backend` if not; installing needs network approval).
2. If arguments were given, run `.venv/bin/pytest tests/unit -q -x $ARGUMENTS` first.
3. Run `.venv/bin/pytest tests/unit -q` and `.venv/bin/ruff check selfrepair tests`.
4. Report pass/fail/skip counts, each failure's test id and first error line, and anything that did not run and why. Do not change code in this command.
