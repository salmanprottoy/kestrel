# ADR-0003: Earned Cross-Encoder Reranking

**Status:** accepted

## Context

Cross-encoders (`cross-encoder/ms-marco-MiniLM-L-6-v2`) can improve precision on ambiguous corpora, but add CPU inference latency per query (exact latency pending live neural measurement) and require shipping heavier ML dependencies (`sentence-transformers`).

## Considered Options

1. Run a cross-encoder unconditionally on every retrieval query.
2. Gate reranking behind `ENABLE_RERANKER=false`, enabling it only when baseline golden-set `context_precision < 0.75` and a reproducible ablation proves `> 10%` precision gain within the `< 200ms` p95 retrieval SLO.

## Decision

Keep `ENABLE_RERANKER=false` by default (`NoOpReranker`), with `CrossEncoderReranker` implemented lazily in `backend/src/kestrel/adapters/reranker.py` behind reproducible ablation benchmarks (`scripts/run_ablation.py`).

## Measured Evidence

Archived in [`artifacts/benchmarks/ablation.json`](../../artifacts/benchmarks/ablation.json) (`54` golden cases, PostgreSQL `17.12`, deterministic embeddings):

- **Baseline `hybrid_rrf_default`:** `context_precision=0.9952`, `faithfulness=0.8833`, `context_recall=0.9886`, `abstention_accuracy=1.0000`, `p95=2.831 ms`.
- **Reranked `hybrid_rrf_rerank` (`lexical_cross_scorer`, deterministic offline scorer — not a neural cross-encoder):** `context_precision=0.9921` (`-0.31%` vs baseline, required `> +10.0%`), `p95=3.927 ms`.
- **Verdict:** `enable_reranker_recommended=false` — baseline already exceeds the `0.75` trigger threshold and the offline reranker did not improve precision.

## Consequences

- **Gained:** Leaner container images, lower latency, and no wasted CPU on corpora where hybrid HNSW + PostgreSQL full-text (`ts_rank_cd`) RRF already clears precision targets.
- **Given up:** Enabling neural reranking on a harder real-world corpus requires installing optional `sentence-transformers` and extending `scripts/run_ablation.py` (which currently hardcodes deterministic embeddings and `lexical_cross_scorer`) to run a live neural ablation.
