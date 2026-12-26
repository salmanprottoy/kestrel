import Link from "next/link";
import { QueryPlayground } from "@/components/QueryPlayground";
import { DEV_LINKS } from "@/lib/config";

const CONTRACT_ITEMS = [
  {
    label: "Hybrid Retrieval Store",
    title: "PostgreSQL 17 · halfvec(1536)",
    detail:
      "Single ACID store combining HNSW cosine search, English TSVECTOR GIN lexical ranking, JSONB metadata pre-filters, and SQL RRF (k=60).",
  },
  {
    label: "Agent & Tool Transport",
    title: "FastMCP Streamable HTTP",
    detail: `Shared pure-Python hexagonal ports exposed over FastAPI SSE and ${DEV_LINKS.mcpEndpoint} with W3C traceparent propagation.`,
  },
  {
    label: "Guardrails & Telemetry",
    title: "Bounded Retry · Zero-PII Spans",
    detail:
      "At most one query reformulation before abstention. ENABLE_RERANKER=false by default and message content capture disabled.",
  },
] as const;

export default function PlaygroundPage() {
  return (
    <div className="space-y-8">
      <section className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="max-w-2xl space-y-2">
          <p className="font-mono text-[11px] uppercase tracking-[0.08em] text-[var(--ink-muted)]">
            Query Playground
          </p>
          <h1 className="font-serif text-[34px] leading-[1.12] tracking-[-0.025em] text-[var(--ink-strong)] sm:text-[40px]">
            Grounded answers backed by single-store hybrid retrieval.
          </h1>
          <p className="text-[15px] text-[var(--ink-muted)]">
            Stream live LangGraph corrective-RAG steps, inspect cited PostgreSQL
            chunks, verify abstentions, and jump straight to OpenTelemetry spans.
          </p>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <Link
            href="/evals"
            className="rounded-md border border-[var(--border-strong)] bg-[var(--surface)] px-3 py-1.5 text-[13px] font-medium text-[var(--ink-strong)] transition-colors hover:bg-[var(--surface-muted)]"
          >
            Eval Diffs
          </Link>
          <Link
            href="/traces"
            className="rounded-md bg-[var(--ink-strong)] px-3 py-1.5 text-[13px] font-medium text-white transition-colors hover:bg-[#3a3c3e]"
          >
            Trace Inspector
          </Link>
        </div>
      </section>

      <QueryPlayground />

      <section className="space-y-3 border-t border-[var(--border)] pt-6">
        <div className="flex items-baseline justify-between gap-2">
          <h2 className="text-[12px] font-semibold uppercase tracking-[0.06em] text-[var(--ink-muted)]">
            Architecture Summary
          </h2>
          <span className="font-mono text-[11px] text-[var(--ink-subtle)]">
            plan.md §6–§7
          </span>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          {CONTRACT_ITEMS.map((item) => (
            <article
              key={item.title}
              className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-4"
            >
              <span className="font-mono text-[10px] uppercase tracking-[0.05em] text-[var(--ink-subtle)]">
                {item.label}
              </span>
              <h3 className="mt-1.5 text-[14px] font-semibold tracking-[-0.01em] text-[var(--ink-strong)]">
                {item.title}
              </h3>
              <p className="mt-1.5 text-[12.5px] leading-relaxed text-[var(--ink-muted)]">
                {item.detail}
              </p>
            </article>
          ))}
        </div>
      </section>
    </div>
  );
}
