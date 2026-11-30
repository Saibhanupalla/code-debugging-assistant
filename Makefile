.PHONY: setup ui demo test lint format sandbox-build eval index clean

# Local macOS sandbox uses OrbStack's Docker-compatible CLI.
# Linux CI overrides with: make sandbox-build DOCKER="docker"
DOCKER ?= docker --context orbstack
PYTHON ?= .venv/bin/python
RUFF ?= .venv/bin/ruff
PYTEST ?= .venv/bin/pytest

setup:
	python -m venv .venv
	$(PYTHON) -m pip install --upgrade pip
	$(PYTHON) -m pip install -r requirements.lock

ui:
	$(PYTHON) -m uvicorn app.main:app --reload

demo: sandbox-build
	@echo "Open http://127.0.0.1:8000"
	$(PYTHON) -m uvicorn app.main:app --reload

test:
	$(PYTEST) -q

lint:
	$(RUFF) check app tests eval sandbox
	$(RUFF) format --check app tests eval sandbox

format:
	$(RUFF) check --fix app tests eval sandbox
	$(RUFF) format app tests eval sandbox

sandbox-build:
	$(DOCKER) build -f sandbox/Dockerfile -t verified-repair-clerk-sandbox:latest .

eval:
	$(PYTHON) -m eval.run

index:
	$(PYTHON) -c "from app.bootstrap import build_repair_service; import os; path=os.environ.get('PROJECT_REPO_PATH','demo_repo'); print(build_repair_service(path).index.index_repository(path))"

clean:
	rm -rf .repair-clerk artifacts .pytest_cache
