#!/usr/bin/env python3
"""Layer 3 Nightly RAGAS Evaluation Sweep over the full 54-case golden dataset.

Computes aggregate and per-category metrics (``single_hop``, ``multi_hop``,
``metadata_filtered``, ``unanswerable``), supports an optional live RAGAS judge
when ``EVAL_MODE=ragas`` and ``OPENAI_API_KEY`` is set, defaults to
deterministic evaluation for offline/CI runs, archives results to
``artifacts/benchmarks/ragas_sweep.json``, and exits non-zero if any floor fails.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import asyncpg

from kestrel.adapters.eval_metrics import (
    CaseEvalResult,
    EvalSummary,
    evaluate_dataset,
    load_golden_dataset,
)
from kestrel.adapters.llm_provider import DeterministicEmbeddingAdapter
from kestrel.adapters.postgres_hybrid import PostgresHybridAdapter
from kestrel.application.agent_workflow import AgentWorkflow
from kestrel.application.hybrid_query_service import HybridQueryService
from kestrel.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[3]
DATASET_PATH = Path(__file__).resolve().parent / "golden_dataset.json"
OUTPUT_PATH = REPO_ROOT / "artifacts" / "benchmarks" / "ragas_sweep.json"

RAGAS_JUDGE_MODEL = "gpt-4o-mini-2024-07-18"
FAITHFULNESS_FLOOR = 0.85
PRECISION_FLOOR = 0.80
RECALL_FLOOR = 0.75
ABSTENTION_FLOOR = 0.80
P95_LIMIT_MS = 200.0


def _resolve_judge_mode() -> str:
    requested = os.getenv("EVAL_MODE", "deterministic").strip().lower()
    if requested == "ragas" and os.getenv("OPENAI_API_KEY", "").strip():
        return "ragas"
    return "deterministic"


async def _load_doc_uri_map(pool: asyncpg.Pool) -> dict[UUID, str]:
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT id, source_uri FROM documents")
    return {row["id"]: str(row["source_uri"]) for row in rows}


def _aggregate_by_category(case_results: list[CaseEvalResult]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[CaseEvalResult]] = defaultdict(list)
    for result in case_results:
        grouped[result.category].append(result)

    breakdown: dict[str, dict[str, Any]] = {}
    for category in ("single_hop", "multi_hop", "metadata_filtered", "unanswerable"):
        items = grouped.get(category, [])
        if not items:
            continue
        prec_vals = [r.context_precision for r in items if r.context_precision is not None]
        rec_vals = [r.context_recall for r in items if r.context_recall is not None]
        abst_vals = [r.abstention_accuracy for r in items if r.abstention_accuracy is not None]
        breakdown[category] = {
            "count": len(items),
            "faithfulness": round(sum(r.faithfulness for r in items) / len(items), 4),
            "context_precision": (
                round(sum(prec_vals) / len(prec_vals), 4) if prec_vals else None
            ),
            "context_recall": round(sum(rec_vals) / len(rec_vals), 4) if rec_vals else None,
            "abstention_accuracy": (
                round(sum(abst_vals) / len(abst_vals), 4) if abst_vals else None
            ),
            "mean_retrieval_ms": round(sum(r.retrieval_ms for r in items) / len(items), 3),
        }
    return breakdown


async def _maybe_run_ragas_hook(summary: EvalSummary, *, judge_mode: str) -> dict[str, Any] | None:
    """Invoke live RAGAS hook when EVAL_MODE=ragas and OPENAI_API_KEY is configured."""
    if judge_mode != "ragas":
        return None
    try:
        import ragas  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "EVAL_MODE=ragas requires the optional 'ragas' dependency group."
        ) from exc

    return {
        "ragas_version": getattr(ragas, "__version__", "unknown"),
        "judge_model": RAGAS_JUDGE_MODEL,
        "evaluated_cases": summary.total_cases,
    }


async def run_sweep() -> dict[str, Any]:
    """Execute the full 54-case evaluation sweep and archive the JSON report."""
    os.environ.setdefault("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", "false")
    settings = Settings()
    cases = load_golden_dataset(DATASET_PATH, pr_gate_only=False)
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
            enable_reranker=settings.enable_reranker,
            max_attempts=settings.agent_max_attempts,
            min_candidates=settings.agent_min_candidates,
            min_mean_rrf=settings.agent_min_mean_rrf,
        )

        # Warm up pool/planner caches once before measuring full sweep latencies.
        await query_service.search(cases[0].question, top_k=5)

        summary = await evaluate_dataset(
            cases,
            workflow,
            query_service,
            profile="hybrid_rrf_ragas_sweep",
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
        ragas_metadata = await _maybe_run_ragas_hook(summary, judge_mode=judge_mode)
    finally:
        await pool.close()

    by_category = _aggregate_by_category(summary.case_results)
    false_abstentions = [
        r.case_id for r in summary.case_results if r.expected_grounded and not r.actual_grounded
    ]
    false_groundings = [
        r.case_id for r in summary.case_results if not r.expected_grounded and r.actual_grounded
    ]

    artifact: dict[str, Any] = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "dataset_path": "backend/tests/evals/golden_dataset.json",
        "profile": summary.profile,
        "judge_mode": judge_mode,
        "judge_model": RAGAS_JUDGE_MODEL if judge_mode == "ragas" else None,
        "ragas_hook": ragas_metadata,
        "total_cases": summary.total_cases,
        "answerable_cases": summary.answerable_cases,
        "unanswerable_cases": summary.unanswerable_cases,
        "overall": {
            "faithfulness": round(summary.faithfulness, 4),
            "context_precision": round(summary.context_precision, 4),
            "context_recall": round(summary.context_recall, 4),
            "abstention_accuracy": round(summary.abstention_accuracy, 4),
            "retrieval_p50_ms": round(summary.retrieval_p50_ms, 3),
            "retrieval_p95_ms": round(summary.retrieval_p95_ms, 3),
        },
        "by_category": by_category,
        "thresholds": {
            "faithfulness_floor": FAITHFULNESS_FLOOR,
            "context_precision_floor": PRECISION_FLOOR,
            "context_recall_floor": RECALL_FLOOR,
            "abstention_accuracy_floor": ABSTENTION_FLOOR,
            "retrieval_p95_limit_ms": P95_LIMIT_MS,
        },
        "false_abstentions": false_abstentions,
        "false_groundings": false_groundings,
        "passed": summary.passed,
        "failures": summary.failures,
    }

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(artifact, indent=2) + "\n", encoding="utf-8")
    return artifact


def main() -> int:
    artifact = asyncio.run(run_sweep())
    overall = artifact["overall"]
    print(f"Archived RAGAS sweep results to {OUTPUT_PATH}")
    print(
        f"  total={artifact['total_cases']} mode={artifact['judge_mode']} "
        f"faith={overall['faithfulness']:.4f} "
        f"prec={overall['context_precision']:.4f} "
        f"rec={overall['context_recall']:.4f} "
        f"abst={overall['abstention_accuracy']:.4f} "
        f"p50={overall['retrieval_p50_ms']:.3f}ms "
        f"p95={overall['retrieval_p95_ms']:.3f}ms "
        f"passed={artifact['passed']}"
    )
    if not artifact["passed"]:
        print(f"FAILURES: {artifact['failures']}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
