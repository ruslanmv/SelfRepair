# HTTP API

The running server documents every request and response at `/docs`. This page explains how to sign in and where things are.

```mermaid
flowchart LR
    person["Person in the console"] -->|"session cookie"| rest["/v1/…"]
    tool["Tool or script"] -->|"API key"| rpc["/v1/rpc"]
    host["GitHub or GitLab"] -->|"signed webhook"| hook["/webhooks/…"]
    replay["LangReplay"] -->|"token and signature"| agent["/v1/agent-repairs"]

    classDef yours fill:#EDE9FE,stroke:#7C3AED,color:#1E1B4B
    classDef core fill:#E0F2FE,stroke:#0284C7,color:#0C4A6E
    classDef ext fill:#FEF3C7,stroke:#D97706,color:#78350F
    class person yours
    class rest,rpc,hook,agent core
    class tool,host,replay ext
```

The examples use port 8000. `make start` prints the real one.

## Health

```bash
curl http://localhost:8000/healthz   # the API is up
curl http://localhost:8000/readyz    # its database and queue are ready
```

## Console API

Sign in once and send the cookie with later calls:

```bash
curl -c cookies.txt -H 'Content-Type: application/json' \
  -d '{"email":"you@example.com","password":"your-password"}' \
  http://localhost:8000/v1/auth/login

curl -b cookies.txt http://localhost:8000/v1/repos
```

| Path | For |
|---|---|
| `/v1/auth/…`, `/v1/me` | Sign-up, sign-in and the current user |
| `/v1/repos` | Repositories, their sources and local folders |
| `/v1/jobs` | Start, follow, cancel and retry scans. `/{id}/events/stream` sends live events |
| `/v1/findings` | Problems found |
| `/v1/repairs` | Fixes: diff, approve, reject, validate again, publish |
| `/v1/ai-reviews` | [AI Reviews](ai-reviews.md#api): private drafts |
| `/v1/reviews`, `/v1/review-settings` | [PR checks](reviewer/api.md) |
| `/v1/issues`, `/v1/inbox` | Outside issues, and what needs attention |
| `/v1/connections` | [AI services](connector-setup.md) |
| `/v1/notifications` | The bell |
| `/v1/audit`, `/v1/policies`, `/v1/dashboard` | Records, policy and totals |
| `/v1/schedules`, `/v1/routines` | Saved definitions; nothing runs them yet |

Roles are listed in [who can do what](safety.md#who-can-do-what). Admin pages have their own endpoints, shown in `/docs`.

Sign-in, sign-up, scan creation and issue sync are rate limited. Send an `Idempotency-Key` header to make a repeated write safe.

## JSON-RPC

`POST /v1/rpc` is the stable contract for other tools. It has four methods: `selfrepair.scan`, `selfrepair.repair`, `selfrepair.validate` and `selfrepair.report`.

```bash
curl http://localhost:8000/v1/rpc \
  -H "Authorization: Bearer $SELFREPAIR_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":"1","method":"selfrepair.scan","params":{"repo":"owner/name"}}'
```

In production the server refuses every call until `SELFREPAIR_API_KEY` is set. The full schema is in the [RPC contract](design/v1-rpc-contract.md).

## Webhooks

| Path | Events | Secret |
|---|---|---|
| `/webhooks/github` | Pushes, pull requests, issues, comments, workflow runs | `GITHUB_WEBHOOK_SECRET` |
| `/webhooks/gitlab` | Merge requests, issues, notes | `GITLAB_WEBHOOK_SECRET` |

Setup is in [review deployment](reviewer/deployment.md).
