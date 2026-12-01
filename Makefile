# Runlist API tests (Python, pytest + Tavern). `make help` lists the commands; docs/RUNNING.md
# explains them. Needs uv (https://docs.astral.sh/uv/) and Docker; Node.js only for the HTML report.
SHELL := /bin/bash
PYTEST := uv run pytest -p no:cacheprovider
WORKERS ?= 4
PAR := -n $(WORKERS)
REPORTS := --alluredir=reports/allure-results --clean-alluredir --junitxml=reports/junit.xml
REPORT := reports/allure-report/index.html

.DEFAULT_GOAL := help
.PHONY: help install env stack-up stack-down stack-status stack-reset sweep \
        test smoke regression full green area admin framework serial one \
        report serve open summary coverage lint format pipeline act act-list clean

help: ## List the commands
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  \033[36m%-13s\033[0m %s\n", $$1, $$2}'

install: ## Create .venv with the pinned dependencies (uv.lock)
	uv sync --frozen

env: ## Create .env, taking the admin credentials from ../restapi-spring-runlist/.env
	@test ! -f .env || { echo ".env already exists"; exit 1; }
	@{ echo "# Local settings (git-ignored). See .env.example."; \
	   grep -E '^BASE_URL=' .env.example; \
	   grep -E '^APP_ADMIN_(USERNAME|PASSWORD)=' ../restapi-spring-runlist/.env 2>/dev/null || grep -E '^APP_ADMIN_' .env.example; } > .env
	@chmod 600 .env && echo "Created .env (admin password copied, not shown)."

# ---- dev stack ---------------------------------------------------------------------------------
stack-up: ## Start the local dev stack (DB + API in Docker), or reuse it if it's running
	scripts/dev-stack.sh up

stack-down: ## Stop the dev stack (keeps the data)
	scripts/dev-stack.sh down

stack-status: ## Show the dev stack and whether the API answers
	scripts/dev-stack.sh status

stack-reset: ## Reload the seed and restart the API (also removes the admin tests' catalog rows)
	scripts/dev-stack.sh reset

sweep: ## Delete leftover test users of interrupted runs (dev DB only)
	scripts/dev-stack.sh sweep

# ---- tests -------------------------------------------------------------------------------------
test: ## Everything but the opt-in admin tests (the default run)
	$(PYTEST) $(PAR) $(REPORTS) -m "not framework"

smoke: ## p1: every H1 (each endpoint's happy path)
	$(PYTEST) $(PAR) $(REPORTS) -m p1

regression: ## p1 + p2: every build
	$(PYTEST) $(PAR) $(REPORTS) -m "(p1 or p2) and not framework"

full: ## Everything, admin included (needs APP_ADMIN_PASSWORD; leaves catalog rows)
	$(PYTEST) $(PAR) $(REPORTS) --admin -m "not framework"

green: ## Everything except admin and the known API differences (docs/FINDINGS.md)
	$(PYTEST) $(PAR) $(REPORTS) -m "not framework and not known_issue"

area: ## One area: make area AREA=playlists (auth, account, users, tracks, catalog, cross…)
	$(PYTEST) $(PAR) $(REPORTS) $(if $(filter admin,$(AREA)),--admin) -m "$(AREA)"

admin: ## Only the admin tests (opt-in)
	$(PYTEST) $(PAR) $(REPORTS) --admin -m admin

serial: ## Only the tests that compare shared counters
	$(PYTEST) $(REPORTS) -m serial

one: ## One case by ID or name: make one CASE=T-PL-01-H1
	$(PYTEST) -v -k "$(CASE)" $(if $(findstring ADM,$(CASE)),--admin)

framework: ## The framework's own self-tests (no API needed)
	$(PYTEST) -m framework

# ---- reports -----------------------------------------------------------------------------------
report: ## Build the Allure 3 report from the last run (reports/allure-report)
	npx --yes allure@3 generate reports/allure-results
	@echo "Open: $(REPORT)"

serve: report ## Build the Allure report and open it
	@$(MAKE) --no-print-directory open

open: ## Open the last built report
	open $(REPORT) 2>/dev/null || xdg-open $(REPORT)

summary: ## Markdown summary of the last run + quality gate
	python3 scripts/results-summary.py reports/junit.xml

coverage: ## Map every design case to its test (docs/COVERAGE.md)
	python3 scripts/coverage.py --write docs/COVERAGE.md

# ---- quality -----------------------------------------------------------------------------------
lint: ## ruff (Python) + yamllint (tests, workflow) + actionlint (workflow)
	uv run ruff check src tests scripts
	uv run ruff format --check src tests scripts
	uv run yamllint -s tests .github
	@command -v actionlint >/dev/null && actionlint || echo "actionlint not installed: skipped"

format: ## Format the Python code
	uv run ruff check --fix src tests scripts
	uv run ruff format src tests scripts

# ---- pipeline ----------------------------------------------------------------------------------
pipeline: ## Run the CI pipeline locally: self-tests, stack, tests, report, summary + gate
	scripts/pipeline.sh

act: ## Run the GitHub workflow itself locally with act (stack must be up); results land in reports/
	act workflow_dispatch -W .github/workflows/api-tests.yml \
	  --input markers="$(MARKERS)" --input admin=false \
	  --env-file .env --bind

act-list: ## Show the workflow's jobs as act sees them
	act workflow_dispatch -W .github/workflows/api-tests.yml -l

clean: ## Delete reports and caches
	rm -rf reports .pytest_cache .ruff_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
