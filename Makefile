.PHONY: help \
        venv install install-backend install-frontend install-clean install-all dev reset \
        test test-all lint format typecheck verify \
        migrate migrate-down migrate-rev \
        start start-backend start-frontend start-deps start-all _wait-backend bootstrap-admin \
        stop stop-backend stop-frontend stop-deps stop-all \
        status logs logs-api logs-worker logs-frontend \
        run-api run-worker \
        docker-build docker-up docker-down docker-logs hf-space \
        frontend-install frontend-dev frontend-build frontend-lint frontend-test frontend-docker \
        ci clean

# ---------- Configuration ----------

PYTHON ?= python3.12
VENV ?= .venv
VENV_BIN = $(VENV)/bin
PIP = $(VENV_BIN)/pip
# Machine-specific settings (git-ignored), e.g.
#   SELFREPAIR_DOCKER_SUBNET = 172.31.240.0/24
-include local.mk

# Alembic database URL. Empty: SelfRepair's compose Postgres (make start-deps).
DB_URL ?=
# Subnet for the dev compose network. Leave empty to let Docker choose; set it
# when a VPN routes Docker's choice (see deploy/compose/docker-compose.subnet.yml).
SELFREPAIR_DOCKER_SUBNET ?=
export SELFREPAIR_DOCKER_SUBNET
COMPOSE = docker compose -f deploy/compose/docker-compose.dev.yml \
  $(if $(SELFREPAIR_DOCKER_SUBNET),-f deploy/compose/docker-compose.subnet.yml)
# Preferred host ports for SelfRepair's own Postgres/Redis (make start-deps);
# the next free one is used when another stack holds them.
PG_PORT ?= 5432
REDIS_PORT ?= 6379
# Org for `make bootstrap-admin` (ADMIN_EMAIL is required on its command line).
ADMIN_ORG ?= local
ADMIN_EMAIL ?=
# Host ports the running compose Postgres/Redis publish (empty when stopped).
# Everything reads them back from docker, so it always matches the containers.
COMPOSE_PG_PORT = $(COMPOSE) port postgres 5432 2>/dev/null | head -1 | sed 's/.*://'
COMPOSE_REDIS_PORT = $(COMPOSE) port redis 6379 2>/dev/null | head -1 | sed 's/.*://'
# Shell snippet: sets $$URL for alembic to DB_URL, else the compose Postgres.
DB_URL_SH = URL="$(DB_URL)"; \
  [ -n "$$URL" ] || URL=postgresql+psycopg://selfrepair:selfrepair@localhost:$$($(COMPOSE_PG_PORT) | grep . || echo 5432)/selfrepair
# Shell snippet: points the API and worker at SelfRepair's compose Postgres and
# Redis when they run, unless SELFREPAIR_DATABASE_URL / SELFREPAIR_REDIS_URL
# are already set.
DEPS_ENV_SH = PG=$$($(COMPOSE_PG_PORT)); RD=$$($(COMPOSE_REDIS_PORT)); \
  if [ -z "$$SELFREPAIR_DATABASE_URL" ]; then \
    if [ -n "$$PG" ]; then \
      export SELFREPAIR_DATABASE_URL=postgresql+asyncpg://selfrepair:selfrepair@localhost:$$PG/selfrepair; \
      echo "Using SelfRepair's Postgres on :$$PG"; \
    else \
      echo "\033[33mSelfRepair's Postgres is not running\033[0m (sign-in needs it). Run: make start-deps"; \
    fi; \
  fi; \
  if [ -z "$$SELFREPAIR_REDIS_URL" ] && [ -n "$$RD" ]; then \
    export SELFREPAIR_REDIS_URL=redis://localhost:$$RD/0; \
    echo "Using SelfRepair's Redis on :$$RD"; \
  fi
FRONTEND_DIR = frontend

