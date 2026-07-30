.PHONY: install test lint wheel check clean

install:
	python3 -m venv .venv
	.venv/bin/python -m pip install -e '.[dev]'

test:
	PYTHONWARNINGS=ignore .venv/bin/python -m pytest

lint:
	PYTHONWARNINGS=ignore .venv/bin/python -m ruff check src tests

wheel:
	rm -rf /tmp/kagent-wheelhouse
	PYTHONWARNINGS=ignore .venv/bin/python -m pip wheel --no-deps --no-build-isolation . -w /tmp/kagent-wheelhouse
	ls /tmp/kagent-wheelhouse/kagent-0.1.11-*.whl >/dev/null

check:
	scripts/run_checks.sh

clean:
	rm -rf build dist .pytest_cache .ruff_cache *.egg-info src/*.egg-info
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	find . -type f -name '*.py[co]' -delete
