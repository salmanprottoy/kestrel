"""Layer 2 DeepEval PR Gate (25-case curated subset + degradation regression test)."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import asyncpg

from kestrel.adapters.eval_metrics import EvalSummary, evaluate_dataset, load_golden_dataset
from kestrel.adapters.llm_provider import DeterministicEmbeddingAdapter
from kestrel.adapters.postgres_hybrid import PostgresHybridAdapter
from kestrel.application.agent_workflow import AgentWorkflow
from kestrel.application.hybrid_query_service import HybridQueryService
from kestrel.config import Settings
from kestrel.domain.models import Chunk, Document, RetrievedCandidate

DATASET_PATH = Path(__file__).resolve().parent / "golden_dataset.json"
DEEPEVAL_JUDGE_MODEL = "gpt-4o-mini-2024-07-18"

FAITHFULNESS_FLOOR = 0.85
PRECISION_FLOOR = 0.80
RECALL_FLOOR = 0.75
ABSTENTION_FLOOR = 0.80
P95_LIMIT_MS = 200.0


async def _load_doc_uri_map(pool: asyncpg.Pool) -> dict[UUID, str]:
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT id, source_uri FROM documents")
    return {row["id"]: str(row["source_uri"]) for row in rows}


def _resolve_judge_mode() -> str:
    requested = os.getenv("EVAL_MODE", "deterministic").strip().lower()
    if requested == "deepeval" and os.getenv("OPENAI_API_KEY", "").strip():
        return "deepeval"
    return "deterministic"


async def _maybe_run_live_deepeval_judge(
    summary: EvalSummary,
    *,
    judge_mode: str,
) -> None:
    """Optionally evaluate live DeepEval faithfulness when EVAL_MODE=deepeval."""
    if judge_mode != "deepeval":
        return

    from deepeval.metrics import FaithfulnessMetric  # type: ignore[import-not-found]
    from deepeval.test_case import LLMTestCase  # type: ignore[import-not-found]

    metric = FaithfulnessMetric(threshold=FAITHFULNESS_FLOOR, model=DEEPEVAL_JUDGE_MODEL)
    sample_cases = [r for r in summary.case_results if r.expected_grounded][:5]
    for case in sample_cases:
        test_case = LLMTestCase(
            input=case.case_id,
            actual_output=f"grounded={case.actual_grounded} citations={case.citation_count}",
            retrieval_context=case.retrieved_uris,
        )
        metric.measure(test_case)


async def test_deepeval_pr_gate_25_cases() -> None:
    """Enforce Layer 2 PR quality and latency floors on the 25-case curated subset."""
    settings = Settings()
    cases = load_golden_dataset(DATASET_PATH, pr_gate_only=True)
    assert len(cases) == 25, f"Expected exactly 25 PR-gate golden cases, got {len(cases)}."

    judge_mode = _resolve_judge_mode()

    pool = await asyncpg.create_pool(dsn=settings.asyncpg_dsn, min_size=1, max_size=4)
    try:
        doc_uri_map = await _load_doc_uri_map(pool)
        vector_store = PostgresHybridAdapter(pool=pool, embedding_dim=settings.embedding_dim)
        llm = DeterministicEmbeddingAdapter(embedding_dim=settings.embedding_dim)
        query_service = HybridQueryService(
            llm=llm,
            vector_store=vector_store,
            default_alpha=settings.rrf_alpha_default,
            default_ef_search=settings.ef_search_default,
        )
        workflow = AgentWorkflow(
            query_service=query_service,
            llm=llm,
            enable_reranker=False,
            max_attempts=settings.agent_max_attempts,
            min_candidates=settings.agent_min_candidates,
            min_mean_rrf=settings.agent_min_mean_rrf,
        )

        summary = await evaluate_dataset(
            cases,
            workflow,
            query_service,
            profile="hybrid_rrf_pr_gate",
            top_k=5,
            alpha=settings.rrf_alpha_default,
            ef_search=settings.ef_search_default,
            faithfulness_floor=FAITHFULNESS_FLOOR,
            precision_floor=PRECISION_FLOOR,
            recall_floor=RECALL_FLOOR,
            abstention_floor=ABSTENTION_FLOOR,
            p95_limit_ms=P95_LIMIT_MS,
            judge_mode=judge_mode,
            doc_uri_map=doc_uri_map,
        )
        await _maybe_run_live_deepeval_judge(summary, judge_mode=judge_mode)
    finally:
        await pool.close()

    assert summary.total_cases == 25
    assert summary.faithfulness >= FAITHFULNESS_FLOOR, summary.failures
    assert summary.context_precision >= PRECISION_FLOOR, summary.failures
    assert summary.context_recall >= RECALL_FLOOR, summary.failures
    assert summary.abstention_accuracy >= ABSTENTION_FLOOR, summary.failures
    assert summary.retrieval_p95_ms < P95_LIMIT_MS, summary.failures
    assert summary.passed is True, f"PR gate failed: {summary.failures}"


class _DegradedVectorStore:
    """Simulated broken 1-word chunk retriever that returns irrelevant snippets."""

    def __init__(self) -> None:
        self._doc_id = uuid4()

    async def get_document_by_uri(self, source_uri: str) -> Document | None:
        del source_uri
        return None

    async def upsert_document(
        self,
        document: Document,
        chunks: Sequence[tuple[Chunk, Sequence[float]]],
    ) -> Document:
        del chunks
        return document

    async def delete_document(self, source_uri: str) -> bool:
        del source_uri
        return False

    async def get_document_chunks(self, document_id: UUID) -> list[Chunk]:
        del document_id
        return []

    async def hybrid_search(
        self,
        query: str,
        embedding: Sequence[float],
        *,
        top_k: int = 20,
        candidate_k: int = 40,
        alpha: float = 0.5,
        ef_search: int = 100,
        metadata_filter: dict[str, Any] | None = None,
    ) -> list[RetrievedCandidate]:
        del query, embedding, candidate_k, alpha, ef_search, metadata_filter
        # Emulate destructive 1-word chunking yielding irrelevant off-topic fragments.
        return [
            RetrievedCandidate(
                chunk_id=idx + 1,
                document_id=self._doc_id,
                content="the",
                metadata={"source_uri": f"seed://broken/chunk-{idx}.md"},
                rrf_score=0.015,
            )
            for idx in range(min(top_k, 2))
        ]


async def test_intentional_chunk_degradation_fails_gate() -> None:
    """Prove the evaluation gate catches severe chunking/retrieval regressions."""
    all_cases = load_golden_dataset(DATASET_PATH, pr_gate_only=True)
    answerable_sample = [case for case in all_cases if case.expected_grounded][:5]

    llm = DeterministicEmbeddingAdapter()
    degraded_store = _DegradedVectorStore()
    query_service = HybridQueryService(llm=llm, vector_store=degraded_store)
    workflow = AgentWorkflow(
        query_service=query_service,
        llm=llm,
        enable_reranker=False,
    )

    summary = await evaluate_dataset(
        answerable_sample,
        workflow,
        query_service,
        profile="degraded_one_word_chunks",
        top_k=5,
        faithfulness_floor=FAITHFULNESS_FLOOR,
        precision_floor=PRECISION_FLOOR,
        recall_floor=RECALL_FLOOR,
        abstention_floor=ABSTENTION_FLOOR,
        p95_limit_ms=P95_LIMIT_MS,
        judge_mode="deterministic",
    )

    assert summary.passed is False
    joined_failures = "\n".join(summary.failures)
    assert "faithfulness" in joined_failures
    assert "context_precision" in joined_failures
    assert "context_recall" in joined_failures