LOGS_DIR = logs
PIDS_DIR = .pids
API_PID = $(PIDS_DIR)/api.pid
WORKER_PID = $(PIDS_DIR)/worker.pid
FRONTEND_PID = $(PIDS_DIR)/frontend.pid
# Preferred ports. When one is taken (another project's stack, a
# `kubectl port-forward`, a container), `make start` uses the next free port
# and records it in $(PIDS_DIR)/*.port. Whatever holds the port is left alone.
API_PORT ?= 8000
FRONTEND_PORT ?= 3000
API_PORT_FILE = $(PIDS_DIR)/api.port
FRONTEND_PORT_FILE = $(PIDS_DIR)/frontend.port
API_WAIT ?= 60
# Local runs accept sign-ups from the console; the first account is the admin.
# Turn off with SELFREPAIR_ALLOW_SIGNUP=0. Outside make, production is closed.
# Folders the "Connect repo" wizard may browse for local repositories: your home
# and the folder holding this checkout. Override in local.mk (separate with ":").
LOCAL_REPO_ROOTS ?= $(HOME):$(abspath ..)
# Key that encrypts saved access tokens; created once, git-ignored.
SECRET_KEY_FILE = state/secret.key
# Shell snippet: settings shared by the API and the worker for local runs.
LOCAL_ENV_SH = export SELFREPAIR_LOCAL_REPO_ROOTS="$${SELFREPAIR_LOCAL_REPO_ROOTS-$(LOCAL_REPO_ROOTS)}"; \
  export SELFREPAIR_LOCAL_SERVICES="$${SELFREPAIR_LOCAL_SERVICES-1}"; \
  if [ -z "$$SELFREPAIR_SECRET_KEY$$SESSION_SECRET" ]; then \
    mkdir -p $(dir $(SECRET_KEY_FILE)); \
    [ -s $(SECRET_KEY_FILE) ] || (umask 077; $(PORT_PYTHON) -c 'import secrets; print(secrets.token_hex(32))' > $(SECRET_KEY_FILE)); \
    export SELFREPAIR_SECRET_KEY=$$(cat $(SECRET_KEY_FILE)); \
  fi
SIGNUP_ENV = SELFREPAIR_ALLOW_SIGNUP="$${SELFREPAIR_ALLOW_SIGNUP:-1}"
# Watch only the API package for --reload. Watching the whole repo (.venv,
# frontend/node_modules) is slow on WSL's /mnt/c: the reloader then takes
# over 30s to exit on `make stop`, holding the port.
RELOAD_DIRS ?= --reload-dir selfrepair
# The port finder runs on the venv Python when there is one, else python3.
PORT_PYTHON = $(if $(wildcard $(VENV_BIN)/python),$(VENV_BIN)/python,python3)
FREE_PORT = $(PORT_PYTHON) scripts/free_port.py

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) \
	  | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'

# ============== Setup ==============

install: install-backend install-frontend ## Install backend (Python) + frontend (npm) deps
	@echo ""
	@echo "  Installed. Bring everything up with: \033[36mmake start\033[0m"

install-backend: venv ## Install backend Python deps in .venv (editable, [dev,server])
	$(PIP) install -e ".[dev,server]"

install-frontend: ## Install frontend npm deps
	cd $(FRONTEND_DIR) && npm install

install-clean: reset venv install ## Wipe .venv and reinstall everything from scratch

install-all: venv ## Install backend + frontend + huggingface/gitlab extras
	$(PIP) install -e ".[all]"
	cd $(FRONTEND_DIR) && npm install

dev: install ## Alias for install

venv: ## Create .venv (Python 3.11 or 3.12)
	@if [ ! -d "$(VENV)" ]; then \
	  echo "Creating $(VENV) with $(PYTHON)..."; \
	  $(PYTHON) -m venv $(VENV); \
	  $(PIP) install -U pip; \
	else \
	  echo "$(VENV) exists; use 'make reset' to recreate."; \
	fi

reset: stop ## Remove .venv (stops services first)
	rm -rf $(VENV)

