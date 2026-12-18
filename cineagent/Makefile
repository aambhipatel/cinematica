PYTHON ?= python
.PHONY: setup test lint seed run demo eval local
setup:
	$(PYTHON) -m pip install -e ".[dev]"
local:
	$(PYTHON) -m pip install -e ".[local]"
test:
	$(PYTHON) -m pytest -q
lint:
	$(PYTHON) -m ruff check src scripts evals tests
	$(PYTHON) -m black --check src scripts evals tests
seed:
	$(PYTHON) -m scripts.seed_sample
run:
	$(PYTHON) -m uvicorn cineagent.channels.api:app
demo: seed
	$(PYTHON) -m cineagent.channels.cli --demo
eval:
	$(PYTHON) -m evals.run
