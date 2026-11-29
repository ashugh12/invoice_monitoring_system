# Convenience targets. Every target is a thin wrapper around a documented command.
.PHONY: help env env-mock up down clean ps logs demo verify test lint samples reindex

help:            ## list targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

env:             ## create env/*.env with generated secrets (Bedrock mode)
	./scripts/bootstrap_env.sh bedrock

env-mock:        ## create env/*.env for offline mode (no AWS needed)
	./scripts/bootstrap_env.sh mock

up:              ## build and start all six services
	docker compose up --build -d

down:            ## stop the stack, keep data volumes
	docker compose down

clean:           ## stop the stack and DELETE all data volumes
	docker compose down -v

ps:              ## service status and health
	docker compose ps

logs:            ## follow logs (make logs s=agent)
	docker compose logs -f $(s)

demo:            ## drop the sample invoices into the incoming folder
	cp data/samples/* data/incoming/

verify:          ## run the six verification checks
	./scripts/verify_stack.sh all

test:            ## unit tests for every service
	cd services/mock-erp && python -m pytest
	cd services/agent && python -m pytest
	cd services/streamlit-ui && python -m pytest

lint:            ## ruff over all Python code
	ruff check .

samples:         ## regenerate the sample invoices
	python scripts/generate_sample_invoices.py

reindex:         ## rebuild the vector index from PostgreSQL
	curl -s -X POST localhost:8000/rag/reindex -H "X-API-Key: $$(grep ^AGENT_API_TOKEN= env/agent.env | cut -d= -f2-)"
