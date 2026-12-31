# The two targets app-ci.yml's `generated` job runs. Each imports the fixture's package, so it needs Poetry's environment.
PYTHON ?= poetry run python

.PHONY: feature-map-check api-contract-check

feature-map-check:
	$(PYTHON) tools/generated.py feature-map --check

api-contract-check:
	$(PYTHON) tools/generated.py api-contract --check
