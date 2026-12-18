# Gate uji: lint + unit di Docker; dipakai identik di lokal dan CI.
IMAGE_NAME ?= $(shell basename $(CURDIR))-test
DOCKERFILE ?= Dockerfile.test
DOCKER_RUN  = docker run --rm $(IMAGE_NAME)

.DEFAULT_GOAL := test
.PHONY: build lint unit test clean help

## help: tampilkan daftar target
help:
	@grep -E '^## ' $(MAKEFILE_LIST) | sed -e 's/## //'

## build: bangun image test (deps + tooling + source)
build:
	docker build -f $(DOCKERFILE) -t $(IMAGE_NAME) .

## lint: ruff + actionlint di dalam container
lint: build
	$(DOCKER_RUN) sh -c "ruff check . && ruff format --check . && actionlint .github/workflows/*.yml examples/*.yml"

## unit: pytest di dalam container
unit: build
	$(DOCKER_RUN) pytest

## test: gate lengkap = lint + unit
test: lint unit

## clean: hapus image test
clean:
	-docker rmi $(IMAGE_NAME)
