.PHONY: help install lock api ui test test-cov lint format typecheck migrate revision up down logs check

help:  ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-12s %s\n", $$1, $$2}'

install:  ## Install the project with dev dependencies
	python -m pip install -e ".[dev]"

# --universal resolves for every platform at once and writes the environment
# markers to match. Without it the lock is a snapshot of whatever machine ran
# it: compiled here, it would pin uvloop unconditionally, and `pip install -r
# requirements.txt` would then fail on Windows, where uvloop has no wheels.
lock:  ## Regenerate requirements.txt and requirements-dev.txt from pyproject.toml
	uv pip compile --universal --custom-compile-command "make lock" \
		pyproject.toml -o requirements.txt
	uv pip compile --universal --custom-compile-command "make lock" \
		--extra dev pyproject.toml -o requirements-dev.txt

api:  ## Run the API with autoreload
	uvicorn backend.main:create_app --factory --reload --host 0.0.0.0 --port 8000

ui:  ## Run the NiceGUI frontend
	python -m frontend.main

test:  ## Run the unit test suite
	pytest

test-cov:  ## Run tests with a coverage report
	pytest --cov=backend --cov-report=term-missing

lint:  ## Check formatting and lint rules
	ruff check .
	ruff format --check .

format:  ## Apply formatting and autofixable lint rules
	ruff format .
	ruff check --fix .

typecheck:  ## Run static type checking
	mypy backend frontend

check: lint typecheck test  ## Run every gate CI runs

owner:  ## Create the first owner account (prompts for a password)
	python -m backend.cli create-user --email $(email) --full-name "$(name)" --role owner

migrate:  ## Apply all migrations
	alembic upgrade head

revision:  ## Autogenerate a migration: make revision m="add customers"
	alembic revision --autogenerate -m "$(m)"

up:  ## Start the full stack in Docker
	docker compose up --build

down:  ## Stop the stack and remove volumes
	docker compose down -v

logs:  ## Tail container logs
	docker compose logs -f
