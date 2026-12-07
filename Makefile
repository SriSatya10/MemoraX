PYTHON ?= python

.PHONY: demo test eval build

demo:
	docker compose -f docker-compose.demo.yml up --build

test:
	REPOSITORY_BACKEND=in_memory $(PYTHON) -m pytest -q -m "not postgres and not gemini"

eval:
	REPOSITORY_BACKEND=in_memory $(PYTHON) eval/run_eval.py

build:
	cd frontend && npm run build
