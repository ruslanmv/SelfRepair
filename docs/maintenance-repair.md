# One offline maintenance attempt

This opt-in review path requires `SELFREPAIR_ENV=test`, a private local database and explicit injected ports. It does not change the manual worker, production authentication, API, scheduler or PR client. Never set the test environment on a deployed service.

## Keep the evidence separate

1. An operator selects a masked incident key, repository, exact base, approved file tuple, expected wrong greeting, verifier, independent fixture pin, case, criteria and guard IDs. A trusted grant reader returns that binding and a one-attempt limit. The durable ledger consumes the slot. The grant reader must continue to attest the same limit and scope until the decision. Revocation or pause invalidates eligibility.
2. The independent observer must first reproduce the same regression. Timeouts, rate limits and connection failures never enter the repair queue. Missing isolation, demo mode, a demo or stub response, altered scope and mismatched base prevent eligibility. The existing GitPilot plan parser, dry-run request builder and workspace checks are reused. Only a pinned, required sandbox profile is requested.
3. The trusted sandbox adapter owns two readings, one per checkout. Normalize to the case binding, patch digest or null for baseline, verifier, isolated environment, demo flag, call count, exact result classification and the paired replay run digest. A raw worker result or an exit code is insufficient. The [MatrixLab observer](https://github.com/agent-matrix/matrixlab/pull/28) at `636e32ecdaab58a944eb3844515d2562e1c638f2` is pinned to the original source. The offline test models this boundary. Do not loosen that production pin to accept a candidate.
4. An independent [LangReplay reader](https://github.com/ruslanmv/LangReplay/pull/5) at `b6e2353691dbea281057a95e555211565ffd1ed1` supplies the evaluated verdict. Compare both run IDs, baseline failure, candidate pass, every criterion, guard identity, unchanged controls, fixture, patch and base. Recheck cancellation before recording and returning eligibility.

Only a state and references leave the gate. Eligibility is a test decision for a human reviewer. There is no action to publish a draft, push a branch, call a live service, reserve money or deploy. Do not use the test decision as a grant.

## Exercise and withdraw

Use a disposable checkout with backend development dependencies. Run `SELFREPAIR_ENV=test python -m pytest -q tests/unit/test_lm_repair_gate.py`. The paired job adds the pinned LangReplay source to the test import path. The seeded regression uses the real patch applicator and evaluator on local data. The base identifier, isolation adapter and single GitPilot response are fixtures. The ordinary suite skips the paired case if LangReplay is absent.

Call `RepairGate.pause()` to stop intake and revoke running and eligible rows. Keep the database for review. A crash can leave a running row. Reconcile it manually without issuing a second attempt. Discard only the disposable working directory. To withdraw the pilot remove the maintenance module, its focused tests and check, leaving the existing manual repair pipeline unchanged.
