# SelfRepair documentation

New here? Follow the [quick start](../README.md#quick-start), then come back for the details.

```mermaid
flowchart LR
    start["Quick start"] --> install["Installation"]
    install --> connect["Connections"]
    connect --> run["Operations"]
    run --> build["Architecture<br/>and API"]

    classDef core fill:#E0F2FE,stroke:#0284C7,color:#0C4A6E
    class start,install,connect,run,build core
```

## Use it

| Guide | What it covers |
|---|---|
| [Installation](INSTALL.md) | Setup, ports, Docker and common errors |
| [Connections](connector-setup.md) | OllaBridge Local and Cloud, GitPilot, MatrixLab |
| [AI Reviews](ai-reviews.md) | Private review drafts for pull and merge requests |
| [Configuration](configuration.md) | Environment variables and `.selfrepair.yml` |
| [Operations](runbook.md) | Accounts, daily work, logs, updates and recovery |
| [Safety and approvals](safety.md) | What SelfRepair may change, and who decides |

## Build on it

| Guide | What it covers |
|---|---|
| [Architecture](architecture.md) | Services, the repair pipeline and stored data |
| [HTTP API](api.md) | Console API, webhooks and JSON-RPC |
| [Command line](cli.md) | `selfrepair-repo` commands |
| [Scanner plugins](../plugins/scanners/README.md) | Add a scanner without changing Python code |
| [Console](../frontend/README.md) | The React frontend |
| [RPC contract](design/v1-rpc-contract.md) | The stable `selfrepair/v1` contract |

## PR checks and agent repair

PR checks post their result on the request. For private drafts, see [AI Reviews](ai-reviews.md).

| Guide | What it covers |
|---|---|
| [How PR checks work](reviewer/architecture.md) | Engines, results and remediation |
| [What a review looks like](reviewer/codex-style.md) | Comments, badges and commands |
| [Review configuration](reviewer/configuration.md) | Turning reviews on, and tuning them |
| [Review deployment](reviewer/deployment.md) | GitHub App, webhooks and branch protection |
| [Review security](reviewer/security.md) | Permissions and isolation |
| [Review API](reviewer/api.md) · [Benchmark](reviewer/benchmark.md) | Endpoints, and measured results |
| [Agent repair](agent-repair.md) | Fixes for AI-agent failures sent by LangReplay |
| [Routines](ROUTINES.md) | Routine definitions and the merge lock |

## Direction and history

| Page | What it covers |
|---|---|
| [Roadmap](ROADMAP.md) | What is done and what comes next |
| [Target design](architecture/system-design.md) | The long-term design. Parts of it are not built |
| [Governed repair evidence](evidence/2026-12-12-governed-repair-demo.md) | A recorded end-to-end run |
| [Changelog](../CHANGELOG.md) | What changed |

Decisions: [rules before AI](adr/0001-deterministic-first.md) · [three services](adr/0002-three-service-topology.md) · [Postgres and a queue](adr/0003-postgres-state-store.md) · [plugin SDK](adr/0004-plugin-sdk.md)
