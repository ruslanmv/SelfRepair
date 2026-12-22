# Architecture

How SelfRepair is built today. For the long-term design, including parts that don't exist yet, see the [target design](architecture/system-design.md).

## Services

```mermaid
flowchart TB
    browser["Console<br/>React"] -->|"/api"| api["API<br/>FastAPI"]
    hooks["GitHub and GitLab<br/>webhooks"] --> api
    api --> pg[("Postgres<br/>all saved data")]
    api -->|"queues jobs"| redis[("Redis<br/>queue and live events")]
    redis --> worker["Worker<br/>arq"]
    worker --> pg
    worker --> scanners["Scanner containers<br/>Semgrep, Trivy, Gitleaks"]
    worker --> git["GitHub and GitLab<br/>clone, draft PR"]
    worker --> ai["GitPilot and OllaBridge<br/>optional"]

    classDef yours fill:#EDE9FE,stroke:#7C3AED,color:#1E1B4B
    classDef core fill:#E0F2FE,stroke:#0284C7,color:#0C4A6E
    classDef store fill:#DCFCE7,stroke:#16A34A,color:#14532D
    classDef ext fill:#FEF3C7,stroke:#D97706,color:#78350F
    class browser yours
    class api,worker,scanners core
    class pg,redis store
    class hooks,git,ai ext
```

The API answers requests and queues slow work. The worker does the slow work: cloning, scanning, testing, publishing and reviews. If Redis is down, the console still loads, but actions that need the worker answer `503` or report that the scan couldn't start.

The [Hugging Face Space](../deploy/huggingface/README.md) is a separate, smaller web app with its own Dockerfile. It shares the console and the connection code, not this API.

## The repair pipeline

One scan is one job. The worker moves it through these states and saves an event for each step, which the console shows live.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> queued
    queued --> cloning
    cloning --> analyzing
    analyzing --> scanning
    scanning --> planning
    planning --> completed: nothing to fix
    planning --> repairing
    repairing --> validating
    validating --> failed_validation: tests fail
    validating --> publishing: tests pass
    publishing --> completed: local folder
    publishing --> awaiting_review
```

An unexpected error in any active step moves the job to `escalated`.

| Step | What happens | Code in `selfrepair/worker/stages/` |
|---|---|---|
| Clone | Copies the default branch into a new folder | `clone.py` |
| Analyze | Reads `.selfrepair.yml`, or uses safe defaults | `analyze.py` |
| Scan | Runs every scanner container and saves the findings. Fails if no scanner could run | `scan.py` |
| Plan | Matches each finding to a fixer, then checks policy | `plan.py` |
| Repair | Applies each patch and saves it with its policy decision | `repair.py` |
| Validate | Runs `make test`. Without a Makefile, this step is skipped | `validate.py` |
| Publish | Opens at most one draft PR, and only for a fix that needs no approval | `publish.py` |

The allowed moves are defined in `selfrepair/state/machine.py`.

## From fix to pull request

Fixes need approval by default, so publishing is usually a separate job that a person starts.

```mermaid
sequenceDiagram
    actor R as Reviewer
    participant C as Console and API
    participant W as Worker
    participant G as GitHub or GitLab
    R->>C: Approve the fix
    R->>C: Publish PR
    C->>W: Queue publish_pr
    W->>W: Check the rules again
    W->>G: Clone the latest code
    W->>W: Apply the saved patch and check for secrets
    W->>G: Push a new selfrepair/ branch
    W->>G: Open a draft PR
    W-->>C: Save the result and notify
```

The worker doesn't rely on the original scan folder. It applies the saved patch to a fresh clone, so a fix that no longer fits is refused rather than forced.

## Where AI is used

| Feature | AI | Goes through |
|---|---|---|
| Scan and fix | None | – |
| Pull request reviews | Optional: engine `llm` or `deepagents` | OllaBridge |
| Fixing review findings | Yes | GitPilot |
| Agent repair | Yes | GitPilot |
| JSON-RPC `selfrepair.repair` | Suggestions, when enabled | OllaBridge |
| `selfrepair-repo repair` | Yes | GitPilot |

While OllaBridge Local is connected, SelfRepair's own AI calls go only there. If it stops, they fail instead of moving to the cloud. GitPilot has its own OllaBridge settings, which SelfRepair doesn't change.

## Stored data

```mermaid
erDiagram
    ORG ||--o{ USER_ACCOUNT : has
    ORG ||--o{ REPO : owns
    ORG ||--o{ SERVICE_CONNECTION : configures
    ORG ||--o{ NOTIFICATION : receives
    ORG ||--o{ AUDIT_LOG : records
    REPO ||--o{ JOB : scanned_by
    REPO ||--o{ FINDING : has
    REPO ||--o{ REVIEW_RUN : reviewed_by
    JOB ||--o{ JOB_EVENT : logs
    JOB ||--o{ REPAIR : makes
    FINDING ||--o{ REPAIR : fixed_by
    REPAIR ||--o{ POLICY_DECISION : judged_by
```

- **Findings have a fingerprint**, so a problem seen in many scans is one row.
- **Patches live in the database**, on the `repair` row.
- **Tokens are encrypted** with `SELFREPAIR_SECRET_KEY` and are never sent back to the browser.

Models are in `selfrepair/persistence/`, migrations in `migrations/versions/`.

## Code map

| Folder | Holds |
|---|---|
| `selfrepair/api/` | FastAPI app, routes and the `/v1/rpc` contract |
| `selfrepair/worker/` | Worker jobs and pipeline steps |
| `selfrepair/scanners/`, `plugins/scanners/` | Scanner runner and manifests |
| `selfrepair/fixers/`, `selfrepair/sdk/` | Built-in fixers and their interface |
| `selfrepair/policy/`, `selfrepair/governance/` | Policy rules and publish rules |
| `selfrepair/git/` | Secret check, commits and draft PRs |
| `selfrepair/connectors/` | OllaBridge, GitPilot and MatrixLab |
| `selfrepair/reviewer/` | Pull request reviews |
| `selfrepair/agent_repair/` | Fixes for AI-agent failures |
| `frontend/` | Console |
| `backend/app/` | Old API, kept for compatibility |
