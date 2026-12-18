PYTHON ?= python
.DEFAULT_GOAL := setup
.PHONY: setup test lint seed run demo eval local chatgpt
chatgpt:
	$(PYTHON) -m cineagent.channels.cli --chatgpt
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
	$(PYTHON) -m cineagent.channels.cli
demo:
ifeq ($(wildcard data/real.db),)
	$(PYTHON) -m scripts.seed_sample
endif
	$(PYTHON) -m cineagent.channels.cli --demo
eval:
	$(PYTHON) -m evals.run
