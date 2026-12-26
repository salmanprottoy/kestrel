import { EvalDiffConsole } from "@/components/EvalDiffConsole";

const CI_LAYERS = [
  {
    layer: "Layer 1",
    cadence: "Every push · < 15s",
    title: "Deterministic Unit & SQL",
    detail:
      "ruff, mypy, hexagonal domain import boundaries, chunker tests, and pgvector EXPLAIN ANALYZE index scans.",
  },
  {
    layer: "Layer 2",
    cadence: "Every PR",
    title: "Curated DeepEval Gate",
    detail:
      "Curated subset evaluated against pinned judge settings. Blocks merge when Faithfulness drops below 0.85.",
  },
  {
    layer: "Layer 3",
    cadence: "Nightly / Manual",
    title: "RAGAS & Promptfoo Red-Team",
    detail:
      "Full 54-case golden dataset sweep plus indirect prompt-injection checks over untrusted retrieved markdown.",
  },
  {
    layer: "Layer 4",
    cadence: "Every PR",
    title: "Infra, Helm & Security",
    detail:
      "terraform fmt/validate, helm lint, kubeconform, and Trivy container image checks.",
  },
] as const;

export default function EvalsPage() {
  return (
    <div className="space-y-8">
      <section className="max-w-2xl space-y-2">
        <p className="font-mono text-[11px] uppercase tracking-[0.08em] text-[var(--ink-muted)]">
          Eval Diff Viewer
        </p>
        <h1 className="font-serif text-[34px] leading-[1.12] tracking-[-0.025em] text-[var(--ink-strong)] sm:text-[40px]">
          Quality floors enforced before merge.
        </h1>
        <p className="text-[15px] text-[var(--ink-muted)]">
          Live view of archived benchmark artifacts under{" "}
          <code className="rounded-sm bg-[var(--surface)] px-1.5 py-0.5 font-mono text-[13px] text-[var(--ink)]">
            artifacts/benchmarks/
          </code>{" "}
          including ablation diffs, ADR-003 reranking verdict, and pgvector
          storage proofs.
        </p>
      </section>

      <EvalDiffConsole />

      <section className="space-y-4 border-t border-[var(--border)] pt-6">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-[14px] font-semibold tracking-[-0.01em] text-[var(--ink-strong)]">
            4-Layer CI Regression Gate
          </h2>
          <span className="font-mono text-[11px] text-[var(--ink-muted)]">
            ADR-004 · Retrieval latency SLO &lt; 200ms p95
          </span>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {CI_LAYERS.map((item) => (
            <div
              key={item.layer}
              className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-[11px] font-medium uppercase tracking-[0.05em] text-[var(--ink-strong)]">
                  {item.layer}
                </span>
                <span className="font-mono text-[11px] text-[var(--ink-subtle)]">
                  {item.cadence}
                </span>
              </div>
              <h3 className="mt-2 text-[14px] font-semibold text-[var(--ink-strong)]">
                {item.title}
              </h3>
              <p className="mt-1.5 text-[13px] leading-relaxed text-[var(--ink-muted)]">
                {item.detail}
              </p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
