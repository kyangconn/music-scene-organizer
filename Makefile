.DEFAULT_GOAL := help

BINARY  := mso
CMD_PKG := ./cmd/mso
BIN_DIR := bin
VERSION ?= 0.1.0-dev
VERSION_PKG := github.com/kyangconn/music-scene-organizer/internal/buildinfo
LDFLAGS     := -X $(VERSION_PKG).Version=$(VERSION)

.PHONY: help build test test-race fmt vet lint tidy clean

help: ## Show available targets
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-10s\033[0m %s\n", $$1, $$2}'

build: ## Build the mso binary into bin/
	@mkdir -p $(BIN_DIR)
	go build -trimpath -ldflags "$(LDFLAGS)" -o $(BIN_DIR)/$(BINARY) $(CMD_PKG)

test: ## Run unit tests
	go test ./...

test-race: ## Run unit tests with the race detector
	go test -race ./...

fmt: ## Format all Go sources
	gofmt -w .

vet: ## Run go vet
	go vet ./...

lint: fmt vet ## Format sources, then vet

tidy: ## Tidy go.mod and go.sum
	go mod tidy

clean: ## Remove build artifacts
	rm -rf $(BIN_DIR)