# ============== Run lifecycle ==============

# `make start` is the one command devs run to bring up the whole stack.
# Order matters: backend first so the frontend dev server can proxy /api
# without hitting connection-refused errors during HMR boot.
start: stop _ensure-deps ## Start database, API + worker, then frontend (busy port: next free one)
	@$(MAKE) --no-print-directory start-backend
	@$(MAKE) --no-print-directory _wait-backend
	@$(MAKE) --no-print-directory start-frontend
	@API=$$(cat $(API_PORT_FILE) 2>/dev/null || echo $(API_PORT)); \
	FE=$$(cat $(FRONTEND_PORT_FILE) 2>/dev/null || echo $(FRONTEND_PORT)); \
	echo ""; \
	echo "  \033[32mAPI\033[0m       http://localhost:$$API/docs"; \
	echo "  \033[32mFrontend\033[0m  http://localhost:$$FE"; \
	echo ""
	@echo "  make logs      tail logs from all three services"
	@echo "  make status    see what's running"
	@echo "  make stop      stop everything"

# Without its own Postgres the API falls back to localhost:5432, which may be
# another project's database. Skipped when SELFREPAIR_DATABASE_URL is set.
_ensure-deps:
	@if [ -z "$$SELFREPAIR_DATABASE_URL" ] && \
	  { [ -z "$$($(COMPOSE_PG_PORT))" ] || [ -z "$$($(COMPOSE_REDIS_PORT))" ]; }; then \
	  echo "Starting SelfRepair's Postgres + Redis..."; \
	  $(MAKE) --no-print-directory start-deps || \
	    echo "\033[33mCould not start the database;\033[0m sign-in and sign-up won't work until 'make start-deps' succeeds."; \
	elif [ -z "$$SELFREPAIR_DATABASE_URL$(DB_URL)" ] && [ -x "$(VENV_BIN)/alembic" ]; then \
	  $(MAKE) --no-print-directory migrate || \
	    echo "\033[33mCould not update the database;\033[0m run 'make migrate' to see why."; \
	fi

.PHONY: _ensure-deps

start-backend: ## Start API (uvicorn) + worker (arq) in the background
	@if [ ! -x "$(VENV_BIN)/uvicorn" ]; then \
	  echo "\033[31mBackend not installed.\033[0m Run: make install-backend"; \
	  exit 1; \
	fi
	@if [ -f $(API_PID) ] && kill -0 $$(cat $(API_PID)) 2>/dev/null; then \
	  echo "API already running (pid $$(cat $(API_PID))). Run: make stop"; \
	  exit 1; \
	fi
	@mkdir -p $(LOGS_DIR) $(PIDS_DIR)
	@$(DEPS_ENV_SH); $(LOCAL_ENV_SH); \
	PORT=$$($(FREE_PORT) $(API_PORT)) || exit 1; \
	if [ "$$PORT" != "$(API_PORT)" ]; then \
	  echo "\033[33mPort $(API_PORT) is in use;\033[0m the API uses :$$PORT instead."; \
	fi; \
	echo $$PORT > $(API_PORT_FILE); \
	echo "Starting API on :$$PORT..."; \
	$(SIGNUP_ENV) nohup $(VENV_BIN)/uvicorn selfrepair.api.main:app \
	  --host 0.0.0.0 --port $$PORT --reload $(RELOAD_DIRS) \
	  > $(LOGS_DIR)/api.log 2>&1 & echo $$! > $(API_PID); \
	echo "Starting Arq worker..."; \
	nohup $(VENV_BIN)/arq selfrepair.worker.main.WorkerSettings \
	  > $(LOGS_DIR)/worker.log 2>&1 & echo $$! > $(WORKER_PID)

