# Configuration

There are three places to configure SelfRepair:

| Where | For |
|---|---|
| Console → **Connections** and **Repos** | AI services and repository access |
| Environment variables | How the server runs |
| `.selfrepair.yml` in a repository | What SelfRepair may do there |

`make start` works without any settings. For make options such as ports, create a `local.mk` file; Git ignores it.

## Server settings

[`.env.example`](../.env.example) lists every setting. Docker Compose reads `.env`; `make start` uses variables from your shell. These matter most:

| Variable | Meaning | Default |
|---|---|---|
| `SELFREPAIR_ENV` | `dev`, `test`, `local` or `ci` relax security. Anything else is production | production |
| `SELFREPAIR_DATABASE_URL` | Postgres address | set by `make start` |
| `SELFREPAIR_REDIS_URL` | Redis address | set by `make start` |
| `SELFREPAIR_SECRET_KEY` | Encrypts saved tokens. Keep it: without it, saved tokens can't be read | created by `make start` in `state/secret.key` |
| `SELFREPAIR_API_KEY` | Key for `/v1/rpc` and the old API | unset: calls are refused in production |
| `SELFREPAIR_CORS_ALLOW_ORIGINS` | Browser addresses that may call the API | `localhost:3000` and `:8080` |
| `SELFREPAIR_SANDBOX_WORKDIR` | Where repositories are cloned | `/tmp/selfrepair/sandbox` |

### Accounts

| Variable | Meaning |
|---|---|
| `SELFREPAIR_ALLOW_SIGNUP` | `1` opens sign-up, `0` closes it. Closed in production; `make start` opens it |
| `SELFREPAIR_BOOTSTRAP_EMAIL`, `SELFREPAIR_BOOTSTRAP_PASSWORD` | Admin created when the API starts. Later sign-ups are then never admins |
| `SELFREPAIR_BOOTSTRAP_ORG` | Name of that admin's organization |

### Services on your computer

| Variable | Meaning |
|---|---|
| `SELFREPAIR_LOCAL_REPO_ROOTS` | Folders, separated by `:`, that the console may browse. `make start` uses your home and the folder that holds this checkout |
| `SELFREPAIR_LOCAL_SERVICES` | `1` allows `http://localhost` connections. Set by `make start`; leave it empty on a server |
| `OLLABRIDGE_LOCAL_URL` | OllaBridge Local's address, if not `http://localhost:11435/v1` |

### AI services without the console

A connection saved in the console wins. These are used only when nothing is saved for that service:

| Service | Address | Key |
|---|---|---|
| OllaBridge | `OLLABRIDGE_BASE_URL`, then `OPENAI_BASE_URL` | `OLLABRIDGE_API_KEY`, then `OPENAI_API_KEY` |
| GitPilot | `SELFREPAIR_GITPILOT_URL`, then `GITPILOT_URL` | `SELFREPAIR_GITPILOT_TOKEN`, then `GITPILOT_TOKEN` |
| MatrixLab | `SELFREPAIR_MATRIXLAB_URL`, then `MATRIXLAB_URL` | `SELFREPAIR_MATRIXLAB_TOKEN`, then `MATRIXLAB_TOKEN` |

`OLLABRIDGE_MODEL`, then `OPENAI_MODEL`, chooses the model for JSON-RPC repair suggestions. [AI Reviews](ai-reviews.md#server-settings) and PR checks use `SELFREPAIR_REVIEW_MODEL`.

Webhooks and the GitHub App are covered in [review deployment](reviewer/deployment.md), and agent repair in [its own guide](agent-repair.md#1-turn-it-on).

## Per repository: `.selfrepair.yml`

Put this file at the root of a repository. Without it, SelfRepair uses the safe defaults shown here.

```yaml
version: 1

# Paths that fixes may never touch.
deny_paths:
  - "migrations/**"
  - "infra/prod/**"

# true: every fix waits for approval.
# false: a tested fix may open a draft PR by itself.
codeowners_required: true

reviewer:
  enabled: false          # turn on pull request reviews
  engine: deterministic   # or: llm, deepagents
```

All review options are in [review configuration](reviewer/configuration.md), and a longer sample is in [`examples/.selfrepair.yml`](../examples/.selfrepair.yml).

These keys are accepted but don't change scans yet: `schedule`, `auto_merge`, `escalate_to_llm`, `budget`, `notifications`, and the `auto_rerun` and `auto_repair` parts of `ci_guardian`.
