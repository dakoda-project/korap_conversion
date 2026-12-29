SHELL := /bin/bash

# DAKODA corpus: XMI folder, zip archive, or public DAKODA corpus name (e.g. MERL-L2)
CORPUS ?= corpora/MERL-L2_xmi
# Base name of the generated files: build/<NAME>-<view>.zip, build/<NAME>-<view>.<foundry>.zip,
# build/<NAME>-<view>.krill.tar
NAME ?= $(shell basename '$(CORPUS)' .zip | sed -E 's/_xmi$$//' | tr '[:upper:]' '[:lower:]')
# Each view becomes a KorAP corpus of its own (<CORPUS>-learner, <CORPUS>-TH)
VIEWS := learner th

# For krill-all: the corpora to build (default: all public DAKODA corpora known to dakoda-core)
# and an optional local copy of the DAKODA repository (a folder with open/<CORPUS>/<CORPUS>_xmi.zip);
# without it, corpora are downloaded from dakoda.org.
CORPORA ?= $(shell $(PYTHON) -c 'from dakoda.corpus import DakodaPublicCorpusName as C; print(*(c.value for c in C))')
DAKODA_REPO ?=
corpus_source = $(if $(DAKODA_REPO),$(DAKODA_REPO)/open/$(1)/$(1)_xmi.zip,$(1))

BUILD_DIR ?= build
TARGET_DIR ?= target
INDEX_DIR := $(abspath $(TARGET_DIR))/index
KORAP_PORT ?= 64543
# Port of the simple search UI (make ui)
UI_PORT ?= 8765
# Local Ollama model that translates natural language into CQP in the UI
NL_MODEL ?= qwen3:8b
# Kalamar templates describing the corpus (see KorAP-Docker's custom/README.md)
KALAMAR_TEMPLATES ?= $(BUILD_DIR)/custom

# newest Python that dakoda-core supports (0.2.0: < 3.14), else python3
PYTHON_FOR_VENV ?= $(firstword $(foreach p,python3.13 python3.12 python3.11 python3.10 python3,$(if $(shell command -v $(p)),$(p))))
VENV ?= .venv
PYTHON := $(VENV)/bin/python
# the UI only needs the standard library
PYTHON_FOR_UI := $(if $(wildcard $(PYTHON)),$(PYTHON),python3)
VENV_STAMP := $(VENV)/.installed

# korapxmltool needs Java 21+; set JAVA_HOME if the default java is older
ifdef JAVA_HOME
export PATH := $(JAVA_HOME)/bin:$(PATH)
endif
JAVA ?= java
KORAPXMLTOOL ?= bin/korapxmltool
KRILL_INDEXER ?= lib/Krill-Indexer.jar

COMPOSE_FILE := $(BUILD_DIR)/compose.yaml
# Kustvakt configuration with dakoda as default foundry, so queries need no dakoda/ prefix
KUSTVAKT_CONF := $(abspath lib/kustvakt-lite.conf)
COMPOSE = INDEX='$(INDEX_DIR)' KALAMAR_TEMPLATES='$(abspath $(KALAMAR_TEMPLATES))' KUSTVAKT_CONF='$(KUSTVAKT_CONF)' \
	COMPOSE_PROFILES=open docker compose -p korap-dakoda -f $(COMPOSE_FILE) -f lib/compose.dakoda.yaml

CONVERT_STAMP := $(BUILD_DIR)/$(NAME).converted
KRILL_TARS := $(foreach v,$(VIEWS),$(BUILD_DIR)/$(NAME)-$(v).krill.tar)
CORPUS_FILES := $(wildcard $(CORPUS) $(CORPUS)/*.xmi)

.DELETE_ON_ERROR:
.PHONY: all setup test convert krill krill-all index serve stop smoke ui check-java clean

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
# One run writes the zips of all views; the stamp stands for all of them.
convert: $(CONVERT_STAMP)

$(CONVERT_STAMP): $(CORPUS_FILES) $(wildcard dakoda2korap/*.py) | $(VENV_STAMP)
	$(PYTHON) -m dakoda2korap '$(CORPUS)' -o $(BUILD_DIR) -n $(NAME)
	touch $@

# --- KorAP-XML -> Krill JSON --------------------------------------------------
# A view without any converted document (e.g. no target hypothesis in the corpus)
# gets an empty tar, which the index step skips.
krill: $(KRILL_TARS)

$(KRILL_TARS): $(BUILD_DIR)/%.krill.tar: $(CONVERT_STAMP) | $(KORAPXMLTOOL) check-java
	@if [ -f $(BUILD_DIR)/$*.zip ]; then \
		echo "$(KORAPXMLTOOL) --non-word-tokens -f -t krill -D $(BUILD_DIR) $(BUILD_DIR)/$*.zip $(BUILD_DIR)/$*.*.zip"; \
		$(KORAPXMLTOOL) --non-word-tokens -f -t krill -D $(BUILD_DIR) $(BUILD_DIR)/$*.zip $(BUILD_DIR)/$*.*.zip; \
	else \
		echo "$*: no documents converted, skipped"; : > $@; \
	fi

# Convert all public DAKODA corpora (or those in CORPORA) into $(BUILD_DIR)
krill-all: | $(VENV_STAMP)
	@for c in $(CORPORA); do \
		echo "=== $$c"; \
		$(MAKE) --no-print-directory krill CORPUS="$(call corpus_source,$${c})" || exit 1; \
	done

# --- Krill JSON -> Lucene index -----------------------------------------------
# Indexes every corpus converted into $(BUILD_DIR). The index directory is emptied
# rather than deleted, so a running KorAP container keeps its mount; it is then
# restarted to pick up the new index.
index: $(INDEX_DIR)

$(INDEX_DIR): $(KRILL_TARS) $(wildcard $(BUILD_DIR)/*.krill.tar) | $(KRILL_INDEXER) check-java
	mkdir -p $@ && find $@ -mindepth 1 -delete
	touch lib/krill.cfg
	@# find, not $$(wildcard): make's directory cache predates the tars just built; empty tars are skipped views
	$(JAVA) -jar $(KRILL_INDEXER) -c lib/krill.cfg -i "$$(find $(BUILD_DIR) -maxdepth 1 -name '*.krill.tar' -size +0 | sort | paste -sd ';' -)" -o $@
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

# Simple search UI (corpus dropdown + CQP) on top of the running KorAP instance
ui:
	$(PYTHON_FOR_UI) scripts/ui.py --port $(UI_PORT) --korap http://localhost:$(KORAP_PORT) --build-dir $(BUILD_DIR) --model $(NL_MODEL)

clean:
	-[ -f $(COMPOSE_FILE) ] && $(COMPOSE) down
	rm -rf $(BUILD_DIR) $(TARGET_DIR)
