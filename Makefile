# Convenience targets. Every target is a thin wrapper around `uv run`,
# so on Windows without make you can run the commands directly.
.PHONY: sync lint format typecheck test cov check run batch plot export data hooks clean

SCENARIO ?= S0
RUNS ?= 30

sync:
	uv sync

lint:
	uv run ruff check
	uv run ruff format --check

format:
	uv run ruff check --fix
	uv run ruff format

typecheck:
	uv run mypy

test:
	uv run python -m pytest

cov:
	uv run python -m pytest --cov --cov-report=term-missing

check: lint typecheck test

run:
	uv run i43 run --scenario $(SCENARIO)

batch:
	uv run i43 batch --scenario $(SCENARIO) --runs $(RUNS)

plot:
	uv run i43 plot

export:
	uv run i43 export --scenario $(SCENARIO)

# Regenerate data/usek.json and data/vstupy.json from data/raw/*.json
data:
	uv run python scripts/convert_raw.py

hooks:
	uv run pre-commit install

clean:
	uv run python -c "import shutil; [shutil.rmtree(p, ignore_errors=True) for p in ('.pytest_cache', '.mypy_cache', '.ruff_cache', 'htmlcov')]"
