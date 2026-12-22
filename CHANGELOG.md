# Changelog

## Unreleased

### AI Reviews

- **AI Reviews**: new pull and merge requests on GitHub and GitLab are reviewed in the background, and the result is a private comment draft to edit, copy and post by hand. SelfRepair never posts it. Off until an admin turns it on; see `docs/ai-reviews.md`.
- The older **Reviews** page is now called **PR checks**. Nothing else about it changed.

### Console and connections

- **OllaBridge Local**: a connection for the OllaBridge running on this computer, found automatically, with a model picker that separates models on this computer from ones that send code elsewhere. While connected, SelfRepair's own AI calls never fall back to the cloud.
- **Connect repo wizard**: add, remove and restore repositories from GitHub, GitLab, Hugging Face or a local folder.
- **Accounts**: open sign-up for local runs; the first account is the admin. `SELFREPAIR_BOOTSTRAP_EMAIL` and `make bootstrap-admin` create one directly.
- **Notification bell, Inbox and Admin pages** (users, system, logs) now use real endpoints.
- **Publish PR, Rerun validation and issue comments** now run on the worker. Publishing needs an approved, tested fix and always opens a draft.

### Fixed

- A scan could never produce a fix, and generated patches were refused by Git.
- Jobs for local folders got stuck when they produced a fix.
- `make start` uses the next free port when one is busy, and applies database migrations.

### Upgrade notes

- Migration `0012_ai_reviews` adds five tables and changes no existing one.
- Run `make start` or `make migrate`: migrations `0010_repair_actions` and `0011_connection_model` add columns.
- `SELFREPAIR_LOCAL_SERVICES=1` allows `http://localhost` connections. `make start` sets it; leave it empty on a server.

### Documentation

- Rewritten README and guides with diagrams, a documentation home, and new configuration, safety, operations and command-line pages. Claims the code doesn't support were removed, and known limits are listed.
- Removed outdated stub pages and the finished placeholder plan.

### Agent repair

- Agent repair: approvals are bound to the exact plan (`plan_sha256` from the job must be sent to `/approve`); `{workspace}` in `SELFREPAIR_AGENT_REPAIR_CHECKS` lets checks run in a sandbox container; a replayed signed approve or draft-PR request is refused (regression test).

### Added
- Governed repair demo (ECO-024): `tests/e2e/agent_repair` runs the agent-repair path end to end, offline, with a broken fixture repository, a deterministic stub GitPilot over HTTP, inline dispatch and checks in a no-network, read-only container; 14 cases (happy path, regression, 12 denials). Evidence: `docs/evidence/2026-12-12-governed-repair-demo.md`.
- `tests/e2e/agent_repair/run_variant_b.py`: the same demo with the real GitPilot coder and a model served by OllaBridge (manual; token from `OLLABRIDGE_TOKEN`). Results in the same evidence file.

- **Ecosystem catalog feed on the Space app.** `PUT /v1/catalog` (ecosystem service token only, whole-snapshot replace, public records only unless `SELFREPAIR_CATALOG_ALLOW_PRIVATE=1`) stores a read-only mirror in the new `catalog_repos` table. `GET /v1/repos`, `/v1/repos/{id}`, `/v1/repos/{id}/summary` and `/v1/catalog/status` serve it to the SPA instead of empty lists. New table only; existing tables are unchanged.

### Developer experience

- `CLAUDE.md` and Claude Code commands (`/test`, `/debug`, `/handoff`) describing setup, CI-equivalent checks, layout, the fail-closed runtime mode, the `ultimate` → `master` branch model and the debugging workflow. Documentation only.

### Security

- **Fail-closed production defaults.** An unset `SELFREPAIR_ENV` now means production; only `dev`, `test`,
  `local` and `ci` enable development conveniences. In production `/v1/rpc` and every legacy `backend.app` route
  except `/health` require `SELFREPAIR_API_KEY` (bearer, constant-time compare) and refuse calls when it is unset;
  the organization and actor come only from the session (the `X-SelfRepair-Org-Id` / `X-SelfRepair-Actor`
  headers are dev-only); session cookies default to `Secure`. The Hugging Face Space image no longer ships a
  default admin password: the admin account is created only when `ADMIN_PASSWORD` is set.
  **Upgrade note:** deployments that relied on keyless RPC or header-selected organizations must set
  `SELFREPAIR_API_KEY`, use sessions, or explicitly set `SELFREPAIR_ENV=dev` for local use.

