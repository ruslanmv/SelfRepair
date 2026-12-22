# AI Reviews

SelfRepair reviews new pull and merge requests in the background and drafts a comment for you. You read it, change it, copy it and post it yourself. **SelfRepair never posts it.**

![An AI review with its findings and comment draft](assets/ai-reviews.jpg)

```mermaid
flowchart LR
    pr["New request<br/>or commit"] --> read["Read the change<br/>(read-only)"]
    read --> ai["Your AI model<br/>reviews it"]
    ai --> check["Check every finding<br/>against the change"]
    check --> inbox["Private draft<br/>in your inbox"]
    inbox --> you{"You edit<br/>and copy"}
    you --> post["You post it<br/>on GitHub or GitLab"]

    classDef yours fill:#EDE9FE,stroke:#7C3AED,color:#1E1B4B
    classDef core fill:#E0F2FE,stroke:#0284C7,color:#0C4A6E
    classDef good fill:#DCFCE7,stroke:#16A34A,color:#14532D
    class pr,you,post yours
    class read,ai,check core
    class inbox good
```

This is separate from [PR checks](reviewer/architecture.md), which post their result on the request.

## Turn it on

You need an admin account, a connected GitHub or GitLab repository, and an AI model.

1. Connect a model under **Connections**, for example [OllaBridge Local](connector-setup.md).
2. Open **AI Reviews** and choose the settings button.
3. Turn on **Review automatically**, turn on your repositories, and save.

SelfRepair looks for new requests every ten minutes, so this already works without webhooks. Requests that were opened earlier are listed, with a **Review now** button.

For private repositories, save a token with read access when you connect the repository. Reading is enough:

| Provider | Token |
|---|---|
| GitHub | Fine-grained: **Contents** and **Pull requests**, both read-only |
| GitLab | Scope `read_api` |

## Get reviews within seconds

Add a webhook. The provider must be able to reach your SelfRepair API, so `localhost` won't work without a tunnel.

**GitHub**, under **Settings → Webhooks** of the repository, or in your GitHub App:

| Field | Value |
|---|---|
| Payload URL | `https://<your SelfRepair API>/webhooks/github` |
| Content type | `application/json` |
| Secret | The value of `GITHUB_WEBHOOK_SECRET` on the server |
| Events | **Pull requests** |

**GitLab**, under **Settings → Webhooks** of the project:

| Field | Value |
|---|---|
| URL | `https://<your SelfRepair API>/webhooks/gitlab` |
| Secret token | The value of `GITLAB_WEBHOOK_SECRET` on the server |
| Trigger | **Merge request events** |

Webhooks without the right secret are refused. If you already use webhooks for PR checks, nothing changes.

## Use it

- **Opening** a review marks it as read, for you only.
- **Edits** are saved as you type, are visible only to you, and stay when a newer review arrives.
- **Copy review** copies the Markdown. SelfRepair first asks the provider whether the review is still about the latest commit, and tells you when it can't check.
- **New commits** make a review outdated. It can't be copied any more, and a new review starts. Older ones stay under **Review history**.

| Key | Does |
|---|---|
| <kbd>J</kbd> / <kbd>K</kbd> | Next or previous review |
| <kbd>C</kbd> | Copy the review |
| <kbd>O</kbd> | Open the request on GitHub or GitLab |

| Role | Can |
|---|---|
| Viewer | Read reviews and findings |
| Reviewer | Also edit and copy drafts, retry, start and stop reviews |
| Admin | Also change the settings |

## Settings

They apply to the whole workspace. Only the repository switches are per repository.

| Setting | Default |
|---|---|
| Review new requests, and new commits | On |
| Review drafts, and requests from bots | Off |
| AI model | The model of your AI connection |
| Files, and characters, per review | 100, and 200,000 |
| AI tokens per repository and day (UTC) | 500,000 |
| Language | English; also Italian, Spanish, French, German, Dutch and Danish |
| Comment length | Concise |
| Lowest severity | Suggestion |
| Custom instructions | None |
| Publication | Manual copy and paste. This can't be changed |

### Server settings

There are no new environment variables. AI Reviews uses these existing ones:

| Variable | For |
|---|---|
| `GITHUB_WEBHOOK_SECRET`, `GITLAB_WEBHOOK_SECRET` | Checking webhooks |
| `GITHUB_API_URL`, `GITLAB_URL` | GitHub Enterprise or your own GitLab |
| `SELFREPAIR_REVIEW_LLM_URL`, `SELFREPAIR_REVIEW_MODEL` | The model, when none is connected in the console |

The worker has to be running, because it writes the reviews. `make start` starts it. To run it by itself:

```bash
arq selfrepair.worker.main.WorkerSettings
```

## What is safe about it

- **Read-only.** The code that talks to GitHub and GitLab can only send `GET` requests, and the API has no way to post. Tests check both.
- **Nothing is executed.** Code from a request is only read as text.
- **Secrets are hidden.** Known secret formats are replaced before code goes to the model, and again in its answer. No filter catches everything.
- **Requests can't give orders.** Titles, descriptions and code are treated as untrusted. Guidelines (`AGENTS.md`, `CONTRIBUTING.md`) are read from the target branch, not from the request.
- **Invented findings are dropped.** Each one must point at a line that the change adds.
- **The audit log** records who asked for what, never code or comments.

With a remote AI service, the changed code is sent to that service. Use OllaBridge Local with a model on your computer to keep it there.

## Good to know

- **Quality depends on the model.** Small local models miss real problems and sometimes describe them wrongly. Read before you copy.
- Reviews never run tests, and say so.
- Lock files, generated, binary and deleted files are skipped and listed. Large changes are reviewed up to the limits and marked **Partial**.
- Access follows the workspace: everyone in it sees reviews of all its repositories.
- The automatic tests use stand-ins for GitHub and GitLab. It hasn't been tested against the live services yet.

## When something fails

| You see | Do this |
|---|---|
| Nothing arrives | Check that the repository is on in the settings and the worker is running (`make status`) |
| "No AI model is set up" | Connect one under **Connections** |
| "The AI service returned an error" | Try the model directly, or choose another one |
| "This repository used its AI tokens for today" | Raise the limit, or choose **Review now** tomorrow |
| Stuck in **Queued** or **Reviewing** | SelfRepair restarts interrupted reviews by itself, after 10 minutes when queued and 45 when reviewing |

## API

Everything is under `/v1/ai-reviews` and needs a signed-in session.

| Endpoint | Does |
|---|---|
| `GET /` | Inbox, with filters and a cursor |
| `GET /stats` | Counts for the tabs and the badge |
| `POST /sync` | Look for new requests now |
| `GET`, `PATCH /settings` | Read or change the settings |
| `GET /{id}`, `GET /{id}/history` | One review, and the earlier ones |
| `POST /{id}/retry`, `/cancel`, `/refresh` | Review again, stop, or check for new commits |
| `POST /{id}/read`, `/unread` | Your read mark |
| `PATCH`, `DELETE /{id}/draft` | Save or reset your draft |
