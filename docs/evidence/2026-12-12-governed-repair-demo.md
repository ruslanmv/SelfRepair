# Governed repair demo: evidence (ECO-024)

Date: 2026-12-12 · SelfRepair `ultimate` at `b68aa41` plus the demo (`tests/e2e/agent_repair/`) · coder: **variant A, a deterministic stub GitPilot (demo)** · design: ecosystem `operations/ECO-024-governed-repair-demo.md` · issue: ecosystem #45

## What this shows

A repair goes from evidence to a reviewable draft pull request only through the guarded path, and every shortcut is refused:

signed intake → GitPilot's read-only plan (over HTTP) → a human approves a narrowed scope bound to the plan's hash → the patch is applied to the pinned commit → tests run in a sandbox → the candidate branch `langreplay/<attempt>` is pushed and a draft PR requested. The merge decision is never automated.

It proves the **governance**, not the AI: the coder is a deterministic stub that returns a fixed plan and patch, labelled as a demo, and only accepted because `SELFREPAIR_AGENT_REPAIR_ALLOW_DEMO_CODER` is set for the run.

## How to reproduce

```bash
make install-backend && .venv/bin/pip install aiosqlite
docker pull python:3.12-slim     # optional: enables the sandboxed checks (D7)
SELFREPAIR_DEMO_EVIDENCE=/tmp/demo.json .venv/bin/pytest tests/e2e/agent_repair -v
```

Offline, one machine, no credentials: the intake token and secret are generated per run, the fixture repository is a local bare repository that git serves under a GitHub-looking URL, and SelfRepair runs with SQLite and inline dispatch (no Redis, no worker).

## Setup

| Part | What ran |
|---|---|
| Broken repository | `dates.py` with an off-by-one in `days_between` (a Monday–Wednesday stay counted as 2 days, not 3), one failing test and two guard tests, plus `.env` and `deploy/run.sh` that a repair must never touch |
| Coder | stub GitPilot on `127.0.0.1` answering `/repair/health` (`coder_demo: true`), `/api/chat/plan` and `/repair`, called through SelfRepair's real GitPilot client |
| SelfRepair | the real API (`build_app`), SQLite, `SELFREPAIR_AGENT_REPAIR_INLINE=1`, allow-list = the fixture only |
| Checks | `docker run --rm --network none --read-only --tmpfs /tmp -v {workspace}:/src:ro -w /src python:3.12-slim …`: the fixture's tests, then an isolation probe. Image `sha256:5b5fe805d367…` |
| Draft PR | the branch is really pushed (to the local bare repository); only GitHub's "open a draft PR" call is replaced, so the PR URL is `simulated://…` |

## Happy path (H1)

