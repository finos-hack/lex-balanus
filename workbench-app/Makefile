# Use the venv's interpreter when present so `make app` works without activation
PY := $(shell test -x .venv/bin/python && echo .venv/bin/python || echo python3)

.PHONY: check test smoke models models-live models-updates connections install publish-examples

install:
	pip install -e ".[dev]"

check: test
	@echo "make check: OK"

test:
	$(PY) -m pytest

# Live smoke test through OpenRouter (requires OPENROUTER_API_KEY in env)
smoke:
	$(PY) scripts/smoke.py

# List the current OpenRouter catalog entries for the models configured in models.yaml
models:
	$(PY) scripts/check_models.py

# Live check: every configured model answers with zero-data-retention forced on (tiny cost)
models-live:
	$(PY) scripts/check_models_live.py

# Report newer releases of every configured model (reads the live catalog; changes nothing)
models-updates:
	$(PY) scripts/model_updates.py

# Live check of your own model connections (Azure, Bedrock, Foundry, self-hosted):
# one tiny request per deployment in models.yaml, plus any task left without a route
connections:
	$(PY) scripts/check_connections.py

# Start the workbench app (http://localhost:8000). Another port: make app PORT=8001
PORT ?= 8000
app:
	@if command -v lsof >/dev/null 2>&1 && lsof -ti:$(PORT) >/dev/null 2>&1; then \
	  echo "Port $(PORT) is already in use. Stop whatever is using it, or run: make app PORT=8001"; exit 1; fi
	PYTHONPATH=src $(PY) -m uvicorn --factory workbench.server:create_app --port $(PORT)

# Copy your working versions of the public example programs into ../examples/
# (never touches live programs, restricted/ or explorations/; deletes nothing)
publish-examples:
	$(PY) scripts/publish_examples.py

# Live skill eval suite (ADR-011; M1 exit). Requires OPENROUTER_API_KEY.
evals:
	$(PY) scripts/run_evals.py
