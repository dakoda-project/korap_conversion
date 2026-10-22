SHELL := /bin/bash

# DAKODA corpus: XMI folder, zip archive, or public DAKODA corpus name (e.g. MERL-L2)
CORPUS ?= corpora/MERL-L2_xmi
# Base name of the generated files: build/<NAME>.zip, build/<NAME>.<foundry>.zip, build/<NAME>.krill.tar
NAME ?= $(shell basename '$(CORPUS)' .zip | sed -E 's/_xmi$$//' | tr '[:upper:]' '[:lower:]')

BUILD_DIR ?= build
TARGET_DIR ?= target
INDEX_DIR := $(abspath $(TARGET_DIR))/index
KORAP_PORT ?= 64543
# Kalamar templates describing the corpus (see KorAP-Docker's custom/README.md)
KALAMAR_TEMPLATES ?= $(BUILD_DIR)/custom

PYTHON_FOR_VENV ?= python3.12
VENV ?= .venv
PYTHON := $(VENV)/bin/python
VENV_STAMP := $(VENV)/.installed

# korapxmltool needs Java 21+; set JAVA_HOME if the default java is older
ifdef JAVA_HOME
export PATH := $(JAVA_HOME)/bin:$(PATH)
endif
JAVA ?= java
KORAPXMLTOOL ?= bin/korapxmltool
KRILL_INDEXER ?= lib/Krill-Indexer.jar

COMPOSE_FILE := $(BUILD_DIR)/compose.yaml
COMPOSE = INDEX='$(INDEX_DIR)' KALAMAR_TEMPLATES='$(abspath $(KALAMAR_TEMPLATES))' COMPOSE_PROFILES=open \
	docker compose -p korap-dakoda -f $(COMPOSE_FILE)

BASE_ZIP := $(BUILD_DIR)/$(NAME).zip
KRILL_TAR := $(BUILD_DIR)/$(NAME).krill.tar
CORPUS_FILES := $(wildcard $(CORPUS) $(CORPUS)/*.xmi)

.DELETE_ON_ERROR:
.PHONY: all setup test convert krill index serve stop smoke check-java clean

all: index

setup: $(VENV_STAMP) $(KORAPXMLTOOL) $(KRILL_INDEXER)

$(VENV_STAMP): pyproject.toml
	[ -x $(PYTHON) ] || $(PYTHON_FOR_VENV) -m venv $(VENV)
	$(PYTHON) -m pip install -q -e '.[dev]'
	touch $@

$(KORAPXMLTOOL):
	mkdir -p $(dir $@)
	curl -sfL -o $@ https://github.com/korap/korapxmltool/releases/latest/download/korapxmltool
	chmod +x $@

$(KRILL_INDEXER):
	mkdir -p $(dir $@)
	curl -sfL -o $@ https://github.com/korap/Krill/releases/latest/download/Krill-Indexer.jar

check-java:
	@v=$$($(JAVA) -version 2>&1 | sed -nE 's/.*version "([0-9]+).*/\1/p' | head -1); \
	if [ -z "$$v" ] || [ "$$v" -lt 21 ]; then \
		echo "Error: Java 21+ required (found: $${v:-none}). Set JAVA_HOME, e.g. make JAVA_HOME=/opt/homebrew/opt/openjdk@23"; \
		exit 1; \
	fi

test: $(VENV_STAMP)
	$(PYTHON) -m pytest -q

# --- XMI -> KorAP-XML ---------------------------------------------------------
convert: $(BASE_ZIP)

$(BASE_ZIP): $(CORPUS_FILES) $(wildcard dakoda2korap/*.py) | $(VENV_STAMP)
	$(PYTHON) -m dakoda2korap '$(CORPUS)' -o $(BUILD_DIR) -n $(NAME)

# --- KorAP-XML -> Krill JSON --------------------------------------------------
krill: $(KRILL_TAR)

$(KRILL_TAR): $(BASE_ZIP) | $(KORAPXMLTOOL) check-java
	$(KORAPXMLTOOL) --non-word-tokens -f -t krill -D $(BUILD_DIR) $(BUILD_DIR)/$(NAME).zip $(BUILD_DIR)/$(NAME).*.zip

# --- Krill JSON -> Lucene index -----------------------------------------------
# Indexes every corpus converted into $(BUILD_DIR). The index directory is emptied
# rather than deleted, so a running KorAP container keeps its mount; it is then
# restarted to pick up the new index.
index: $(INDEX_DIR)

$(INDEX_DIR): $(KRILL_TAR) $(wildcard $(BUILD_DIR)/*.krill.tar) | $(KRILL_INDEXER) check-java
	mkdir -p $@ && find $@ -mindepth 1 -delete
	touch lib/krill.cfg
	@# shell glob, not $$(wildcard): make's directory cache predates the tar just built
	$(JAVA) -jar $(KRILL_INDEXER) -c lib/krill.cfg -i "$$(ls $(BUILD_DIR)/*.krill.tar | paste -sd ';' -)" -o $@
	-@[ -f $(COMPOSE_FILE) ] && $(COMPOSE) restart kustvakt >/dev/null 2>&1 && echo "Restarted KorAP backend"
	touch $@

# --- KorAP (Kalamar + Kustvakt) -----------------------------------------------
$(COMPOSE_FILE):
	mkdir -p $(dir $@)
	curl -sfL https://raw.githubusercontent.com/KorAP/KorAP-Docker/master/compose.yaml \
		| sed 's/64543:64543/$(KORAP_PORT):64543/g' > $@

serve: $(INDEX_DIR) $(COMPOSE_FILE)
	mkdir -p $(KALAMAR_TEMPLATES)
	$(COMPOSE) up -d
	@echo "KorAP: http://localhost:$(KORAP_PORT)  API: http://localhost:$(KORAP_PORT)/api/v1.0/search"

stop:
	-[ -f $(COMPOSE_FILE) ] && $(COMPOSE) down

smoke: | $(VENV_STAMP)
	$(PYTHON) scripts/smoke.py --port $(KORAP_PORT)

clean:
	-[ -f $(COMPOSE_FILE) ] && $(COMPOSE) down
	rm -rf $(BUILD_DIR) $(TARGET_DIR)
