.PHONY: test lint format-check typecheck check

test:
	pytest -q

lint:
	ruff check worker scripts

format-check:
	ruff format --check worker scripts

typecheck:
	mypy --strict worker/app/ink worker/app/timing worker/app/planner

check: lint format-check typecheck test