### Added

- **Agent repair (`/v1/agent-repairs`)**: an intake for AI-agent issues sent by LangReplay
  ([docs/agent-repair.md](docs/agent-repair.md)). Service-authenticated (bearer token + HMAC signature, org from
  configuration), a repository allow-list, GitPilot's read-only planner, a person's approval with a file scope that
  can only narrow the plan, `/repair` in `dry_run` within that scope, the patch applied to the pinned base commit
  with the configured static checks, bounded retries, cooperative cancellation, and a **draft** pull request from a
  `langreplay/<attempt>` branch. Migration `0009_agent_repair` adds two tables; nothing existing changes.
- **HF Space console (`ruslanmv/selfrepair`)**: one unified React UI; email-verified auth (Neon Postgres + Upstash Redis + Mailtrap), admin panel with a protected **root** superuser, control-plane intake (`POST /v1/plans`) + Inbox/notifications, and a worker that attaches a **GitPilot dry-run patch preview** to each maintenance report.
- **End-to-end real backend behind the SPA**. Every operator-console
  surface now reads from the real `selfrepair.api` `/v1` endpoints; the
  previous `SR_DATA` mock stays in-tree only for offline dev mode.
- **API surface**: `auth`, `me`, `orgs`, `repos`, `findings`,
  `repairs`, `jobs`, `dashboard`, `audit`, `policies`, `schedules`,
  `integrations` (and the existing `issues`, `ci`, `webhooks`,
  `metrics`). Every list is cursor-paged and `org_id`-scoped through
  the new `CtxDep`.
- **SSE live job stream** (`GET /v1/jobs/{id}/events/stream`) backed by
  a Redis pub/sub publish in the worker pipeline. Replaces the
  client-side `setTimeout` fake stream in `JobDetail.jsx`.
- **Cookie sessions**: `selfrepair.auth.{passwords,sessions,cookies,middleware}`,
  `/v1/auth/{login,logout,refresh}`, `/v1/me`, `/v1/orgs/current`.
  Stored format is self-describing PBKDF2-HMAC-SHA256 so iteration
  parameters are easy to rotate.
- **9 new operational tables** in `0004_console_ops` plus
  `user_credential` in `0005_auth`. Indexes for the dashboard and
  list endpoints (`ix_job_console_list`, `ix_repair_created_desc`,
  `ix_audit_log_org_id_desc`, `ix_finding_console_list`).
- **TanStack Query foundation** in `frontend/src/api` and
  `frontend/src/hooks`. Native fetch wrapper, opaque cursor encoder,
  `ApiError` with `.status`/`.detail`, `EventSource` helper for SSE.

### Changed

- `docker-compose.yml` boots the real product surface: postgres,
  redis, alembic-upgrade-on-boot, `selfrepair.api`, `arq` worker,
  nginx-served SPA. Healthchecks on every service.
- Default `Dockerfile` `CMD` now boots `selfrepair.api.main:app`.
  Same image is reused by the worker (`arq`) and the migrate
  one-shot (`alembic upgrade head`).
- Sidebar logout calls `/v1/auth/logout` and routes to the new
  `Login.jsx` surface; previously it only refreshed the page.
- `routes/jobs.py` is now a full CRUD surface: list / create / detail
  / events (paginated + SSE) / cancel / retry, all org-scoped.
- `routes/issues.py` GET endpoint resolves org via `CtxDep` instead of
  a mandatory `org_id` query parameter.

### Removed

- `<StubPage>` for `policies` / `audit` / `settings` routes. Real
  surfaces ship instead.
- `setTimeout`-driven event simulation in `JobDetail.jsx`.
- `SR_DATA` imports from every surface except the kept-for-MSW
  `frontend/src/data/mock.js` (and a single reuse of the `spark()`
  helper for decorative sparklines on `Overview.jsx`).
