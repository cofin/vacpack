SHELL := /bin/bash
.DEFAULT_GOAL := help
.ONESHELL:
.EXPORT_ALL_VARIABLES:
MAKEFLAGS += --no-print-directory
.SHELLFLAGS := -eu -o pipefail -c

ifndef VERBOSE
.SILENT:
endif

GO ?= go
PYTHON ?= python3
UV ?= uv
LAUNCHER_OUT_DIR ?= src/py/vacpack/_launchers
DIST_DIR ?= dist
TARGETS ?= linux/amd64 linux/arm64 darwin/amd64 darwin/arm64 windows/amd64 windows/arm64

BLUE := $(shell printf "\033[1;34m")
GREEN := $(shell printf "\033[1;32m")
RED := $(shell printf "\033[1;31m")
NC := $(shell printf "\033[0m")
INFO := $(shell printf "$(BLUE)ℹ$(NC)")
OK := $(shell printf "$(GREEN)✓$(NC)")
ERROR := $(shell printf "$(RED)✖$(NC)")

.PHONY: help
help: ## Show available Makefile targets
	@awk 'BEGIN {FS = ":.*##"; printf "\nUsage:\n  make \033[36m<target>\033[0m\n"} /^[a-zA-Z0-9_-]+:.*?##/ { printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2 } /^##@/ { printf "\n\033[1m%s\033[0m\n", substr($$0, 5) } ' $(MAKEFILE_LIST)

##@ Setup & Environment

.PHONY: setup-env
setup-env: ## Configure optional local uv.toml package index override
	@bash tools/scripts/setup-env.sh

.PHONY: install
install: setup-env ## Create virtualenv and install all development dependency groups
	@echo "$(INFO) Syncing dependencies via uv..."
	@$(UV) sync --all-groups
	@echo "$(OK) Environment ready"

.PHONY: destroy
destroy: ## Remove virtualenv and uv.toml
	@echo "$(INFO) Removing .venv and uv.toml..."
	@rm -rf .venv uv.toml
	@echo "$(OK) Virtualenv destroyed"

.PHONY: clean
clean: ## Remove build, test, docs, and cache artifacts
	@echo "$(INFO) Cleaning artifacts and caches..."
	@rm -rf $(DIST_DIR) build $(LAUNCHER_OUT_DIR) site .cache .pytest_cache .ruff_cache .mypy_cache .coverage htmlcov coverage.xml
	@find src tools -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	@echo "$(OK) Clean complete"

.PHONY: upgrade
upgrade: ## Upgrade locked dependencies within constraints
	@echo "$(INFO) Upgrading uv.lock..."
	@$(UV) lock --upgrade
	@$(UV) sync --all-groups
	@echo "$(OK) Dependencies upgraded"

.PHONY: lock
lock: ## Refresh uv.lock without upgrading
	@echo "$(INFO) Refreshing uv.lock..."
	@$(UV) lock
	@echo "$(OK) Lockfile updated"

##@ Quality & Formatting

.PHONY: fix
fix: ## Auto-fix lint issues and format Python and Go sources
	@echo "$(INFO) Auto-fixing and formatting..."
	@$(UV) run --no-sync ruff check --fix src/py tools
	@$(UV) run --no-sync ruff format src/py tools
	@if command -v $(GO) >/dev/null 2>&1; then (cd src/go/launcher && $(GO) fmt ./...); else echo "$(INFO) go not installed; skipping go fmt"; fi
	@echo "$(OK) Formatting complete"

.PHONY: format
format: fix ## Alias for fix

.PHONY: lint-py
lint-py: ## Run Ruff, format check, zuban, slotscheck, and codespell
	@echo "$(INFO) Running Python quality checks..."
	@$(UV) run --no-sync ruff check src/py tools
	@$(UV) run --no-sync ruff format --check src/py tools
	@$(UV) run --no-sync zuban check src/py/vacpack
	@$(UV) run --no-sync zuban check --python-version 3.11 tools
	@$(UV) run --no-sync slotscheck -m vacpack
	@$(UV) run --no-sync codespell
	@echo "$(OK) Python quality checks passed"

.PHONY: lint-go
lint-go: ## Run go vet on the static Go launcher (skips when go is absent)
	@if command -v $(GO) >/dev/null 2>&1; then (cd src/go/launcher && $(GO) vet ./...); else echo "$(INFO) go not installed; skipping go vet"; fi

.PHONY: lint
lint: lint-py lint-go ## Run Python and Go lint checks

.PHONY: lint-all
lint-all: lint prek zizmor ## Run all linters, prek hooks, and GitHub Actions security audit

.PHONY: type-check
type-check: ## Run strict zuban typechecking
	@$(UV) run --no-sync zuban check src/py/vacpack
	@$(UV) run --no-sync zuban check --python-version 3.11 tools

