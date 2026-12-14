PYTHON ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)
CLI := $(PYTHON) -m lngglobe
OFFLINE ?= 0
FLAGS := $(if $(filter 1,$(OFFLINE)),--offline,)

.PHONY: all install fetch process routes model scenarios test site serve snapshot clean

all: fetch process routes model scenarios test site

install:
	python3 -m venv .venv
	.venv/bin/pip install -r requirements.txt

fetch:
	$(CLI) fetch $(FLAGS)

process:
	$(CLI) process

routes:
	$(CLI) routes

model:
	$(CLI) model

scenarios:
	$(CLI) scenarios

test:
	$(PYTHON) -m pytest -q

site:
	$(CLI) site

PORT ?= 8000

serve:
	$(PYTHON) -m http.server $(PORT) --directory site

snapshot:
	$(CLI) snapshot

clean:
	rm -rf data/processed site/data