start-frontend: ## Start the Vite dev server in the background
	@if [ ! -d "$(FRONTEND_DIR)/node_modules" ]; then \
	  echo "\033[31mFrontend not installed.\033[0m Run: make install-frontend"; \
	  exit 1; \
	fi
	@if [ -f $(FRONTEND_PID) ] && kill -0 $$(cat $(FRONTEND_PID)) 2>/dev/null; then \
	  echo "Frontend already running (pid $$(cat $(FRONTEND_PID))). Run: make stop"; \
	  exit 1; \
	fi
	@mkdir -p $(LOGS_DIR) $(PIDS_DIR)
	@PORT=$$($(FREE_PORT) $(FRONTEND_PORT)) || exit 1; \
	API=$$(cat $(API_PORT_FILE) 2>/dev/null || echo $(API_PORT)); \
	TARGET="$${VITE_API_TARGET:-http://127.0.0.1:$$API}"; \
	if [ "$$PORT" != "$(FRONTEND_PORT)" ]; then \
	  echo "\033[33mPort $(FRONTEND_PORT) is in use;\033[0m the frontend uses :$$PORT instead."; \
	fi; \
	echo $$PORT > $(FRONTEND_PORT_FILE); \
	echo "Starting frontend on :$$PORT (/api -> $$TARGET)..."; \
	cd $(FRONTEND_DIR) && (VITE_API_TARGET="$$TARGET" nohup npm run dev -- --port $$PORT \
	  > $(abspath $(LOGS_DIR))/frontend.log 2>&1 & echo $$! > $(abspath $(FRONTEND_PID)))