.PHONY: typecheck
typecheck: type-check ## Alias for type-check

.PHONY: slotscheck
slotscheck: ## Verify slotted dataclass invariants
	@$(UV) run --no-sync slotscheck -m vacpack

.PHONY: prek
prek: ## Run all prek hooks across the repository
	@$(UV) run --no-sync prek run --all-files

.PHONY: codespell
codespell: ## Run codespell spellchecker
	@$(UV) run --no-sync codespell

.PHONY: zizmor
zizmor: ## Audit GitHub Actions workflows and composite actions with zizmor
	@$(UV) run --no-sync zizmor --offline .github/workflows .github/actions

##@ Testing

.PHONY: test-unit
test-unit: ## Run fast Python unit test suite
	@$(UV) run --no-sync pytest src/py/tests/unit -q --tb=short

.PHONY: test-py
test-py: ## Run all Python unit and integration tests
	@$(UV) run --no-sync pytest src/py/tests -q --tb=short

.PHONY: test-integration
test-integration: ## Run Python integration tests
	@$(UV) run --no-sync pytest src/py/tests/integration -q --tb=short

.PHONY: test-go
test-go: ## Run Go launcher tests (skips when go is absent)
	@if command -v $(GO) >/dev/null 2>&1; then (cd src/go/launcher && $(GO) test -race -v ./...); else echo "$(INFO) go not installed; skipping go test"; fi

.PHONY: test
test: test-py test-go ## Run Python and Go test suites

.PHONY: coverage
coverage: ## Run Python unit tests with branch coverage report
	@$(UV) run --no-sync pytest src/py/tests/unit --cov=vacpack --cov-report=term-missing --cov-report=html -q

##@ Build & Release

.PHONY: build-launchers
build-launchers: ## Cross-compile static native launchers, .gz copies, and SHA256SUMS
	@mkdir -p "$(LAUNCHER_OUT_DIR)"; \
	for pair in $(TARGETS); do \
		os="$${pair%/*}"; \
		arch="$${pair#*/}"; \
		ext=""; \
		if [ "$${os}" = "windows" ]; then ext=".exe"; fi; \
		out="$(CURDIR)/$(LAUNCHER_OUT_DIR)/vacpack-launcher-$${os}-$${arch}$${ext}"; \
		echo "$(INFO) Building $${out}"; \
		(cd src/go/launcher && CGO_ENABLED=0 GOOS="$${os}" GOARCH="$${arch}" $(GO) build -trimpath -buildvcs=false -ldflags="-s -w -buildid=" -o "$${out}" .); \
	done; \
	$(PYTHON) tools/scripts/build_wheels.py manifest --launchers-dir "$(LAUNCHER_OUT_DIR)"

.PHONY: build-wheel
build-wheel: ## Build Python wheels and sdist into dist/
	@rm -f "$(DIST_DIR)"/vacpack-*.whl "$(DIST_DIR)"/vacpack-*.tar.gz
	@$(UV) build --out-dir "$(DIST_DIR)"
	@all_present=1; \
	for pair in linux/amd64 linux/arm64 darwin/amd64 darwin/arm64 windows/amd64 windows/arm64; do \
		os="$${pair%/*}"; \
		arch="$${pair#*/}"; \
		ext=""; \
		if [ "$${os}" = "windows" ]; then ext=".exe"; fi; \
		if [ ! -f "$(LAUNCHER_OUT_DIR)/vacpack-launcher-$${os}-$${arch}$${ext}" ]; then all_present=0; fi; \
	done; \
	if [ "$${all_present}" -eq 1 ]; then \
		$(PYTHON) tools/scripts/build_wheels.py stamp \
			--base-wheel "$(DIST_DIR)"/vacpack-*-py3-none-any.whl \
			--launchers-dir "$(LAUNCHER_OUT_DIR)" \
			--out-dir "$(DIST_DIR)"; \
	fi

.PHONY: build
build: build-launchers build-wheel ## Build static native launchers, Python wheels, and sdist

.PHONY: verify-wheels
verify-wheels: ## Verify built wheel and sdist metadata, typing markers, and absence of leaks
	@$(UV) run --no-sync python tools/scripts/verify_wheels.py $(DIST_DIR)/vacpack-*.whl $(DIST_DIR)/vacpack-*.tar.gz

.PHONY: release-smoke
release-smoke: ## Build distributions and smoke-test offline wheel installation
	@$(UV) run --no-sync python -m tools.scripts.check_release

.PHONY: _release-preflight
_release-preflight:
	@if [ "$$(git rev-parse --abbrev-ref HEAD)" = "main" ]; then
		echo "$(ERROR) Releases are prepared on a branch and merged by pull request. Run: git switch -c release/next"
		exit 1
	fi

