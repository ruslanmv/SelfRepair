# Roadmap

SelfRepair fixes what rules can fix, and uses AI only where a repository allows it. A person stays in charge of what gets published.

```mermaid
flowchart LR
    done["Done<br/>console, pipeline,<br/>approvals, reviews"] --> next["Next<br/>scans that lead to fixes,<br/>safe validation"]
    next --> later["Later<br/>schedules, AI fixes<br/>from scans"]

    classDef core fill:#E0F2FE,stroke:#0284C7,color:#0C4A6E
    classDef good fill:#DCFCE7,stroke:#16A34A,color:#14532D
    classDef ext fill:#FEF3C7,stroke:#D97706,color:#78350F
    class done good
    class next core
    class later ext
```

## Status

This describes the code in this repository.

| Area | Status | Details |
|---|---|---|
| Connect repositories | ✅ Works | GitHub, GitLab, Hugging Face and local folders |
| Scanning | 🟡 New | Semgrep, Trivy and Gitleaks, each in its own container. Tested with stand-ins, not yet with the real images |
| Fixes from a scan | 🟡 Limited | Fixers exist for a missing Makefile, health test and `pyproject.toml` settings. The bundled scanners don't report those problems, so scans list findings but don't yet lead to a fix |
| Draft pull requests | 🟡 New | GitHub and GitLab, after approval. Tested with stand-ins, not yet against the live services |
| AI Reviews | 🟡 New | Private drafts for pull and merge requests. Tested with stand-ins and a local model, not yet against the live services; see [AI Reviews](ai-reviews.md) |
| PR checks | ✅ Works | Posted on the request. Rule-based by default, AI optional; [off until you enable them](reviewer/configuration.md) |
| Fixes for AI-agent failures | ✅ Works | Sent by LangReplay and written by GitPilot; see [agent repair](agent-repair.md) |
| CI failures | 🟡 Records only | Stored from GitHub webhooks; nothing is rerun or repaired |
| Schedules and routines | 🟡 Saved only | You can define them, but nothing runs them yet |
| Ask AI, and the audit side panel | ⚪ Preview | Both show sample content. The **Audit log** page is real |

## Done

- Postgres storage, migrations, and a worker with live job events
- Console with accounts, roles, notifications and admin pages
- Repositories from GitHub, GitLab, Hugging Face and local folders
- Semgrep, Trivy and Gitleaks as container plugins
- Policy checks, approvals, and draft PRs on GitHub and GitLab
- AI Reviews, PR checks, and agent repair through GitPilot
- OllaBridge Local and Cloud connections

## Next

- **Make scans lead to fixes.** Report the problems the built-in fixers handle, or add fixers for what the scanners report.
- **Run validation in a container** instead of on the worker's machine.
- **Refuse to publish without the secret check** in production.
- **Try AI Reviews and draft PRs against live GitHub and GitLab.**
- **Check the organization** on every outside-issue action.
- **Replace sample content** in Ask AI and the audit side panel.

## Later

- Run schedules and routines
- AI fixes from scans, for repositories that opt in, with a budget
- Rerun or repair failed CI
- Signed commits and provenance
- Single sign-on

## Decisions behind it

| Decision | Record |
|---|---|
| Rules first, AI second and opt-in | [ADR 0001](adr/0001-deterministic-first.md) |
| SelfRepair, GitPilot and OllaBridge stay separate | [ADR 0002](adr/0002-three-service-topology.md) |
| Postgres and a job queue | [ADR 0003](adr/0003-postgres-state-store.md) |
| Plugins for scanners and fixers | [ADR 0004](adr/0004-plugin-sdk.md) |

The long-term design is in [target design](architecture/system-design.md).
