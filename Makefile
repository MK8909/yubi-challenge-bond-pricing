IMAGE := yubi-bond-engine

.PHONY: run build test local data

run: build            ## ONE COMMAND: build image, run tests + engine, results land in ./output
	docker run --rm -v "$(CURDIR)/output:/app/output" $(IMAGE)

build:
	docker build -t $(IMAGE) .

test:                 ## tests only, no Docker
	python -m pytest

local:                ## full pipeline without Docker
	sh scripts/run_all.sh

data:                 ## regenerate sample data (change SEED/N for out-of-sample stress runs)
	python scripts/generate_sample_data.py --n $(or $(N),1000) --seed $(or $(SEED),7) --out data
