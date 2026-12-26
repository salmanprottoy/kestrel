.PHONY: up down migrate seed benchmark-pgvector backend-test backend-lint frontend-check

up:
	docker compose -f infra/docker-compose.yml up -d

down:
	docker compose -f infra/docker-compose.yml down

migrate:
	cd backend && uv run alembic upgrade head

seed:
	cd backend && uv run python ../scripts/seed_corpus.py

benchmark-pgvector:
	cd backend && uv run python ../scripts/benchmark_pgvector.py

backend-test:
	cd backend && uv run pytest -v

backend-lint:
	cd backend && uv run ruff check . && uv run mypy src

frontend-check:
	cd frontend && npm run lint && npx tsc --noEmit && npm run build
