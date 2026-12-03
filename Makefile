# ArtBrief developer commands (macOS / Linux / Git Bash).
# On Windows without make, use:  powershell -File scripts/dev.ps1 [dev|test|eval|build]

# Use the project venv if there is one (.venv or venv), else the system python.
VENV_BIN := $(firstword $(wildcard .venv/bin .venv/Scripts venv/bin venv/Scripts))
PY := $(if $(VENV_BIN),$(VENV_BIN)/python,python3)
PORT ?= 8000
IMAGE ?= artbrief

.PHONY: help install dev backend frontend build test eval smoke docker docker-run clean

help:
	@echo "make install     - venv deps + frontend deps"
	@echo "make dev         - FastAPI --reload on :$(PORT) + Vite dev server on :5173 (proxies /api)"
	@echo "make build       - build the React app into frontend/dist (served by FastAPI at /)"
	@echo "make test        - pytest (parser dedupe, net quantity, guardrails)"
	@echo "make eval        - offline eval against the replay fixture"
	@echo "make docker      - build the App Runner image"
	@echo "make docker-run  - run the image locally in replay mode on :8080"

install:
	$(PY) -m pip install -r requirements.txt
	cd frontend && npm ci

# Both servers in one terminal; Ctrl-C stops both.
dev:
	@trap 'kill 0' EXIT INT TERM; \
	$(PY) -m uvicorn backend.main:app --reload --port $(PORT) & \
	(cd frontend && npm run dev) & \
	wait

backend:
	$(PY) -m uvicorn backend.main:app --reload --port $(PORT)

frontend:
	cd frontend && npm run dev

build:
	cd frontend && npm run build

test:
	$(PY) -m pytest -q

eval:
	$(PY) -m eval.run --provider replay

smoke:
	$(PY) scripts/ui_smoke.py http://127.0.0.1:$(PORT) var/smoke

docker:
	docker build --platform linux/amd64 -t $(IMAGE) .

docker-run:
	docker run --rm -p 8080:8080 -e LLM_PROVIDER=replay $(IMAGE)

clean:
	rm -rf frontend/dist var .pytest_cache
