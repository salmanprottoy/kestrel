const SLO_TARGETS = [
  {
    metric: "Faithfulness",
    target: ">= 0.85",
    gate: "Layer 2 · DeepEval PR Gate",
    measured: "Not yet measured",
    tone: "green" as const,
  },
  {
    metric: "Context Precision",
    target: ">= 0.80",
    gate: "Layer 2 · DeepEval PR Gate",
    measured: "Not yet measured",
    tone: "blue" as const,
  },
  {
    metric: "Context Recall",
    target: ">= 0.75",
    gate: "Layer 3 · Nightly RAGAS",
    measured: "Not yet measured",
    tone: "yellow" as const,
  },
];

const CI_LAYERS = [
  {
    layer: "Layer 1",
    cadence: "Every push · < 15s",
    title: "Deterministic Unit & SQL",
    detail:
      "ruff, mypy, domain hexagonal checks, chunker boundary tests, and pgvector EXPLAIN ANALYZE index scans.",
  },
  {
    layer: "Layer 2",
    cadence: "Every PR",
    title: "Curated DeepEval Gate",
    detail:
      "25-case curated subset evaluated against a pinned judge version. Blocks merge when Faithfulness drops below 0.85.",
  },
  {
    layer: "Layer 3",
    cadence: "Nightly / Manual",
    title: "RAGAS & Promptfoo Red-Team",
    detail:
      "Full 50+ golden dataset sweep plus indirect prompt-injection checks over untrusted retrieved markdown.",
  },
  {
    layer: "Layer 4",
    cadence: "Every PR",
    title: "Infra, Helm & Security",
    detail:
      "terraform fmt/validate, helm lint, kubeconform, and Trivy container image checks.",
  },
];

const DIFF_COLUMNS = [
  "Run / Profile",
  "Dataset",
  "Faithfulness",
  "Context Precision",
  "Context Recall",
  "Retrieval p95",
  "Gate",
];

function GatePill({
  tone,
  children,
}: {
  tone: "green" | "blue" | "yellow";
  children: React.ReactNode;
}) {
  const styles = {
    green:
      "bg-[var(--pastel-green-bg)] text-[var(--pastel-green-ink)] border-[#d6e4d4]",
    blue: "bg-[var(--pastel-blue-bg)] text-[var(--pastel-blue-ink)] border-[#c9e3f5]",
    yellow:
      "bg-[var(--pastel-yellow-bg)] text-[var(--pastel-yellow-ink)] border-[#ede0b4]",
  }[tone];

  return (
    <span
      className={`inline-flex items-center rounded-full border px-2 py-0.5 font-mono text-[10px] font-medium uppercase tracking-[0.04em] ${styles}`}
    >
      {children}
    </span>
  );
}

export default function EvalsPage() {
  return (
    <div className="space-y-8">
      <section className="max-w-2xl space-y-2">
        <p className="font-mono text-[11px] uppercase tracking-[0.08em] text-[var(--ink-muted)]">
          Eval Diff Viewer · Milestone M0 Shell
        </p>
        <h1 className="font-serif text-[34px] leading-[1.12] tracking-[-0.025em] text-[var(--ink-strong)] sm:text-[40px]">
          Quality floors enforced before merge.
        </h1>
        <p className="text-[15px] text-[var(--ink-muted)]">
          Target SLO thresholds are defined below. Actual benchmark values are
          withheld until measured and archived under{" "}
          <code className="rounded-sm bg-[var(--surface)] px-1.5 py-0.5 font-mono text-[13px] text-[var(--ink)]">
            artifacts/benchmarks/
          </code>{" "}
          in Milestone M3.
        </p>
      </section>

      <section className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {SLO_TARGETS.map((slo) => (
          <div
            key={slo.metric}
            className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-[13px] font-medium text-[var(--ink-strong)]">
                {slo.metric}
              </span>
              <GatePill tone={slo.tone}>Target</GatePill>
            </div>
            <p className="mt-3 font-mono text-[28px] font-medium tracking-[-0.03em] text-[var(--ink-strong)]">
              {slo.target}
            </p>
            <p className="mt-1 text-[12px] text-[var(--ink-muted)]">
              {slo.gate}
            </p>
            <div className="mt-4 border-t border-[var(--border)] pt-3 font-mono text-[11px] text-[var(--ink-subtle)]">
              Current baseline: {slo.measured}
            </div>
          </div>
        ))}
      </section>

      <section className="overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--surface)]">
        <div className="flex flex-col gap-2 border-b border-[var(--border)] px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-[14px] font-semibold text-[var(--ink-strong)]">
              Run-over-Run Eval Diff Table
            </h2>
            <p className="text-[12px] text-[var(--ink-muted)]">
              Compares dense-only, hybrid RRF, and hybrid RRF + cross-encoder
              ablation profiles.
            </p>
          </div>
          <span className="w-fit rounded-full border border-[var(--border)] bg-[var(--canvas)] px-2.5 py-0.5 font-mono text-[10px] uppercase tracking-[0.05em] text-[var(--ink-muted)]">
            0 runs recorded
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full min-w-[680px] border-collapse text-left">
            <thead>
              <tr className="border-b border-[var(--border)] bg-[var(--surface-muted)]">
                {DIFF_COLUMNS.map((column) => (
                  <th
                    key={column}
                    scope="col"
                    className="px-4 py-3 font-mono text-[11px] font-medium uppercase tracking-[0.04em] text-[var(--ink-muted)]"
                  >
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              <tr>
                <td colSpan={DIFF_COLUMNS.length} className="px-5 py-12">
                  <div className="mx-auto max-w-md text-center">
                    <p className="text-[14px] font-medium text-[var(--ink-strong)]">
                      No evaluation runs yet (M3 / M4)
                    </p>
                    <p className="mt-1.5 text-[13px] text-[var(--ink-muted)]">
                      Populate{" "}
                      <code className="font-mono text-[12px]">
                        golden_dataset.json
                      </code>{" "}
                      and execute{" "}
                      <code className="font-mono text-[12px]">
                        test_deepeval_gate.py
                      </code>{" "}
                      or{" "}
                      <code className="font-mono text-[12px]">
                        scripts/run_ablation.py
                      </code>{" "}
                      to diff measured runs here.
                    </p>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section className="space-y-4">
        <div className="flex items-baseline justify-between">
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
