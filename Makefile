IMAGE := yubi-bond-engine

.PHONY: run build test local

run: build            ## one command: build image + run tests + engine
	docker run --rm $(IMAGE)

build:
	docker build -t $(IMAGE) .

test:                 ## run tests locally without Docker
	python -m pytest

local:
	sh scripts/run_all.sh
