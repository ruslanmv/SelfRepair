<p align="center">
  <img src="assets/banner.svg" alt="SelfRepair" width="100%" />
</p>

<p align="center">
  <a href="https://github.com/ruslanmv/SelfRepair/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/ruslanmv/SelfRepair/ci.yml?style=flat-square&logo=github&label=CI" alt="CI status" /></a>
  <a href="docs/INSTALL.md"><img src="https://img.shields.io/badge/python-3.11%20%7C%203.12-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11 or 3.12" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-10B981?style=flat-square" alt="Apache-2.0 license" /></a>
</p>

<p align="center">
  <b>AI code reviews and tested fixes for your repositories. Nothing is published until you decide.</b>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#ai-reviews">AI Reviews</a> ·
  <a href="#how-repairs-work">Repairs</a> ·
  <a href="docs/README.md">Documentation</a>
</p>

<p align="center">
  <img src="docs/assets/ai-reviews.jpg" alt="AI Reviews in the SelfRepair console, with findings and a comment draft" width="92%" />
</p>

SelfRepair is a self-hosted console for looking after GitHub and GitLab repositories. It reviews pull and merge requests, scans code for problems, and prepares fixes for you to approve.

- **Private reviews.** Every new request gets a review draft that only your workspace can see.
- **You publish.** Review comments are copied and posted by you. Fixes become draft pull requests after approval, and are never merged.
- **Your AI, or none.** Use a model on your own computer, a remote service, or only the built-in rules.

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

## AI Reviews

SelfRepair reads each new request and drafts a comment, with findings that link to the exact lines. You edit it, copy it and post it. SelfRepair only reads from GitHub and GitLab here, so it can't comment, approve or merge.

To start, connect an AI model under **Connections**, then turn on your repositories in **AI Reviews → Settings**. The [AI Reviews guide](docs/ai-reviews.md) covers webhooks, settings and security.

## How repairs work

SelfRepair scans a copy of your code, looks for a matching fix and runs your tests on the result. By default, every fix waits for approval.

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

Your default branch is never changed, and local folders stay untouched. See [safety and approvals](docs/safety.md).

## Works with

| Service | Used for |
|---|---|
| GitHub, GitLab, Hugging Face, local folders | Your code |
| [OllaBridge](https://github.com/ruslanmv/ollabridge) | AI models, on your computer or remote |
| [GitPilot](https://github.com/ruslanmv/gitpilot) | Fixes written by AI |
| Semgrep, Trivy, Gitleaks | Scans |

The AI services are optional and separate. Add them in any order with the [connections guide](docs/connector-setup.md).

## Documentation

| I want to… | Read |
|---|---|
| Install it or fix a problem | [Installation](docs/INSTALL.md) |
| Review pull and merge requests | [AI Reviews](docs/ai-reviews.md) |
| Connect local or remote AI | [Connections](docs/connector-setup.md) |
| Change a setting | [Configuration](docs/configuration.md) |
| Run it day to day | [Operations](docs/runbook.md) |
| Understand the design | [Architecture](docs/architecture.md) |
| Call it from code | [API](docs/api.md) and [command line](docs/cli.md) |

SelfRepair is in beta. The [roadmap](docs/ROADMAP.md) lists what is ready and what isn't yet, and the [documentation home](docs/README.md) lists every guide.

## Contributing

Branch from `ultimate` and open pull requests into it. Before you push, run:

```bash
make verify
```

It runs the linters, all unit tests and the console build. See [CONTRIBUTING.md](CONTRIBUTING.md), and report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

## License

[Apache-2.0](LICENSE) © [Ruslan Magana Vsevolodovna](https://github.com/ruslanmv). For commercial licensing or integration questions, write to [contactus@ruslanmv.com](mailto:contactus@ruslanmv.com).