start-deps: ## Bring up SelfRepair's Postgres + Redis (docker compose) and migrate
	@PG=$$($(COMPOSE_PG_PORT)); RD=$$($(COMPOSE_REDIS_PORT)); \
	if [ -z "$$PG" ]; then \
	  PG=$$($(FREE_PORT) $(PG_PORT)) || exit 1; \
	  [ "$$PG" = "$(PG_PORT)" ] || echo "\033[33mPort $(PG_PORT) is in use;\033[0m Postgres uses :$$PG instead."; \
	fi; \
	if [ -z "$$RD" ]; then \
	  RD=$$($(FREE_PORT) $(REDIS_PORT)) || exit 1; \
	  [ "$$RD" = "$(REDIS_PORT)" ] || echo "\033[33mPort $(REDIS_PORT) is in use;\033[0m Redis uses :$$RD instead."; \
	fi; \
	echo "Starting Postgres on :$$PG and Redis on :$$RD..."; \
	SELFREPAIR_PG_PORT=$$PG SELFREPAIR_REDIS_PORT=$$RD $(COMPOSE) up -d --wait postgres redis
	@# Healthy containers can still be unreachable from here: Docker's port
	@# proxy accepts the connection, but a VPN route for the container subnet
	@# swallows the traffic behind it. Ask Redis itself before migrating.
	@RD=$$($(COMPOSE_REDIS_PORT)); \
	if ! $(PORT_PYTHON) scripts/redis_ping.py $$RD; then \
	  IP=$$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' $$($(COMPOSE) ps -q redis) 2>/dev/null); \
	  echo "\033[31mSelfRepair's containers are running but unreachable through :$$RD.\033[0m"; \
	  echo "Their network ($$IP) is probably routed elsewhere, e.g. by a VPN. Check: ip route get $$IP"; \
	  echo "Fix: pick a subnet that check sends to your normal default route, then recreate:"; \
	  echo "  make stop-deps"; \
	  echo "  echo 'SELFREPAIR_DOCKER_SUBNET = 172.31.240.0/24' >> local.mk"; \
	  echo "  make start-deps"; \
	  exit 1; \
	fi
	@if [ -x "$(VENV_BIN)/alembic" ]; then \
	  $(MAKE) --no-print-directory migrate; \
	else \
	  $(COMPOSE) run --rm migrate; \
	fi

bootstrap-admin: ## Create or update a local admin login: make bootstrap-admin ADMIN_EMAIL=you@example.com
	@if [ -z "$(ADMIN_EMAIL)" ]; then \
	  echo "Usage: make bootstrap-admin ADMIN_EMAIL=you@example.com [ADMIN_ORG=$(ADMIN_ORG)]"; \
	  exit 1; \
	fi
	@if [ ! -x "$(VENV_BIN)/python" ]; then \
	  echo "\033[31mBackend not installed.\033[0m Run: make install-backend"; \
	  exit 1; \
	fi
	@PG=$$($(COMPOSE_PG_PORT)); \
	URL="$${SELFREPAIR_DATABASE_URL:-postgresql+asyncpg://selfrepair:selfrepair@localhost:$${PG:-5432}/selfrepair}"; \
	PW="$$SELFREPAIR_BOOTSTRAP_PASSWORD"; \
	if [ -z "$$PW" ]; then \
	  trap 'stty echo 2>/dev/null' EXIT INT TERM; \
	  printf "Password for $(ADMIN_EMAIL): "; stty -echo 2>/dev/null; read -r PW; stty echo 2>/dev/null; echo; \
	  printf "Repeat password: "; stty -echo 2>/dev/null; read -r PW2; stty echo 2>/dev/null; echo; \
	  [ "$$PW" = "$$PW2" ] || { echo "Passwords do not match."; exit 1; }; \
	fi; \
	[ $${#PW} -ge 8 ] || { echo "Use a password of at least 8 characters."; exit 1; }; \
	SELFREPAIR_DATABASE_URL="$$URL" \
	SELFREPAIR_BOOTSTRAP_ORG="$(ADMIN_ORG)" \
	SELFREPAIR_BOOTSTRAP_EMAIL="$(ADMIN_EMAIL)" \
	SELFREPAIR_BOOTSTRAP_PASSWORD="$$PW" \
	  $(VENV_BIN)/python -m scripts.bootstrap_admin

start-all: start-deps start ## Start postgres+redis (docker) + backend + frontend

_wait-backend:
	@PORT=$$(cat $(API_PORT_FILE) 2>/dev/null || echo $(API_PORT)); \
	printf "Waiting for API on :$$PORT"; \
	for i in $$(seq 1 $(API_WAIT)); do \
	  if curl -fsS http://127.0.0.1:$$PORT/healthz >/dev/null 2>&1; then \
	    printf " \033[32mready\033[0m\n"; \
	    exit 0; \
	  fi; \
	  if [ -f $(API_PID) ] && ! kill -0 $$(cat $(API_PID)) 2>/dev/null; then \
	    printf " \033[31mAPI exited\033[0m (check $(LOGS_DIR)/api.log)\n"; \
	    exit 1; \
	  fi; \
	  printf "."; \
	  sleep 1; \
	done; \
	printf " \033[33mtimed out\033[0m (check $(LOGS_DIR)/api.log)\n"

stop: stop-frontend stop-backend ## Stop everything (frontend, API, worker)

stop-backend: ## Stop API + worker
	@if [ -f $(API_PID) ]; then \
	  PID=$$(cat $(API_PID)); \
	  if kill -0 $$PID 2>/dev/null; then \
	    echo "Stopping API (pid $$PID)..."; \
	    kill $$PID 2>/dev/null || true; \
	    pkill -P $$PID 2>/dev/null || true; \
	    for i in $$(seq 1 50); do kill -0 $$PID 2>/dev/null || break; sleep 0.2; done; \
	  fi; \
	  rm -f $(API_PID); \
	fi
	@if [ -f $(WORKER_PID) ]; then \
	  PID=$$(cat $(WORKER_PID)); \
	  if kill -0 $$PID 2>/dev/null; then \
	    echo "Stopping worker (pid $$PID)..."; \
	    kill $$PID 2>/dev/null || true; \
	    pkill -P $$PID 2>/dev/null || true; \
	  fi; \
	  rm -f $(WORKER_PID); \
	fi
	@# Leftover API processes (a lost pidfile, an orphaned reload worker) on the
	@# port we used. Only processes from this repo's venv are stopped; another
	@# project's server or a port-forward on that port is left alone.
	@PORT=$$(cat $(API_PORT_FILE) 2>/dev/null || echo $(API_PORT)); \
	for P in $$(lsof -tiTCP:$$PORT -sTCP:LISTEN 2>/dev/null); do \
	  if ps -o args= -p $$P 2>/dev/null | grep -qF -- "$(abspath $(VENV))/"; then \
	    echo "Stopping leftover API process $$P on :$$PORT..."; \
	    kill $$P 2>/dev/null || true; \
	  fi; \
	done; \
	rm -f $(API_PORT_FILE)

stop-frontend: ## Stop the frontend dev server
	@if [ -f $(FRONTEND_PID) ]; then \
	  PID=$$(cat $(FRONTEND_PID)); \
	  if kill -0 $$PID 2>/dev/null; then \
	    echo "Stopping frontend (pid $$PID)..."; \
	    kill $$PID 2>/dev/null || true; \
	    pkill -P $$PID 2>/dev/null || true; \
	    for i in $$(seq 1 50); do kill -0 $$PID 2>/dev/null || break; sleep 0.2; done; \
	  fi; \
	  rm -f $(FRONTEND_PID); \
	fi
	@# The Vite server is a grandchild of the npm pid above, so stop it by port,
	@# but only when it runs from this repo's frontend/.
	@PORT=$$(cat $(FRONTEND_PORT_FILE) 2>/dev/null || echo $(FRONTEND_PORT)); \
	for P in $$(lsof -tiTCP:$$PORT -sTCP:LISTEN 2>/dev/null); do \
	  if ps -o args= -p $$P 2>/dev/null | grep -qF -- "$(abspath $(FRONTEND_DIR))/"; then \
	    echo "Stopping leftover frontend process $$P on :$$PORT..."; \
	    kill $$P 2>/dev/null || true; \
	  fi; \
	done; \
	rm -f $(FRONTEND_PORT_FILE)

stop-deps: ## Stop postgres + redis (docker compose)
	$(COMPOSE) down

stop-all: stop stop-deps ## Stop backend + frontend + deps

status: ## Show running service status
	@for svc in api worker frontend; do \
	  pidfile=$(PIDS_DIR)/$$svc.pid; portfile=$(PIDS_DIR)/$$svc.port; \
	  if [ -f "$$pidfile" ] && kill -0 $$(cat "$$pidfile") 2>/dev/null; then \
	    url=""; [ -f "$$portfile" ] && url="  http://localhost:$$(cat $$portfile)"; \
	    printf "  %-9s \033[32mrunning\033[0m  pid %s%s\n" "$$svc" "$$(cat $$pidfile)" "$$url"; \
	  else \
	    printf "  %-9s \033[2mstopped\033[0m\n" "$$svc"; \
	  fi; \
	done

logs: ## Tail logs from API + worker + frontend
	@mkdir -p $(LOGS_DIR)
	@touch $(LOGS_DIR)/api.log $(LOGS_DIR)/worker.log $(LOGS_DIR)/frontend.log
	@tail -F $(LOGS_DIR)/api.log $(LOGS_DIR)/worker.log $(LOGS_DIR)/frontend.log

logs-api: ## Tail API log only
	@mkdir -p $(LOGS_DIR) && touch $(LOGS_DIR)/api.log && tail -F $(LOGS_DIR)/api.log

logs-worker: ## Tail worker log only
	@mkdir -p $(LOGS_DIR) && touch $(LOGS_DIR)/worker.log && tail -F $(LOGS_DIR)/worker.log

logs-frontend: ## Tail frontend log only
	@mkdir -p $(LOGS_DIR) && touch $(LOGS_DIR)/frontend.log && tail -F $(LOGS_DIR)/frontend.log

# ============== Tests / lint ==============

test: ## Run unit tests
	$(VENV_BIN)/pytest tests/unit -q

test-all: ## Run all tests (unit + integration)
	$(VENV_BIN)/pytest tests -q

lint: ## Run ruff (no autofix) + mypy (non-blocking)
	$(VENV_BIN)/ruff check selfrepair tests
	$(VENV_BIN)/mypy selfrepair || true

format: ## Auto-fix ruff issues
	$(VENV_BIN)/ruff check --fix selfrepair tests
	$(VENV_BIN)/mypy selfrepair || true

typecheck: ## Strict mypy (blocking)
	$(VENV_BIN)/mypy selfrepair

# ============== Database ==============

migrate: ## Apply database migrations (DB_URL, else SelfRepair's compose Postgres)
	@$(DB_URL_SH); echo "alembic upgrade head -> $${URL##*@}"; \
	DATABASE_URL="$$URL" $(VENV_BIN)/alembic upgrade head

migrate-down: ## Roll back the last migration
	@$(DB_URL_SH); echo "alembic downgrade -1 -> $${URL##*@}"; \
	DATABASE_URL="$$URL" $(VENV_BIN)/alembic downgrade -1

migrate-rev: ## Generate a new migration (use M="message")
	@$(DB_URL_SH); DATABASE_URL="$$URL" $(VENV_BIN)/alembic revision --autogenerate -m "$(M)"

# ============== Foreground run targets (no PID tracking) ==============

run-api: ## Run API in the foreground (Ctrl-C to stop)
	@$(DEPS_ENV_SH); $(LOCAL_ENV_SH); \
	$(SIGNUP_ENV) exec $(VENV_BIN)/uvicorn selfrepair.api.main:app --host 0.0.0.0 --port $(API_PORT) --reload $(RELOAD_DIRS)

run-worker: ## Run worker in the foreground
	@$(DEPS_ENV_SH); $(LOCAL_ENV_SH); \
	exec $(VENV_BIN)/arq selfrepair.worker.main.WorkerSettings

# ============== Docker (full stack) ==============

docker-build: ## Build the production backend image
	docker build -f deploy/docker/Dockerfile -t selfrepair:dev .

hf-space: ## Rebuild the console into deploy/huggingface (the HF Space) before pushing it
	./scripts/build_hf_space.sh

docker-up: ## Bring up the full dev stack (postgres+redis+api+worker)
	$(COMPOSE) up -d --build
	$(COMPOSE) run --rm migrate

docker-down: ## Tear down the full dev stack
	$(COMPOSE) down -v

docker-logs: ## Tail logs from the full dev stack
	$(COMPOSE) logs -f --tail=100

# ============== Frontend (foreground / image) ==============

frontend-install: install-frontend ## Alias for install-frontend

frontend-dev: ## Run Vite dev server in foreground
	cd $(FRONTEND_DIR) && npm run dev

frontend-build: ## Build static prod bundle into frontend/dist
	cd $(FRONTEND_DIR) && npm run build

frontend-lint: ## ESLint the frontend
	cd $(FRONTEND_DIR) && npm run lint

frontend-test: ## Run the frontend tests
	cd $(FRONTEND_DIR) && npm test

frontend-docker: ## Build the nginx-served console image
	docker build -t selfrepair-console:dev $(FRONTEND_DIR)

# ============== Meta ==============

ci: lint test ## What CI runs: lint + unit tests

verify: lint test frontend-lint frontend-test frontend-build ## Full pre-push check: ruff + pytest + ESLint + frontend tests + vite build

clean: ## Remove build artefacts and caches (does not stop services or remove .venv)
	find . -name "__pycache__" -type d -prune -exec rm -rf {} +
	find . -name "*.pyc" -delete
	rm -rf .pytest_cache .ruff_cache .mypy_cache build dist *.egg-info htmlcov .coverage
	rm -rf $(FRONTEND_DIR)/dist $(FRONTEND_DIR)/node_modules/.vite
	rm -rf $(LOGS_DIR) $(PIDS_DIR)
