# Installation

## What you need

| Tool | Version | Why |
|---|---|---|
| Python | 3.11 or 3.12 | API and worker |
| Node.js | 22, as in CI | Console |
| Docker with Compose | Recent | Postgres, Redis and the scanners |
| Git and `make` | Any | Cloning, running and testing |

On Windows, run everything inside WSL and turn on Docker Desktop's WSL integration.

## Install and start

```bash
git clone https://github.com/ruslanmv/SelfRepair.git
cd SelfRepair
make install
make start
```

```mermaid
flowchart LR
    make["make start"] --> deps["Postgres and Redis<br/>in Docker"]
    deps --> migrate["Update the<br/>database"]
    migrate --> api["API and worker"]
    api --> ui["Console"]
    ui --> print["Prints both<br/>addresses"]

    classDef core fill:#E0F2FE,stroke:#0284C7,color:#0C4A6E
    classDef store fill:#DCFCE7,stroke:#16A34A,color:#14532D
    class make,api,ui,print core
    class deps,migrate store
```

Open the **Frontend** address and create the first account, which becomes the admin.

`make start` prefers these ports and moves to the next free one when needed:

| Service | Port | To change it |
|---|---|---|
| Console | 3000 | `FRONTEND_PORT` |
| API | 8000 | `API_PORT` |
| Postgres | 5432 | `PG_PORT` |
| Redis | 6379 | `REDIS_PORT` |

For example: `make start API_PORT=8100`. To keep a choice, put `API_PORT = 8100` in `local.mk`.

## Run it all in Docker

```bash
cp .env.example .env
docker compose up --build
```

The console is then at `http://localhost:8080` and the API at `http://localhost:8000`. The sample `.env` uses development mode, so don't put it on a public server as it is.

> [!NOTE]
> Scans can't run this way. The worker image has no Docker client, which the scanners need. Use `make start` for scanning.

## Optional packages

`make install` includes what the API, worker and tests need. Add the others with, for example, `.venv/bin/pip install -e ".[reviewer]"`.

| Extra | Adds |
|---|---|
| `huggingface` | Hugging Face discovery for the command line |
| `gitlab` | GitLab discovery for the command line |
| `reviewer` | The Deep Agents review engine |
| `all` | Everything |

## Common errors

| Message | Fix |
|---|---|
| `Backend not installed` | `make install-backend` |
| `Frontend not installed` | `make install-frontend` |
| Could not start the database | Start Docker, then run `make start-deps` |
| Containers are running but unreachable | Usually a VPN using the same network range. The message prints the exact fix |
| `relation "job" does not exist`, or a missing column | `make migrate` |
| `No module named 'sqlalchemy'` | Run commands from `.venv`, or repeat `make install` |
| Strange package conflicts | `make install-clean` rebuilds `.venv` from scratch |

For problems after installation, see [when something fails](runbook.md#when-something-fails).