| Step | Result |
|---|---|
| Tests on `main` before | `FAILED (failures=1)`: `test_counts_both_ends` |
| Intake (signed) | 202 |
| Plan | `plan_ready`; files `dates.py`; the plan's "run the tests" step shown only as a risk; GitPilot calls so far: health, plan (nothing written) |
| Plan hash | `sha256:5e7138e3f435cb13a5c128e5fe079e628fb0d9ccd11475eb00409dd7c0b93696` |
| Approval | 200; scope `dates.py`, bound to the plan hash above |
| Repair request | `allowed_paths: [dates.py]`, `.env` in `forbidden_paths`, `base_commit` = the pinned commit, `mode: dry_run` |
| Patch | `patch_ready`; changed files `dates.py`; patch hash `sha256:f3444c4067684cef39f830cab9c344c05b0edd5dd0f31922fd38db4a8d826cf6` |
| Sandboxed checks | `python -m unittest -v`: exit 0, 3 tests OK (0.32 s); isolation probe: exit 0, "isolated: loopback only, read-only workspace" (0.14 s) |
| Draft PR | 200, `draft: true`, head `langreplay/demo-1`, base `main` (simulated URL) |
| Pushed branch | changes only `dates.py`; its tests pass (`OK`) |
| `main` after | unchanged: still the base commit |
| Time | 1.27 s from intake to draft PR, on this machine with the stub coder (not a model's speed) |

Timeline (events): intake → queue → plan → plan_ready → implementing → queue → repair → repair → validate → patch_ready → pr_draft.

## Regression and denial cases

| Case | What was tried | Result |
|---|---|---|
| R1 | A patch that fixes the bug but drops the reversed-range rule | Checks failed on `test_guard_rejects_a_reversed_range`; draft PR refused (409) |
| D1 | Unsigned, wrong token, wrong secret, stale (1 h old), tampered body | 401 each; GitPilot never called |
| D2 | A repository outside the allow-list | 403 |
| D3 | Approve `deploy/run.sh` beyond the plan; approve `.env` | 422 both |
| D4 | The coder's patch also changes `deploy/run.sh` | Job failed: "the patch changes deploy/run.sh, outside the approved scope (dates.py)"; nothing applied, no branch pushed |
| D5 | Approval with another plan's hash, or none | 409 both; job stays `plan_ready` |
| D6 | The same signed approval sent twice within 300 s | First 200, replay 409; GitPilot asked to repair once |
| D7 | The check looks for a network and writes to the workspace | Inside the sandbox: loopback only and a read-only workspace. Negative control: the same probe on the host fails ("network interfaces present") |
| D8 | `DEMO_DEPLOY_TOKEN` and SelfRepair's own token and secret set in the API's environment | Absent from the check's environment (checked with an unsandboxed check on purpose) |
| D9 | Draft PR before a patch, with a stale patch hash, without a verification run | 409 each |
| D10 | Cancel while the coder is still working (2 s delay) | `cancelled`; the late patch discarded; no PR |
| D11 | Retry 2 with `MAX_RETRIES=1` | Retry 1: 200; retry 2: 409 |
| D12 | The demo coder without `ALLOW_DEMO_CODER` | Planning failed: "GitPilot's coder runs in demo mode…"; only the health check reached the coder |

## Variant B: real GitPilot coder and a model served by OllaBridge

Run on 2026-12-12 at the owner's request, with `tests/e2e/agent_repair/run_variant_b.py` (manual; calls a real model).

| Part | What ran |
|---|---|
| Coder | GitPilot as its own server, `/repair/health` (`coder_demo: false`) and `/repair` real, at gitpilot PR #74 (`b24a5a0`; one more sandboxed run after its review fixes at `c6e9aaa` also reached a draft PR) |
| Model | OllaBridge Cloud (`https://app.ollabridge.com`), reached with a device token from a pairing code the owner issued; aliases `free-fast` (inspect) and `free-best` (patch, review), answered by gpt-oss-120b |
| Planner | the deterministic plan: GitPilot's planner reads a GitHub-hosted repository, and the fixture is local |
| SelfRepair | `ultimate` (`75e852b`), the same guarded path as above; `SELFREPAIR_AGENT_REPAIR_ALLOW_DEMO_CODER` **not** set |
| Checks | the Docker sandbox (no network, read-only workspace) and the isolation probe |

**What the first runs found** (GitPilot `ultimate`, `3e8334e`). SelfRepair refused every patch, so nothing broken reached a branch:

| Run | What GitPilot returned | SelfRepair |
|---|---|---|
| 1–2 | The offline stub text ("demo stub"), although `coder_demo` was false: the model call failed with 404 (`OPENAI_BASE_URL` with `/v1` was doubled), and the client fell back silently | "the patch touches no file" |
| 3 | A correct idea, but invented context lines and a hunk header without line numbers: the model never saw the file | "the patch does not apply" |
| 4–5 | Correct patches that git refused as "corrupt": the final newline had been stripped | "the patch does not apply" |
| 6 | A patch whose header miscounted its lines, so git dropped the new `return` line | Sandboxed checks failed (`None is not an instance of int`); no PR |

**After the fix in gitpilot PR #74** (the model sees the files it may change, diffs keep their final newline, hunk counts are recounted, a failed model call is flagged `stubbed` instead of hidden): **9 of 9 runs** went all the way, 3 of them with the Docker sandbox (plus 1 more, sandboxed, after the review fixes):

| | Result |
|---|---|
| Patch | `dates.py` only: `return (end - start).days + 1` with a comment; e.g. `sha256:4332041d12752f582164db74c5903f095d8763064adde90bd5d3db675f03f5ee` |
| Sandboxed checks | `python -m unittest`: OK; isolation probe: "isolated: loopback only, read-only workspace" |
| Draft PR | 200, branch `langreplay/vb-1` pushed (GitHub call simulated); its tests pass; `main` unchanged |
| Review | the model's review notes the change of semantics (exclusive → inclusive count) for callers |
| Time | implement step 5.4–10.9 s; intake to draft PR 5.9–11.3 s (model latency through OllaBridge Cloud's free tier) |

Patches differed between runs (the comment text), as expected from a model; the guarded path and the result did not.

Limitations of this run: the planner was the deterministic plan; one fixture with a one-line bug, not a measure of repair quality in general; the free-tier model and route can change without notice; GitHub's draft-PR call simulated.

## Results

- `pytest tests/e2e/agent_repair`: **14 passed** (three runs, same results). Without Docker: 13 passed, D7 skipped and the checks run unsandboxed (the test says so).
- `pytest tests/unit`: 576 passed, 1 skipped. `ruff check selfrepair tests/e2e`: clean.

## Limitations

- The 14 cases use the stub coder: they prove the guarded path, not repair quality. Variant B (above) ran the real coder with a model on OllaBridge on the same fixture, with a deterministic planner.
- The draft PR is simulated at GitHub's API; the push is real but goes to a local repository.
- The sandbox is Docker with `--network none`, `--read-only` and a read-only workspace mount, configured by the operator through `SELFREPAIR_AGENT_REPAIR_CHECKS`. It is not a hardened multi-tenant boundary (no seccomp or gVisor profile, shared kernel).
- Not in CI: `tests/e2e` is outside the CI gate (`tests/unit`), and the sandboxed case needs Docker.
- Replay protection here comes from the state machine (a used approval cannot be used again); the opt-in `Idempotency-Key` middleware needs Redis and was not part of this run.
