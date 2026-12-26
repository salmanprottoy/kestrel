"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Badge } from "@/components/Badge";
import {
  ApiRequestError,
  fetchEvalSummary,
  type AblationProfile,
  type EvalsSummaryResponse,
} from "@/lib/api";
import { API_URL } from "@/lib/config";

function fmtMetric(value: number | null | undefined, digits = 4): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return value.toFixed(digits);
}

function fmtMs(value: number | null | undefined, digits = 3): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return `${value.toFixed(digits)} ms`;
}

function fmtPct(value: number | null | undefined, digits = 2): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return `${value.toFixed(digits)}%`;
}

function formatCategoryName(key: string): string {
  return key.replace(/_/g, " ");
}

function DeltaPill({
  delta,
  higherIsBetter = true,
  unit = "",
  digits = 4,
}: {
  delta: number | null;
  higherIsBetter?: boolean;
  unit?: string;
  digits?: number;
}) {
  if (delta === null || !Number.isFinite(delta)) {
    return <span className="font-mono text-[11px] text-[var(--ink-subtle)]">—</span>;
  }
  const eps = Math.pow(10, -(digits + 1));
  if (Math.abs(delta) < eps) {
    return (
      <span className="inline-flex rounded-full border border-[var(--border)] bg-[var(--canvas)] px-2 py-0.5 font-mono text-[10.5px] text-[var(--ink-muted)] tabular-nums">
        0.{"".padEnd(digits, "0")}
        {unit}
      </span>
    );
  }
  const improved = higherIsBetter ? delta > 0 : delta < 0;
  const sign = delta > 0 ? "+" : "";
  return (
    <span
      className={`inline-flex rounded-full border px-2 py-0.5 font-mono text-[10.5px] font-medium tabular-nums ${
        improved
          ? "border-[var(--pastel-green-border)] bg-[var(--pastel-green-bg)] text-[var(--pastel-green-ink)]"
          : "border-[var(--pastel-red-border)] bg-[var(--pastel-red-bg)] text-[var(--pastel-red-ink)]"
      }`}
    >
      {sign}
      {delta.toFixed(digits)}
      {unit}
    </span>
  );
}

interface DiffMetricRow {
  label: string;
  baseline: number;
  candidate: number;
  higherIsBetter: boolean;
  unit?: string;
  digits?: number;
}

