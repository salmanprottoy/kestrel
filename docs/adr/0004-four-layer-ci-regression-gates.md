# ADR-0004: 4-Layer CI Regression Gates

**Status:** accepted

## Context

Running full LLM-as-a-judge evaluation sweeps on every push makes contributor PRs slow, expensive, and flaky when upstream model aliases drift.

## Considered Options

1. Execute full RAGAS synthetic and golden-set sweeps synchronously on every commit.
2. Partition CI into four layers with pinned judge versions and deterministic offline fallbacks for forks.

## Decision

Enforce four CI layers across [`.github/workflows/pr-gate.yml`](../../.github/workflows/pr-gate.yml) and [`.github/workflows/nightly-eval-redteam.yml`](../../.github/workflows/nightly-eval-redteam.yml):

1. **Layer 1 (`layer1-unit-and-lint`, every PR/push):** `ruff` (backend + `scripts/`), `mypy --strict`, `pytest tests/unit` (including hexagonal domain import boundary check), and Next.js 15 `eslint`, `tsc --noEmit`, and `next build`.
2. **Layer 2 (`layer2-pgvector-and-eval-gate`, every PR/push):** Ephemeral `pgvector/pgvector:pg17` service container -> Alembic `upgrade head -> downgrade base -> upgrade head` -> `seed_corpus.py` -> `pytest tests/integration` -> 25-case curated PR eval gate (`test_deepeval_gate.py`, including intentional chunk-degradation regression test) and prompt-injection red-team suite (`test_prompt_injection_redteam.py`).
3. **Layer 3 (`layer3-ragas-and-redteam`, nightly/manual):** Full 54-case sweep (`run_ragas_sweep.py`) and red-team suite archiving `artifacts/benchmarks/ragas_sweep.json`.
4. **Layer 4 (`layer4-infra-and-security`, every PR/push):** `terraform fmt -check` + `terraform validate` (`dev`/`prod`), `helm lint` + `kubeconform -strict`, Docker builds, and Trivy `CRITICAL,HIGH` scans (`ignore-unfixed: true`).

## Consequences

- **Gained:** Fast, predictable PR feedback, fork-safe deterministic CI with optional pinned live judge (`gpt-4o-mini-2024-07-18`), and verified security/infra checks on every merge (already caught real CVEs in `postcss` on PR #4).
- **Given up:** Full 54-case sweeps run nightly or on manual dispatch rather than blocking every push.