.PHONY: _release-finish
_release-finish:
	@$(UV) lock --offline
	@$(MAKE) --no-print-directory docs
	@version="$$($(UV) run --no-sync bump-my-version show current_version)"
	@prerelease=""
	@case "$$version" in *-*) prerelease=" --prerelease" ;; esac
	@echo "$(OK) Version bumped to $$version"
	@echo ""
	@echo "$(INFO) Next steps:"
	@echo "  1. Add a '## [$$version]' section to CHANGELOG.md"
	@echo "  2. Commit: git commit -S -am 'chore(release): bump to v$$version'"
	@echo "  3. Push the branch and open a pull request"
	@echo "  4. After it merges, publish: gh release create v$$version --target main --generate-notes$$prerelease --title v$$version"

.PHONY: pre-release
pre-release: ## Start or advance a pre-release: make pre-release version=X.Y.Z-alpha.N
	@if ! [[ "$(version)" =~ ^[0-9]+\.[0-9]+\.[0-9]+-(alpha|beta|rc)\.[0-9]+$$ ]]; then
		echo "$(ERROR) Usage: make pre-release version=X.Y.Z-(alpha|beta|rc).N"
		echo ""
		echo "Pre-release workflow:"
		echo "  1. Start alpha:     make pre-release version=0.2.0-alpha.1"
		echo "  2. Next alpha:      make pre-release version=0.2.0-alpha.2"
		echo "  3. Move to beta:    make pre-release version=0.2.0-beta.1"
		echo "  4. Move to rc:      make pre-release version=0.2.0-rc.1"
		echo "  5. Final release:   make release"
		exit 1
	fi
	@$(MAKE) --no-print-directory _release-preflight
	@echo "$(INFO) Preparing pre-release $(version)..."
	@$(UV) run --no-sync bump-my-version bump --new-version "$(version)" pre
	@$(MAKE) --no-print-directory _release-finish

.PHONY: release
release: ## Bump a stable release (bump=patch|minor|major) or finalize the current pre-release (no bump)
	@$(MAKE) --no-print-directory _release-preflight
	@current="$$($(UV) run --no-sync bump-my-version show current_version)"
	@case "$(bump)" in
		patch|minor|major)
			echo "$(INFO) Bumping $$current ($(bump))..."
			$(UV) run --no-sync bump-my-version bump "$(bump)" ;;
		"")
			case "$$current" in
				*-*)
					echo "$(INFO) Finalizing pre-release $$current as $${current%%-*}..."
					$(UV) run --no-sync bump-my-version bump --new-version "$${current%%-*}" pre ;;
				*)
					echo "$(ERROR) $$current is already stable. Usage: make release bump=patch|minor|major"
					exit 1 ;;
			esac ;;
		*)
			echo "$(ERROR) Unknown bump '$(bump)'. Usage: make release bump=patch|minor|major"
			exit 1 ;;
	esac
	@$(MAKE) --no-print-directory _release-finish

##@ Documentation

.PHONY: docs
docs: ## Build and verify Zensical documentation site
	@echo "$(INFO) Building and verifying documentation..."
	@$(UV) run --no-sync python tools/docs/scan_public_docstrings.py
	@$(UV) run --no-sync python tools/docs/generate_cli_docs.py --check
	@$(UV) run --no-sync zensical build --clean
	@$(UV) run --no-sync python tools/docs/postbuild.py
	@$(UV) run --no-sync python tools/docs/verify_docs_artifacts.py --site-dir site
	@echo "$(OK) Documentation built and verified"

.PHONY: docs-serve
docs-serve: ## Serve Zensical documentation site locally
	@$(UV) run --no-sync zensical serve

.PHONY: docs-clean
docs-clean: ## Remove built documentation output
	@rm -rf site .cache

.PHONY: docs-linkcheck
docs-linkcheck: ## Verify built documentation links and artifacts
	@$(UV) run --no-sync python tools/docs/verify_docs_artifacts.py --site-dir site

.PHONY: docs-demos
docs-demos: ## Generate terminal demo GIFs using VHS (requires: brew install vhs ttyd)
	@if ! command -v vhs >/dev/null 2>&1; then \
		echo "$(ERROR) VHS not found. Install with: brew install vhs ttyd"; \
		exit 1; \
	fi
	@if ! command -v ttyd >/dev/null 2>&1; then \
		echo "$(ERROR) ttyd not found. Install with: brew install ttyd"; \
		exit 1; \
	fi
	@mkdir -p docs/assets/demos
	@for tape in docs/_tapes/*.tape; do \
		echo "$(INFO) Recording $$tape..."; \
		vhs "$$tape"; \
	done
	@echo "$(OK) Terminal demo GIFs generated"

##@ Aggregate

.PHONY: check
check: lint test ## Run lint and test suites

.PHONY: check-all
check-all: lint-all test docs ## Run all linters, security checks, tests, and docs verification
