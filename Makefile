.PHONY: up down migrate seed benchmark-pgvector run-api run-mcp verify-m2-trace verify-m4-console ablation eval-gate ragas-sweep redteam docker-build helm-lint terraform-validate kind-verify backend-test backend-lint frontend-check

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

run-api:
	cd backend && uv run uvicorn kestrel.entrypoints.api_main:app --reload --port 8000

run-mcp:
	cd backend && uv run python -m kestrel.entrypoints.mcp_main

verify-m2-trace:
	cd backend && uv run python ../scripts/verify_m2_trace.py

verify-m4-console:
	cd backend && uv run python ../scripts/verify_m4_console.py

ablation:
	cd backend && uv run python ../scripts/run_ablation.py

eval-gate:
	cd backend && uv run pytest tests/evals/test_deepeval_gate.py -v

ragas-sweep:
	cd backend && uv run python tests/evals/run_ragas_sweep.py

redteam:
	cd backend && uv run pytest tests/evals/test_prompt_injection_redteam.py -v

docker-build:
	docker build -t kestrel-backend:local backend/
	docker build -t kestrel-ui:local frontend/

helm-lint:
	helm lint infra/helm/kestrel
	helm lint infra/helm/kestrel -f infra/helm/kestrel/values-kind.yaml
	helm template kestrel infra/helm/kestrel -f infra/helm/kestrel/values-kind.yaml >/dev/null

terraform-validate:
	terraform fmt -check -recursive infra/terraform
	cd infra/terraform/environments/dev && terraform init -backend=false -input=false >/dev/null && terraform validate && rm -rf .terraform .terraform.lock.hcl
	cd infra/terraform/environments/prod && terraform init -backend=false -input=false >/dev/null && terraform validate && rm -rf .terraform .terraform.lock.hcl

kind-verify: docker-build
	@set -euo pipefail; \
	trap 'kind delete cluster --name kestrel-verify >/dev/null 2>&1 || true' EXIT; \
	kind create cluster --name kestrel-verify; \
	kind load docker-image kestrel-backend:local kestrel-ui:local --name kestrel-verify; \
	helm install kestrel ./infra/helm/kestrel -f ./infra/helm/kestrel/values-kind.yaml --namespace kestrel --create-namespace --wait --timeout 240s; \
	helm upgrade kestrel ./infra/helm/kestrel -f ./infra/helm/kestrel/values-kind.yaml --namespace kestrel --set api.env.LOG_LEVEL=INFO --wait --timeout 180s; \
	kubectl -n kestrel get pods,svc,hpa,pdb -o wide

backend-test:
	cd backend && uv run pytest -v

backend-lint:
	cd backend && uv run ruff check . && uv run mypy src

frontend-check:
	cd frontend && npm run lint && npx tsc --noEmit && npm run build
