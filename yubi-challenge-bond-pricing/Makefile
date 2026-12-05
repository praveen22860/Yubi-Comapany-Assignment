PYTHON ?= python3
VENV   := .venv
PY     := PYTHONPATH=src $(VENV)/bin/python
IMAGE  := bondengine:1.0.0

.PHONY: run setup test demo bench fuzz coverage serve docker-build docker-run clean

## One command: install pinned deps, run all tests, price sample data, benchmark.
run: test demo bench

$(VENV)/.installed: requirements-dev.lock requirements.lock
	$(PYTHON) -m venv $(VENV)
	$(VENV)/bin/python -m pip install --quiet --require-hashes --only-binary=:all: -r requirements-dev.lock
	touch $@

setup: $(VENV)/.installed

test: setup
	$(PY) -m pytest

demo: setup
	$(PY) -m bondengine demo

bench: setup
	$(PY) -m bondengine bench --size 20000

fuzz: setup
	$(PY) -W error::RuntimeWarning scripts/fuzz.py

coverage: setup
	$(PY) scripts/coverage.py

serve: setup
	$(PY) -m bondengine serve

docker-build:
	docker build -t $(IMAGE) .

docker-run: docker-build
	docker run --rm $(IMAGE)

clean:
	rm -rf $(VENV) .hypothesis .pytest_cache
	find . -name __pycache__ -type d -exec rm -rf {} +
