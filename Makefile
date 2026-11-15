PY ?= .venv/bin/python

.PHONY: install test demo bench bench-quick

install:            ## create .venv and install graft with test dependencies
	uv venv -q --python 3.12 .venv && uv pip install -q --python .venv -e '.[dev]'

test:               ## unit, agent-memory and end-to-end git tests (json, markdown, parquet codecs)
	$(PY) -m pytest -q

demo:               ## two agents, two branches, git merge fails, graft resolve merges
	$(PY) examples/demo.py

bench:              ## the full benchmark behind the README tables (about 15 minutes)
	$(PY) bench/run.py --generic 400 --memory 150 --seeds 7,11 --out bench/RESULTS.md

bench-quick:        ## a two-minute version
	$(PY) bench/run.py --generic 60 --memory 30 --seeds 7 --out /dev/stdout
