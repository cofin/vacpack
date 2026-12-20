SHELL := /bin/bash
.ONESHELL:
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

GO ?= go
UV ?= uv
STUB_OUT_DIR ?= src/py/vacpack/_stubs
DIST_DIR ?= dist
TARGETS ?= linux/amd64 linux/arm64

.PHONY: help
help: ## Show available targets
	@awk 'BEGIN {FS = ":.*##"; printf "\nUsage:\n  make \033[36m<target>\033[0m\n\n"} /^[a-zA-Z0-9_-]+:.*?##/ { printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

.PHONY: install
install: ## Create virtualenv and install development dependencies
	@$(UV) sync --dev

.PHONY: lint
lint: ## Run Ruff and go vet checks
	@$(UV) run --no-sync ruff check src/py
	@$(UV) run --no-sync ruff format --check src/py
	@if command -v $(GO) >/dev/null 2>&1; then (cd src/go/launcher && $(GO) vet ./...); else echo "go not installed; skipping go vet"; fi

.PHONY: format
format: ## Auto-format Python and Go sources
	@$(UV) run --no-sync ruff check --fix src/py
	@$(UV) run --no-sync ruff format src/py
	@if command -v $(GO) >/dev/null 2>&1; then (cd src/go/launcher && $(GO) fmt ./...); fi

.PHONY: typecheck
typecheck: ## Run strict mypy typechecking
	@$(UV) run --no-sync mypy src/py/vacpack

.PHONY: test
test: ## Run Python and Go test suites
	@$(UV) run --no-sync pytest -q
	@if command -v $(GO) >/dev/null 2>&1; then (cd src/go/launcher && $(GO) test -v ./...); else echo "go not installed; skipping go test"; fi

.PHONY: test-py
test-py: ## Run Python test suite only
	@$(UV) run --no-sync pytest -q

.PHONY: test-go
test-go: ## Run Go launcher test suite only
	@cd src/go/launcher && $(GO) test -v ./...

.PHONY: build-stubs
build-stubs: ## Cross-compile static Go launcher stubs into src/py/vacpack/_stubs
	@mkdir -p "$(STUB_OUT_DIR)"
	for pair in $(TARGETS); do
		os="$${pair%/*}"
		arch="$${pair#*/}"
		out="$(CURDIR)/$(STUB_OUT_DIR)/vacpack-stub-$${os}-$${arch}"
		echo "Building $${out}"
		(cd src/go/launcher && CGO_ENABLED=0 GOOS="$${os}" GOARCH="$${arch}" $(GO) build -trimpath -ldflags="-s -w" -o "$${out}" .)
	done

.PHONY: build-wheel
build-wheel: ## Build Python wheel and sdist into dist/
	@rm -f $(DIST_DIR)/vacpack-*.whl $(DIST_DIR)/vacpack-*.tar.gz
	@$(UV) build

.PHONY: check
check: lint typecheck test ## Run lint, typecheck, and test suites

.PHONY: clean
clean: ## Remove build artifacts and caches
	@rm -rf $(DIST_DIR) build $(STUB_OUT_DIR) .pytest_cache .ruff_cache .mypy_cache
