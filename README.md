<p align="center">
  <img src="assets/banner.svg" alt="SelfRepair" width="100%" />
</p>

<p align="center">
  <a href="https://github.com/ruslanmv/SelfRepair/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/ruslanmv/SelfRepair/ci.yml?style=flat-square&logo=github&label=CI" alt="CI status" /></a>
  <a href="docs/INSTALL.md"><img src="https://img.shields.io/badge/python-3.11%20%7C%203.12-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11 or 3.12" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-10B981?style=flat-square" alt="Apache-2.0 license" /></a>
</p>

<p align="center">
  <b>Find problems in your repositories, prepare tested fixes, and publish them only when a person says yes.</b>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#what-works-today">What works today</a> ·
  <a href="docs/README.md">Documentation</a>
</p>

<p align="center">
  <img src="docs/assets/repair.jpg" alt="A tested fix in the SelfRepair console, with its diff" width="88%" /><br/>
  <sub>A tested fix waiting for a decision, shown on a sample repository.</sub>
</p>

## How it works

SelfRepair scans a copy of your code, matches what it finds to a fix, and runs your tests on the result. By default every fix then waits for approval.

```mermaid
flowchart LR
    repo["Your repository"] --> scan["Scan a copy"]
    scan --> plan["Match a fix<br/>and check policy"]
    plan --> test["Apply and<br/>run your tests"]
    test --> ask{"A person<br/>approves?"}
    ask -->|Yes| pr["Draft PR"]
    ask -->|No| stop["Nothing is pushed"]

    classDef yours fill:#EDE9FE,stroke:#7C3AED,color:#1E1B4B
    classDef core fill:#E0F2FE,stroke:#0284C7,color:#0C4A6E
    classDef good fill:#DCFCE7,stroke:#16A34A,color:#14532D
    classDef halt fill:#FEE2E2,stroke:#DC2626,color:#7F1D1D
    class repo,ask yours
    class scan,plan,test core
    class pr good
    class stop halt
```

- **Rules before AI.** Fixes made by a scan come from fixed rules, not a model.
- **Drafts only.** SelfRepair never pushes to your default branch and never merges.
- **Local folders stay untouched.** You get the fix as a diff to copy.

## Quick start

You need Python 3.11 or 3.12, Node.js 22, Docker, Git and `make`. On Windows, use WSL.

```bash
git clone https://github.com/ruslanmv/SelfRepair.git
cd SelfRepair
make install
make start
```

`make start` starts the database, API, worker and console, then prints their addresses. If a port is busy it uses the next free one.

1. Open the **Frontend** address and create an account. The first account becomes the admin.
2. Go to **Repos → Connect repo** and choose GitHub, GitLab, Hugging Face or a local folder.
3. Select the repository and choose **Scan**. The bell tells you when it finishes.

Scans run in Docker, so the first one downloads the scanner images. Stuck? See [installation and troubleshooting](docs/INSTALL.md).

## Use your own AI

SelfRepair works without AI. Connect [OllaBridge](https://github.com/ruslanmv/ollabridge) for AI code reviews, and [GitPilot](https://github.com/ruslanmv/gitpilot) for AI-written fixes. They are separate apps, so you can install them in any order.

```mermaid
flowchart LR
    you["You"] --> sr["SelfRepair<br/>scans, policy, pull requests"]
    sr -->|"asks for a patch"| gp["GitPilot<br/>writes code"]
    sr -->|"AI reviews"| ob["OllaBridge<br/>model gateway"]
    gp --> ob
    ob --> local["Models on<br/>this computer"]
    ob --> cloud["Other AI services"]

    classDef yours fill:#EDE9FE,stroke:#7C3AED,color:#1E1B4B
    classDef core fill:#E0F2FE,stroke:#0284C7,color:#0C4A6E
    classDef good fill:#DCFCE7,stroke:#16A34A,color:#14532D
    classDef ext fill:#FEF3C7,stroke:#D97706,color:#78350F
    class you yours
    class sr,gp,ob core
    class local good
    class cloud ext
```

With OllaBridge running on your computer, open **Connections → OllaBridge Local → Connect**. SelfRepair finds it and suggests a model that keeps your code on your machine.

<p align="center">
  <img src="docs/assets/ollabridge-local.jpg" alt="Connecting OllaBridge Local and choosing a model" width="62%" />
</p>

The [connections guide](docs/connector-setup.md) covers OllaBridge Local, OllaBridge Cloud, GitPilot and MatrixLab.

## What works today

SelfRepair is in beta. This table describes the code in this repository, not a roadmap.

| Area | Status | Details |
|---|---|---|
| Connect repositories | ✅ Works | GitHub, GitLab, Hugging Face and local folders |
| Scanning | 🟡 New | Semgrep, Trivy and Gitleaks, each in its own container. Tested with stand-ins, not yet with the real images |
| Fixes from a scan | 🟡 Limited | Fixers exist for a missing Makefile, health test and `pyproject.toml` settings. The bundled scanners don't report those problems, so scans list findings but don't yet lead to a fix |
| Draft pull requests | 🟡 New | GitHub and GitLab, after approval. Tested with stand-ins, not yet against the live services |
| Pull request reviews | ✅ Works | Rule-based by default, AI optional; [off until you enable them](docs/reviewer/configuration.md) |
| Fixes for AI-agent failures | ✅ Works | Sent by LangReplay and written by GitPilot; see [agent repair](docs/agent-repair.md) |
| CI failures | 🟡 Records only | Stored from GitHub webhooks; nothing is rerun or repaired |
| Schedules and routines | 🟡 Saved only | You can define them, but nothing runs them yet |
| Ask AI, and the audit side panel | ⚪ Preview | Both show sample content. The **Audit log** page is real |

## Documentation

| I want to… | Read |
|---|---|
| Install it or fix a problem | [Installation](docs/INSTALL.md) |
| Connect local or cloud AI | [Connections](docs/connector-setup.md) |
| Change a setting | [Configuration](docs/configuration.md) |
| Understand the design | [Architecture](docs/architecture.md) |
| Know what it may change | [Safety and approvals](docs/safety.md) |
| Run it day to day | [Operations](docs/runbook.md) |
| Call it from code | [API](docs/api.md) and [command line](docs/cli.md) |
| Review pull requests | [Reviewer](docs/reviewer/architecture.md) |

The [documentation home](docs/README.md) lists every guide.

## Contributing

Branch from `ultimate` and open pull requests into it. Before you push, run:

```bash
make verify
```

It runs the linters, the unit tests and the console build. See [CONTRIBUTING.md](CONTRIBUTING.md), and report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

## License

[Apache-2.0](LICENSE) © [Ruslan Magana Vsevolodovna](https://github.com/ruslanmv). For commercial licensing or integration questions, write to [contactus@ruslanmv.com](mailto:contactus@ruslanmv.com).
