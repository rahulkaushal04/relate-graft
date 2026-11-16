PY   ?= .venv/bin/python
PORT ?= 8000

.DEFAULT_GOAL := help
.PHONY: help install test demo view docs bench bench-quick

help:               ## list the commands
	@echo "Graft: make <command>"
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/' | awk -F'\t' '{printf "  %-12s %s\n", $$1, $$2}'

install:            ## create .venv and install graft with its test tools (needs uv)
	@command -v uv >/dev/null || { echo "make install needs uv (https://docs.astral.sh/uv/). Without it:"; \
	  echo "  python3 -m venv .venv && .venv/bin/pip install -U pip && .venv/bin/pip install -e '.[dev]'"; exit 1; }
	uv venv -q --allow-existing --python 3.12 .venv && uv pip install -q --python .venv -e '.[dev]'
	@echo "Installed. Next: make demo, make view or make test"

$(PY):              # any command run before make install installs first
	@$(MAKE) --no-print-directory install

test: | $(PY)       ## run the 67 tests (about 40 seconds)
	$(PY) -m pytest -q

demo: | $(PY)       ## two agents, two branches: git merge fails, graft resolves it (about 10 seconds)
	@$(PY) examples/demo.py

view: | $(PY)       ## open the merge viewer for the demo's three merges in your browser
	@$(PY) -c 'from graft.viewer import serve; serve("docs", $(PORT))'

docs: | $(PY)       ## rebuild the viewer in docs/ from a fresh run of the demo
	@$(PY) examples/demo.py --view docs >/dev/null && echo "docs/ rebuilt; make view to open it"

bench: | $(PY)      ## the full benchmark behind the README's tables (about 15 minutes)
	$(PY) bench/run.py --generic 400 --memory 150 --seeds 7,11 --out bench/RESULTS.md

bench-quick: | $(PY)  ## a two-minute version of the benchmark
	$(PY) bench/run.py --generic 60 --memory 30 --seeds 7 --out /dev/stdout
