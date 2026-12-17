PYTHON ?= python3

.PHONY: build check test lint format typecheck run clean

build:
	bash ./build.sh

check:
	PYTHON="$(PYTHON)" bash ./check.sh

test:
	"$(PYTHON)" -m pytest

lint:
	"$(PYTHON)" -m ruff check src tests

format:
	"$(PYTHON)" -m ruff format src tests
	"$(PYTHON)" -m ruff check --fix src tests

typecheck:
	"$(PYTHON)" -m mypy src

run:
	PYTHON="$(PYTHON)" bash ./run.sh

clean:
	rm -rf .coverage .mypy_cache .pytest_cache .ruff_cache htmlcov
	rm -f output/demo.db output/demo.db-wal output/demo.db-shm
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
