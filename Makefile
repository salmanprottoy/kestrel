.PHONY: up down migrate backend-test backend-lint frontend-check

up:
	docker compose -f infra/docker-compose.yml up -d

down:
	docker compose -f infra/docker-compose.yml down

migrate:
	cd backend && uv run alembic upgrade head

backend-test:
	cd backend && uv run pytest -v

backend-lint:
	cd backend && uv run ruff check . && uv run mypy src

frontend-check:
	cd frontend && npm run lint && npx tsc --noEmit && npm run build