export function EvalDiffConsole() {
  const [summary, setSummary] = useState<EvalsSummaryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; offline: boolean } | null>(
    null,
  );
  const [baselineKey, setBaselineKey] = useState<string>("dense_only");
  const [candidateKey, setCandidateKey] = useState<string>("hybrid_rrf_default");

  const loadSummary = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchEvalSummary();
      setSummary(data);

      const profileNames = data.ablation ? Object.keys(data.ablation.profiles) : [];
      if (profileNames.length > 0) {
        setBaselineKey((prev) =>
          profileNames.includes(prev)
            ? prev
            : profileNames.includes("dense_only")
              ? "dense_only"
              : profileNames[0],
        );
        setCandidateKey((prev) =>
          profileNames.includes(prev)
            ? prev
            : profileNames.includes("hybrid_rrf_default")
              ? "hybrid_rrf_default"
              : profileNames[Math.min(1, profileNames.length - 1)],
        );
      }
    } catch (err) {
      if (err instanceof ApiRequestError) {
        setError({ message: err.message, offline: err.offline });
      } else {
        setError({
          message:
            err instanceof Error
              ? err.message
              : "Failed to load evaluation summary.",
          offline: false,
        });
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSummary();
  }, [loadSummary]);

  const ablation = summary?.ablation ?? null;
  const ragas = summary?.ragas_sweep ?? null;
  const pgvectorPlan = summary?.pgvector_plan ?? null;

  const profileKeys = useMemo(
    () => (ablation ? Object.keys(ablation.profiles) : []),
    [ablation],
  );

  const baselineProfile: AblationProfile | null =
    ablation?.profiles[baselineKey] ?? null;
  const candidateProfile: AblationProfile | null =
    ablation?.profiles[candidateKey] ?? null;

  const sloCards = useMemo(() => {
    const source = ragas?.overall ?? ablation?.profiles.hybrid_rrf_default ?? null;
    const thresholds = ragas?.thresholds ?? ablation?.thresholds ?? null;
    if (!source || !thresholds) return [];

    return [
      {
        label: "Faithfulness",
        target: `>= ${thresholds.faithfulness_floor.toFixed(2)}`,
        value: fmtMetric(source.faithfulness),
        passed: source.faithfulness >= thresholds.faithfulness_floor,
      },
      {
        label: "Context Precision",
        target: `>= ${thresholds.context_precision_floor.toFixed(2)}`,
        value: fmtMetric(source.context_precision),
        passed: source.context_precision >= thresholds.context_precision_floor,
      },
      {
        label: "Context Recall",
        target: `>= ${thresholds.context_recall_floor.toFixed(2)}`,
        value: fmtMetric(source.context_recall),
        passed: source.context_recall >= thresholds.context_recall_floor,
      },
      {
        label: "Abstention",
        target: `>= ${thresholds.abstention_accuracy_floor.toFixed(2)}`,
        value: fmtMetric(source.abstention_accuracy),
        passed: source.abstention_accuracy >= thresholds.abstention_accuracy_floor,
      },
      {
        label: "Retrieval p95",
        target: `< ${thresholds.retrieval_p95_limit_ms.toFixed(0)} ms`,
        value: fmtMs(source.retrieval_p95_ms),
        passed: source.retrieval_p95_ms < thresholds.retrieval_p95_limit_ms,
      },
    ];
  }, [ragas, ablation]);

  const diffRows: DiffMetricRow[] = useMemo(() => {
    if (!baselineProfile || !candidateProfile) return [];
    return [
      {
        label: "Faithfulness",
        baseline: baselineProfile.faithfulness,
        candidate: candidateProfile.faithfulness,
        higherIsBetter: true,
        digits: 4,
      },
      {
        label: "Context Precision",
        baseline: baselineProfile.context_precision,
        candidate: candidateProfile.context_precision,
        higherIsBetter: true,
        digits: 4,
      },
      {
        label: "Context Recall",
        baseline: baselineProfile.context_recall,
        candidate: candidateProfile.context_recall,
        higherIsBetter: true,
        digits: 4,
      },
      {
        label: "Abstention Accuracy",
        baseline: baselineProfile.abstention_accuracy,
        candidate: candidateProfile.abstention_accuracy,
        higherIsBetter: true,
        digits: 4,
      },
      {
        label: "Retrieval p50",
        baseline: baselineProfile.retrieval_p50_ms,
        candidate: candidateProfile.retrieval_p50_ms,
        higherIsBetter: false,
        unit: " ms",
        digits: 3,
      },
      {
        label: "Retrieval p95",
        baseline: baselineProfile.retrieval_p95_ms,
        candidate: candidateProfile.retrieval_p95_ms,
        higherIsBetter: false,
        unit: " ms",
        digits: 3,
      },
    ];
  }, [baselineProfile, candidateProfile]);

  return (
    <div className="space-y-8">
      {/* Header action strip */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-5 py-3.5">
        <div className="flex flex-wrap items-center gap-2.5 text-[12px] text-[var(--ink-muted)]">
          <span className="font-mono text-[11px]">GET /v1/evals/summary</span>
          {ablation ? (
            <>
              <span>·</span>
              <Badge tone="neutral">judge: {ablation.judge_mode}</Badge>
              <Badge tone="neutral">{ablation.total_cases} golden cases</Badge>
            </>
          ) : null}
        </div>

        <button
          type="button"
          onClick={() => void loadSummary()}
          disabled={loading}
          className="rounded-md border border-[var(--border-strong)] bg-[var(--surface)] px-3 py-1.5 text-[12px] font-medium text-[var(--ink-strong)] transition-colors hover:bg-[var(--canvas)] disabled:opacity-50"
        >
          {loading ? "Refreshing…" : "Refresh"}
        </button>
      </div>

      {/* Loading State */}
      {loading && !summary ? (
        <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-8 text-center">
          <p className="font-mono text-[12.5px] text-[var(--ink-muted)]">
            Loading archived benchmark artifacts from {API_URL}/v1/evals/summary…
          </p>
        </div>
      ) : null}

      {/* Error / Offline State */}
      {error ? (
        <section
          role="alert"
          className="rounded-lg border border-[var(--pastel-red-border)] bg-[var(--pastel-red-bg)] p-5 text-[var(--pastel-red-ink)]"
        >
          <p className="text-[13.5px] font-semibold">
            {error.offline
              ? "Evaluation API Offline — Metrics Withheld"
              : "Failed to Load Evaluation Summary"}
          </p>
          <p className="mt-1 text-[13px]">{error.message}</p>
          <p className="mt-2 font-mono text-[11.5px] opacity-90">
            Kestrel never displays fabricated benchmark numbers when the backend
            is unreachable.
          </p>
        </section>
      ) : null}

      {/* Empty / Unavailable State */}
      {!loading && !error && summary && !summary.available ? (
        <section className="rounded-lg border border-dashed border-[var(--border-strong)] bg-[var(--surface)] p-8 text-center">
          <p className="text-[14px] font-semibold text-[var(--ink-strong)]">
            No archived benchmark artifacts found
          </p>
          <p className="mt-1.5 text-[13px] text-[var(--ink-muted)]">
            Expected JSON outputs under{" "}
            <code className="font-mono text-[12px]">{summary.artifacts_dir}</code>.
            Run the ablation and RAGAS sweep scripts to populate this view.
          </p>
        </section>
      ) : null}

      {/* Live Measured Data */}
      {summary && summary.available ? (
        <>
          {/* SLO Target vs Measured Cards */}
          {sloCards.length > 0 ? (
            <section className="space-y-3" aria-label="SLO targets vs measured">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="text-[14px] font-semibold tracking-[-0.01em] text-[var(--ink-strong)]">
                  Measured Quality Floors &amp; Latency SLO
                </h2>
                <span className="font-mono text-[11px] text-[var(--ink-muted)]">
                  Source:{" "}
                  {ragas
                    ? `ragas_sweep.json (${ragas.profile})`
                    : "ablation.json (hybrid_rrf_default)"}
                </span>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
                {sloCards.map((card) => (
                  <article
                    key={card.label}
                    className="flex flex-col justify-between rounded-lg border border-[var(--border)] bg-[var(--surface)] p-4"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[12.5px] font-medium text-[var(--ink-muted)]">
                        {card.label}
                      </span>
                      <Badge tone={card.passed ? "green" : "red"}>
                        {card.passed ? "Pass" : "Fail"}
                      </Badge>
                    </div>
                    <p className="mt-3 font-mono text-[22px] font-medium tracking-[-0.025em] text-[var(--ink-strong)] tabular-nums">
                      {card.value}
                    </p>
                    <p className="mt-1.5 font-mono text-[11px] text-[var(--ink-subtle)] tabular-nums">
                      Floor: {card.target}
                    </p>
                  </article>
                ))}
              </div>
              {ablation ? (
                <p className="font-mono text-[11px] text-[var(--ink-subtle)]">
                  Embedding adapter: {ablation.embedding_provider} · Judge mode:{" "}
                  {ablation.judge_mode} · Corpus:{" "}
                  {ablation.corpus
                    ? `${ablation.corpus.documents} docs / ${ablation.corpus.chunks} chunks`
                    : "n/a"}
                </p>
              ) : null}
            </section>
          ) : null}

          {/* Interactive Baseline vs Candidate Diff Selector */}
          {ablation && profileKeys.length > 0 ? (
            <section
              aria-label="Ablation profile diff"
              className="overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--surface)]"
            >
              <div className="flex flex-col gap-3 border-b border-[var(--border)] px-5 py-4 lg:flex-row lg:items-center lg:justify-between">
                <div>
                  <h2 className="text-[14px] font-semibold text-[var(--ink-strong)]">
                    Baseline vs Candidate Ablation Diff
                  </h2>
                  <p className="text-[12.5px] text-[var(--ink-muted)]">
                    Compare any two measured retrieval profiles from{" "}
                    <code className="font-mono text-[11.5px]">ablation.json</code>.
                  </p>
                </div>

                <div className="flex flex-wrap items-end gap-2.5">
                  <div>
                    <label
                      htmlFor="eval-baseline-select"
                      className="mb-1 block font-mono text-[10px] uppercase tracking-[0.05em] text-[var(--ink-subtle)]"
                    >
                      Baseline
                    </label>
                    <select
                      id="eval-baseline-select"
                      value={baselineKey}
                      onChange={(e) => setBaselineKey(e.target.value)}
                      className="h-8 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] px-2.5 font-mono text-[11.5px] text-[var(--ink-strong)]"
                    >
                      {profileKeys.map((key) => (
                        <option key={key} value={key}>
                          {key}
                        </option>
                      ))}
                    </select>
                  </div>

                  <button
                    type="button"
                    onClick={() => {
                      const prevBase = baselineKey;
                      setBaselineKey(candidateKey);
                      setCandidateKey(prevBase);
                    }}
                    title="Swap baseline and candidate"
                    aria-label="Swap baseline and candidate profiles"
                    className="h-8 rounded-md border border-[var(--border)] bg-[var(--canvas)] px-2.5 font-mono text-[12px] text-[var(--ink)] transition-colors hover:border-[var(--border-strong)]"
                  >
                    ⇄
                  </button>

                  <div>
                    <label
                      htmlFor="eval-candidate-select"
                      className="mb-1 block font-mono text-[10px] uppercase tracking-[0.05em] text-[var(--ink-subtle)]"
                    >
                      Candidate
                    </label>
                    <select
                      id="eval-candidate-select"
                      value={candidateKey}
                      onChange={(e) => setCandidateKey(e.target.value)}
                      className="h-8 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] px-2.5 font-mono text-[11.5px] text-[var(--ink-strong)]"
                    >
                      {profileKeys.map((key) => (
                        <option key={key} value={key}>
                          {key}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
              </div>

              {baselineProfile && candidateProfile ? (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[580px] border-collapse text-left">
                    <thead>
                      <tr className="border-b border-[var(--border)] bg-[var(--surface-muted)]">
                        <th
                          scope="col"
                          className="px-5 py-2.5 font-mono text-[10.5px] font-medium uppercase tracking-[0.04em] text-[var(--ink-muted)]"
                        >
                          Metric
                        </th>
                        <th
                          scope="col"
                          className="px-4 py-2.5 font-mono text-[10.5px] font-medium uppercase tracking-[0.04em] text-[var(--ink-muted)]"
                        >
                          {baselineProfile.profile}
                        </th>
                        <th
                          scope="col"
                          className="px-4 py-2.5 font-mono text-[10.5px] font-medium uppercase tracking-[0.04em] text-[var(--ink-muted)]"
                        >
                          {candidateProfile.profile}
                        </th>
                        <th
                          scope="col"
                          className="px-5 py-2.5 text-right font-mono text-[10.5px] font-medium uppercase tracking-[0.04em] text-[var(--ink-muted)]"
                        >
                          Delta
                        </th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border)]">
                      {diffRows.map((row) => (
                        <tr key={row.label}>
                          <td className="px-5 py-3 text-[13px] font-medium text-[var(--ink-strong)]">
                            {row.label}
                          </td>
                          <td className="px-4 py-3 font-mono text-[12.5px] text-[var(--ink-muted)] tabular-nums">
                            {row.baseline.toFixed(row.digits ?? 4)}
                            {row.unit ?? ""}
                          </td>
                          <td className="px-4 py-3 font-mono text-[12.5px] font-medium text-[var(--ink-strong)] tabular-nums">
                            {row.candidate.toFixed(row.digits ?? 4)}
                            {row.unit ?? ""}
                          </td>
                          <td className="px-5 py-3 text-right">
                            <DeltaPill
                              delta={row.candidate - row.baseline}
                              higherIsBetter={row.higherIsBetter}
                              unit={row.unit ?? ""}
                              digits={row.digits ?? 4}
                            />
                          </td>
                        </tr>
                      ))}
                      <tr className="bg-[var(--surface-muted)]/60">
                        <td className="px-5 py-3 text-[13px] font-medium text-[var(--ink-strong)]">
                          Config &amp; Gate Verdict
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex flex-wrap items-center gap-2">
                            <Badge tone={baselineProfile.passed ? "green" : "red"}>
                              {baselineProfile.passed ? "Pass" : "Fail"}
                            </Badge>
                            <span className="font-mono text-[10.5px] text-[var(--ink-subtle)] tabular-nums">
                              α={baselineProfile.alpha} · ef={baselineProfile.ef_search}
                            </span>
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex flex-wrap items-center gap-2">
                            <Badge tone={candidateProfile.passed ? "green" : "red"}>
                              {candidateProfile.passed ? "Pass" : "Fail"}
                            </Badge>
                            <span className="font-mono text-[10.5px] text-[var(--ink-subtle)] tabular-nums">
                              α={candidateProfile.alpha} · ef={candidateProfile.ef_search}
                            </span>
                          </div>
                        </td>
                        <td className="px-5 py-3 text-right font-mono text-[11px] text-[var(--ink-muted)] tabular-nums">
                          {candidateProfile.enable_reranker
                            ? candidateProfile.scorer_name ?? "rerank"
                            : "no rerank"}
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              ) : null}

              {/* All profiles overview */}
              <div className="border-t border-[var(--border)] bg-[var(--surface-muted)]/40 px-5 py-3">
                <p className="font-mono text-[10px] uppercase tracking-[0.05em] text-[var(--ink-subtle)]">
                  All Archived Profiles ({profileKeys.length})
                </p>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[740px] border-collapse text-left">
                  <thead>
                    <tr className="border-y border-[var(--border)] bg-[var(--surface-muted)]">
                      {[
                        "Profile",
                        "α / ef",
                        "Faithfulness",
                        "Precision",
                        "Recall",
                        "Abstention",
                        "p95 Latency",
                        "False Abst / Grnd",
                        "Gate",
                      ].map((col) => (
                        <th
                          key={col}
                          scope="col"
                          className="px-3.5 py-2.5 font-mono text-[10px] font-medium uppercase tracking-[0.04em] text-[var(--ink-muted)] whitespace-nowrap"
                        >
                          {col}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border)] font-mono text-[12px] tabular-nums">
                    {profileKeys.map((key) => {
                      const p = ablation.profiles[key];
                      return (
                        <tr
                          key={key}
                          className="hover:bg-[var(--surface-muted)]/60"
                        >
                          <td className="px-3.5 py-2.5 font-medium text-[var(--ink-strong)] whitespace-nowrap">
                            {p.profile}
                          </td>
                          <td className="px-3.5 py-2.5 text-[var(--ink-muted)] whitespace-nowrap">
                            {p.alpha} / {p.ef_search}
                          </td>
                          <td className="px-3.5 py-2.5 text-[var(--ink-strong)]">
                            {fmtMetric(p.faithfulness)}
                          </td>
                          <td className="px-3.5 py-2.5 text-[var(--ink-strong)]">
                            {fmtMetric(p.context_precision)}
                          </td>
                          <td className="px-3.5 py-2.5 text-[var(--ink-strong)]">
                            {fmtMetric(p.context_recall)}
                          </td>
                          <td className="px-3.5 py-2.5 text-[var(--ink-strong)]">
                            {fmtMetric(p.abstention_accuracy)}
                          </td>
                          <td className="px-3.5 py-2.5 text-[var(--ink-muted)] whitespace-nowrap">
                            {fmtMs(p.retrieval_p95_ms)}
                          </td>
                          <td className="px-3.5 py-2.5 text-[var(--ink-muted)]">
                            {p.false_abstentions.length} / {p.false_groundings.length}
                          </td>
                          <td className="px-3.5 py-2.5">
                            <Badge tone={p.passed ? "green" : "red"}>
                              {p.passed ? "Pass" : "Fail"}
                            </Badge>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </section>
          ) : null}

          {/* ADR-003 Reranker Gate Card */}
          {ablation?.adr_003_decision ? (
            <section
              aria-label="ADR-003 reranker gate"
              className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5"
            >
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--border)] pb-3.5">
                <div>
                  <p className="font-mono text-[10px] uppercase tracking-[0.06em] text-[var(--ink-subtle)]">
                    ADR-003 Earned Reranking Gate
                  </p>
                  <h2 className="mt-1 text-[15px] font-semibold text-[var(--ink-strong)]">
                    {ablation.adr_003_decision.enable_reranker_recommended
                      ? "ENABLE_RERANKER=true recommended"
                      : "ENABLE_RERANKER remains false"}
                  </h2>
                </div>
                <Badge
                  tone={
                    ablation.adr_003_decision.enable_reranker_recommended
                      ? "green"
                      : "yellow"
                  }
                >
                  {ablation.adr_003_decision.enable_reranker_recommended
                    ? "Recommended: Enable"
                    : "Recommended: Keep False"}
                </Badge>
              </div>

              <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="rounded-md border border-[var(--border)] bg-[var(--surface-muted)] p-3">
                  <span className="block font-mono text-[10px] uppercase tracking-[0.04em] text-[var(--ink-subtle)]">
                    Baseline Precision
                  </span>
                  <span className="mt-1 block font-mono text-[17px] font-medium text-[var(--ink-strong)] tabular-nums">
                    {fmtMetric(ablation.adr_003_decision.baseline_context_precision)}
                  </span>
                  <span className="block font-mono text-[10.5px] text-[var(--ink-subtle)]">
                    gate &lt; {ablation.adr_003_decision.precision_threshold.toFixed(2)}
                  </span>
                </div>

                <div className="rounded-md border border-[var(--border)] bg-[var(--surface-muted)] p-3">
                  <span className="block font-mono text-[10px] uppercase tracking-[0.04em] text-[var(--ink-subtle)]">
                    Rerank Precision
                  </span>
                  <span className="mt-1 block font-mono text-[17px] font-medium text-[var(--ink-strong)] tabular-nums">
                    {fmtMetric(ablation.adr_003_decision.rerank_context_precision)}
                  </span>
                  <span className="block font-mono text-[10.5px] text-[var(--ink-subtle)]">
                    {ablation.adr_003_decision.scorer_name}
                  </span>
                </div>

                <div className="rounded-md border border-[var(--border)] bg-[var(--surface-muted)] p-3">
                  <span className="block font-mono text-[10px] uppercase tracking-[0.04em] text-[var(--ink-subtle)]">
                    Precision Gain
                  </span>
                  <span className="mt-1 block font-mono text-[17px] font-medium text-[var(--ink-strong)] tabular-nums">
                    {ablation.adr_003_decision.precision_gain_pct > 0 ? "+" : ""}
                    {fmtPct(ablation.adr_003_decision.precision_gain_pct)}
                  </span>
                  <span className="block font-mono text-[10.5px] text-[var(--ink-subtle)]">
                    required &gt; +{ablation.adr_003_decision.required_gain_pct.toFixed(1)}%
                  </span>
                </div>

                <div className="rounded-md border border-[var(--border)] bg-[var(--surface-muted)] p-3">
                  <span className="block font-mono text-[10px] uppercase tracking-[0.04em] text-[var(--ink-subtle)]">
                    Rerank p95
                  </span>
                  <span className="mt-1 block font-mono text-[17px] font-medium text-[var(--ink-strong)] tabular-nums">
                    {fmtMs(ablation.adr_003_decision.rerank_p95_ms)}
                  </span>
                  <span className="block font-mono text-[10.5px] text-[var(--ink-subtle)]">
                    limit &lt; {ablation.adr_003_decision.p95_limit_ms.toFixed(0)} ms
                  </span>
                </div>
              </div>

              <p className="mt-4 text-[13px] leading-relaxed text-[var(--ink)]">
                {ablation.adr_003_decision.rationale}
              </p>

              {ablation.reranker_note ? (
                <p className="mt-2 rounded-md border border-[var(--border)] bg-[var(--canvas)] px-3.5 py-2 font-mono text-[11px] text-[var(--ink-muted)]">
                  Honesty note: {ablation.reranker_note}
                </p>
              ) : null}
            </section>
          ) : null}

          {/* pgvector Storage & Scale-Crossover Summary */}
          {pgvectorPlan ? (
            <section
              aria-label="pgvector storage and scale proof"
              className="grid grid-cols-1 gap-5 lg:grid-cols-12"
            >
              {/* Storage comparison */}
              <article className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 lg:col-span-7">
                <div className="flex flex-wrap items-start justify-between gap-2 border-b border-[var(--border)] pb-3.5">
                  <div>
                    <p className="font-mono text-[10px] uppercase tracking-[0.06em] text-[var(--ink-subtle)]">
                      pgvector_plan.json · Storage Comparison
                    </p>
                    <h2 className="mt-1 text-[14px] font-semibold text-[var(--ink-strong)]">
                      vector({pgvectorPlan.storage_comparison.embedding_dim}) vs
                      halfvec({pgvectorPlan.storage_comparison.embedding_dim})
                    </h2>
                  </div>
                  <Badge tone="green">
                    −{fmtPct(pgvectorPlan.storage_comparison.savings_percent.hnsw_index_bytes_pct)} HNSW
                  </Badge>
                </div>

                <div className="mt-4 space-y-4">
                  {[
                    {
                      label: "HNSW Index Size",
                      f32: pgvectorPlan.storage_comparison.float32.hnsw_index_mib,
                      f16: pgvectorPlan.storage_comparison.halfvec.hnsw_index_mib,
                      pct: pgvectorPlan.storage_comparison.savings_percent.hnsw_index_bytes_pct,
                    },
                    {
                      label: "Table (incl. TOAST)",
                      f32: pgvectorPlan.storage_comparison.float32.table_incl_toast_mib,
                      f16: pgvectorPlan.storage_comparison.halfvec.table_incl_toast_mib,
                      pct: pgvectorPlan.storage_comparison.savings_percent.table_incl_toast_bytes_pct,
                    },
                    {
                      label: "Total Relation",
                      f32: pgvectorPlan.storage_comparison.float32.total_relation_mib,
                      f16: pgvectorPlan.storage_comparison.halfvec.total_relation_mib,
                      pct: pgvectorPlan.storage_comparison.savings_percent.total_relation_bytes_pct,
                    },
                  ].map((item) => {
                    const max = Math.max(item.f32, item.f16, 0.01);
                    return (
                      <div key={item.label} className="space-y-1.5">
                        <div className="flex flex-wrap items-baseline justify-between gap-2 text-[12.5px]">
                          <span className="font-medium text-[var(--ink-strong)]">
                            {item.label}
                          </span>
                          <span className="font-mono text-[11px] text-[var(--pastel-green-ink)] tabular-nums">
                            {fmtPct(item.pct)} saved
                          </span>
                        </div>

                        <div className="space-y-1 font-mono text-[11px] tabular-nums">
                          <div className="flex items-center gap-2.5">
                            <span className="w-16 shrink-0 text-[var(--ink-subtle)]">
                              vector
                            </span>
                            <div className="h-2.5 flex-1 overflow-hidden rounded-xs bg-[var(--canvas)]">
                              <div
                                className="h-full bg-[var(--border-strong)]"
                                style={{ width: `${(item.f32 / max) * 100}%` }}
                              />
                            </div>
                            <span className="w-20 shrink-0 text-right text-[var(--ink-muted)]">
                              {item.f32.toFixed(2)} MiB
                            </span>
                          </div>
                          <div className="flex items-center gap-2.5">
                            <span className="w-16 shrink-0 text-[var(--ink-strong)]">
                              halfvec
                            </span>
                            <div className="h-2.5 flex-1 overflow-hidden rounded-xs bg-[var(--canvas)]">
                              <div
                                className="h-full bg-[var(--pastel-green-ink)]"
                                style={{ width: `${(item.f16 / max) * 100}%` }}
                              />
                            </div>
                            <span className="w-20 shrink-0 text-right font-medium text-[var(--ink-strong)]">
                              {item.f16.toFixed(2)} MiB
                            </span>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>

                <p className="mt-4 border-t border-[var(--border)] pt-3 font-mono text-[10.5px] text-[var(--ink-subtle)] tabular-nums">
                  {pgvectorPlan.storage_comparison.row_count} rows · HNSW m=
                  {pgvectorPlan.storage_comparison.hnsw_params.m}, ef_construction=
                  {pgvectorPlan.storage_comparison.hnsw_params.ef_construction} · PG{" "}
                  {pgvectorPlan.postgres_version.split(" ")[0]} · pgvector{" "}
                  {pgvectorPlan.pgvector_version}
                </p>
              </article>

              {/* Scale Crossover & Latency Percentiles */}
              <article className="flex flex-col justify-between gap-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 lg:col-span-5">
                <div className="space-y-3">
                  <div className="flex items-start justify-between gap-2 border-b border-[var(--border)] pb-3.5">
                    <div>
                      <p className="font-mono text-[10px] uppercase tracking-[0.06em] text-[var(--ink-subtle)]">
                        Scale-Crossover Proof
                      </p>
                      <h2 className="mt-1 text-[14px] font-semibold text-[var(--ink-strong)] tabular-nums">
                        {pgvectorPlan.scale_crossover_proof.row_count.toLocaleString()} rows · Zero Seq Scan
                      </h2>
                    </div>
                    <Badge
                      tone={
                        pgvectorPlan.scale_crossover_proof.checks
                          .no_seq_scan_on_chunks &&
                        pgvectorPlan.scale_crossover_proof.checks.uses_hnsw &&
                        pgvectorPlan.scale_crossover_proof.checks.uses_fts_gin
                          ? "green"
                          : "red"
                      }
                    >
                      {pgvectorPlan.scale_crossover_proof.checks
                        .no_seq_scan_on_chunks
                        ? "Index Verified"
                        : "Seq Scan"}
                    </Badge>
                  </div>

                  <div className="grid grid-cols-2 gap-2 text-[12px]">
                    <div className="rounded-md border border-[var(--border)] bg-[var(--surface-muted)] px-3 py-2">
                      <span className="block font-mono text-[10px] text-[var(--ink-subtle)]">
                        Execution Time
                      </span>
                      <span className="font-mono text-[14px] font-medium text-[var(--ink-strong)] tabular-nums">
                        {fmtMs(pgvectorPlan.scale_crossover_proof.plan.execution_time_ms)}
                      </span>
                    </div>
                    <div className="rounded-md border border-[var(--border)] bg-[var(--surface-muted)] px-3 py-2">
                      <span className="block font-mono text-[10px] text-[var(--ink-subtle)]">
                        enable_seqscan override
                      </span>
                      <span className="font-mono text-[14px] font-medium text-[var(--ink-strong)]">
                        {String(pgvectorPlan.scale_crossover_proof.enable_seqscan_override)}
                      </span>
                    </div>
                  </div>

                  <ul className="space-y-1.5 font-mono text-[11px]">
                    {[
                      {
                        label: "Uses HNSW index",
                        ok: pgvectorPlan.scale_crossover_proof.checks.uses_hnsw,
                      },
                      {
                        label: "Uses FTS GIN index",
                        ok: pgvectorPlan.scale_crossover_proof.checks.uses_fts_gin,
                      },
                      {
                        label: "No Seq Scan on chunks",
                        ok: pgvectorPlan.scale_crossover_proof.checks.no_seq_scan_on_chunks,
                      },
                      {
                        label: "Execution under SLO",
                        ok: pgvectorPlan.scale_crossover_proof.checks.execution_under_slo_ms,
                      },
                    ].map((check) => (
                      <li
                        key={check.label}
                        className="flex items-center justify-between gap-2 rounded-xs bg-[var(--surface-muted)] px-2.5 py-1.5"
                      >
                        <span className="text-[var(--ink)]">{check.label}</span>
                        <span
                          className={
                            check.ok
                              ? "font-semibold text-[var(--pastel-green-ink)]"
                              : "font-semibold text-[var(--pastel-red-ink)]"
                          }
                        >
                          {check.ok ? "true" : "false"}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>

                {/* Warm Latency Percentiles */}
                <div className="border-t border-[var(--border)] pt-3.5">
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-[10px] uppercase tracking-[0.05em] text-[var(--ink-subtle)]">
                      Warm Latency ({pgvectorPlan.latency.measured_queries} queries)
                    </span>
                    <Badge tone={pgvectorPlan.latency.slo_p95_passed ? "green" : "red"}>
                      SLO &lt; {pgvectorPlan.latency.slo_p95_ms} ms
                    </Badge>
                  </div>
                  <div className="mt-2.5 grid grid-cols-5 gap-1.5 text-center font-mono text-[11px] tabular-nums">
                    {[
                      { k: "min", v: pgvectorPlan.latency.min_ms },
                      { k: "p50", v: pgvectorPlan.latency.p50_ms },
                      { k: "p95", v: pgvectorPlan.latency.p95_ms },
                      { k: "p99", v: pgvectorPlan.latency.p99_ms },
                      { k: "max", v: pgvectorPlan.latency.max_ms },
                    ].map((stat) => (
                      <div
                        key={stat.k}
                        className="rounded-xs border border-[var(--border)] bg-[var(--canvas)] px-1 py-1.5"
                      >
                        <span className="block text-[9.5px] uppercase text-[var(--ink-subtle)]">
                          {stat.k}
                        </span>
                        <span className="font-medium text-[var(--ink-strong)]">
                          {stat.v.toFixed(2)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              </article>
            </section>
          ) : null}

          {/* Per-Category RAGAS Breakdown Table */}
          {ragas ? (
            <section
              aria-label="Per-category RAGAS breakdown"
              className="overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--surface)]"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] px-5 py-4">
                <div>
                  <h2 className="text-[14px] font-semibold text-[var(--ink-strong)]">
                    Per-Category RAGAS Sweep Breakdown
                  </h2>
                  <p className="text-[12.5px] text-[var(--ink-muted)]">
                    {ragas.answerable_cases} answerable ·{" "}
                    {ragas.unanswerable_cases} unanswerable · judge:{" "}
                    <code className="font-mono text-[11.5px]">{ragas.judge_mode}</code>
                  </p>
                </div>
                <Badge tone={ragas.passed ? "green" : "red"}>
                  {ragas.passed ? "Sweep Passed" : "Sweep Failed"}
                </Badge>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full min-w-[660px] border-collapse text-left">
                  <thead>
                    <tr className="border-b border-[var(--border)] bg-[var(--surface-muted)]">
                      {[
                        "Category",
                        "Cases",
                        "Faithfulness",
                        "Context Precision",
                        "Context Recall",
                        "Abstention",
                        "Mean Latency",
                      ].map((col) => (
                        <th
                          key={col}
                          scope="col"
                          className="px-4 py-2.5 font-mono text-[10.5px] font-medium uppercase tracking-[0.04em] text-[var(--ink-muted)]"
                        >
                          {col}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border)] font-mono text-[12.5px] tabular-nums">
                    {Object.entries(ragas.by_category).map(([cat, metrics]) => (
                      <tr key={cat} className="hover:bg-[var(--surface-muted)]/60">
                        <td className="px-4 py-3 font-sans text-[13px] font-medium capitalize text-[var(--ink-strong)]">
                          {formatCategoryName(cat)}
                        </td>
                        <td className="px-4 py-3 text-[var(--ink-muted)]">
                          {metrics.count}
                        </td>
                        <td className="px-4 py-3 text-[var(--ink-strong)]">
                          {fmtMetric(metrics.faithfulness)}
                        </td>
                        <td className="px-4 py-3 text-[var(--ink-strong)]">
                          {fmtMetric(metrics.context_precision)}
                        </td>
                        <td className="px-4 py-3 text-[var(--ink-strong)]">
                          {fmtMetric(metrics.context_recall)}
                        </td>
                        <td className="px-4 py-3 text-[var(--ink-strong)]">
                          {fmtMetric(metrics.abstention_accuracy)}
                        </td>
                        <td className="px-4 py-3 text-[var(--ink-muted)]">
                          {fmtMs(metrics.mean_retrieval_ms)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {(ragas.false_abstentions.length > 0 ||
                ragas.false_groundings.length > 0) ? (
                <div className="flex flex-wrap items-center gap-4 border-t border-[var(--border)] bg-[var(--surface-muted)]/50 px-5 py-3 text-[12px]">
                  {ragas.false_abstentions.length > 0 ? (
                    <span className="font-mono text-[11px] text-[var(--pastel-yellow-ink)]">
                      False abstentions: {ragas.false_abstentions.join(", ")}
                    </span>
                  ) : null}
                  {ragas.false_groundings.length > 0 ? (
                    <span className="font-mono text-[11px] text-[var(--pastel-red-ink)]">
                      False groundings: {ragas.false_groundings.join(", ")}
                    </span>
                  ) : null}
                </div>
              ) : null}
            </section>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
