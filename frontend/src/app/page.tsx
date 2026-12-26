import Link from "next/link";
import { BackendStatus } from "@/components/BackendStatus";
import { API_URL, DEV_LINKS } from "@/lib/config";

const CONTRACT_CARDS = [
  {
    label: "Hybrid Retrieval Store",
    badge: "M0 Schema Ready",
    badgeTone: "green" as const,
    title: "PostgreSQL 17 · halfvec(1536)",
    description:
      "Single ACID store combining HNSW cosine search, English TSVECTOR GIN lexical ranking, JSONB metadata pre-filters, and SQL Reciprocal Rank Fusion (k=60).",
    specs: [
      "HALFVEC(1536) · m=16, ef_construction=64",
      "hnsw.ef_search = 100 (SET LOCAL)",
      "GIN on metadata & generated search_vector",
    ],
  },
  {
    label: "Agent & Tool Transport",
    badge: "M2 Planned",
    badgeTone: "blue" as const,
    title: "FastMCP Streamable HTTP",
    description:
      "Shared pure-Python hexagonal ports exposed over FastAPI SSE and FastMCP JSON-RPC with W3C traceparent propagation across _meta headers.",
    specs: [
      "search_knowledge_base · ask_grounded_agent",
      "FASTMCP_TELEMETRY_MODE=native",
      `MCP endpoint: ${DEV_LINKS.mcpEndpoint}`,
    ],
  },
  {
    label: "Corrective Loop & Gates",
    badge: "M2–M3 Planned",
    badgeTone: "yellow" as const,
    title: "Bounded Retry & Earned Reranking",
    description:
      "LangGraph retries query reformulation at most once before returning structured abstention. Cross-encoder reranking stays disabled until ablation justifies latency.",
    specs: [
      "ENABLE_RERANKER=false (default)",
      "Faithfulness >= 0.85 PR gate",
      "Zero unmeasured metrics published",
    ],
  },
];

function BadgePill({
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
      className={`inline-flex items-center rounded-full border px-2 py-0.5 font-mono text-[10px] font-medium uppercase tracking-[0.05em] ${styles}`}
    >
      {children}
    </span>
  );
}

export default function PlaygroundPage() {
  return (
    <div className="space-y-8">
      <section className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="max-w-2xl space-y-2">
          <p className="font-mono text-[11px] uppercase tracking-[0.08em] text-[var(--ink-muted)]">
            Query Playground · Milestone M0 Shell
          </p>
          <h1 className="font-serif text-[34px] leading-[1.12] tracking-[-0.025em] text-[var(--ink-strong)] sm:text-[40px]">
            Grounded answers backed by single-store hybrid retrieval.
          </h1>
          <p className="text-[15px] text-[var(--ink-muted)]">
            Interactive streaming queries, citation inspection, and abstention
            badges activate once the M1 ingestion pipeline and M2 LangGraph
            endpoint land.
          </p>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <Link
            href="/evals"
            className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-[13px] font-medium text-[var(--ink)] transition-colors hover:border-[var(--border-strong)]"
          >
            Eval Gates
          </Link>
          <Link
            href="/traces"
            className="rounded-md bg-[var(--ink-strong)] px-3 py-1.5 text-[13px] font-medium text-white transition-colors hover:bg-[#3a3c3e]"
          >
            View Telemetry
          </Link>
        </div>
      </section>

      <section
        aria-label="Live backend status"
        className="flex flex-col gap-3 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-5 py-4 sm:flex-row sm:items-center sm:justify-between"
      >
        <div className="flex flex-wrap items-center gap-3">
          <BackendStatus showUrl />
          <span className="text-[13px] text-[var(--ink-muted)]">
            Polling{" "}
            <code className="rounded-sm bg-[var(--canvas)] px-1.5 py-0.5 font-mono text-[12px] text-[var(--ink)]">
              {API_URL}/readyz
            </code>{" "}
            every 15s for PostgreSQL connectivity and{" "}
            <code className="rounded-sm bg-[var(--canvas)] px-1.5 py-0.5 font-mono text-[12px] text-[var(--ink)]">
              pgvector
            </code>{" "}
            extension readiness.
          </span>
        </div>
      </section>

      <section className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="flex flex-col rounded-lg border border-[var(--border)] bg-[var(--surface)] lg:col-span-7">
          <div className="flex items-center justify-between border-b border-[var(--border)] px-5 py-3.5">
            <h2 className="text-[13px] font-medium text-[var(--ink-strong)]">
              Query Composer
            </h2>
            <BadgePill tone="blue">M2 / M4 Placeholder</BadgePill>
          </div>

          <div className="flex flex-1 flex-col gap-4 p-5">
            <label htmlFor="query-placeholder" className="sr-only">
              Knowledge base query (disabled until M2)
            </label>
            <textarea
              id="query-placeholder"
              disabled
              rows={4}
              placeholder="Ask a technical question over indexed docs once M1 ingestion and M2 /v1/query SSE streaming are live..."
              className="w-full resize-none rounded-md border border-[var(--border)] bg-[var(--surface-muted)] px-3.5 py-3 text-[14px] text-[var(--ink-muted)] placeholder:text-[var(--ink-subtle)] disabled:cursor-not-allowed"
            />

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div className="rounded-md border border-[var(--border)] bg-[var(--surface-muted)] px-3 py-2">
                <p className="font-mono text-[10px] uppercase tracking-[0.05em] text-[var(--ink-subtle)]">
                  doc_type filter
                </p>
                <p className="mt-0.5 font-mono text-[12px] text-[var(--ink-muted)]">
                  all (disabled)
                </p>
              </div>
              <div className="rounded-md border border-[var(--border)] bg-[var(--surface-muted)] px-3 py-2">
                <p className="font-mono text-[10px] uppercase tracking-[0.05em] text-[var(--ink-subtle)]">
                  top_k / alpha
                </p>
                <p className="mt-0.5 font-mono text-[12px] text-[var(--ink-muted)]">
                  pending M1
                </p>
              </div>
              <div className="rounded-md border border-[var(--border)] bg-[var(--surface-muted)] px-3 py-2">
                <p className="font-mono text-[10px] uppercase tracking-[0.05em] text-[var(--ink-subtle)]">
                  reranker gate
                </p>
                <p className="mt-0.5 font-mono text-[12px] text-[var(--ink-muted)]">
                  false (default)
                </p>
              </div>
            </div>

            <div className="mt-auto flex flex-wrap items-center justify-between gap-3 pt-1">
              <span className="text-[12px] text-[var(--ink-subtle)]">
                Contract target: <code className="font-mono">POST /v1/query</code>
              </span>
              <button
                type="button"
                disabled
                className="rounded-md bg-[var(--ink-strong)] px-4 py-2 text-[13px] font-medium text-white opacity-40 disabled:cursor-not-allowed"
              >
                Run Grounded Query
              </button>
            </div>
          </div>
        </div>

        <div className="flex flex-col rounded-lg border border-[var(--border)] bg-[var(--surface)] lg:col-span-5">
          <div className="flex items-center justify-between border-b border-[var(--border)] px-5 py-3.5">
            <h2 className="text-[13px] font-medium text-[var(--ink-strong)]">
              Citation &amp; Evidence Panel
            </h2>
            <BadgePill tone="yellow">No Active Run</BadgePill>
          </div>

          <div className="flex flex-1 flex-col justify-center gap-3 p-5">
            <div className="rounded-md border border-dashed border-[var(--border-strong)] bg-[var(--surface-muted)] p-5">
              <p className="text-[13px] font-medium text-[var(--ink-strong)]">
                Citations appear here in M2 / M4
              </p>
              <p className="mt-1.5 text-[13px] leading-relaxed text-[var(--ink-muted)]">
                Each grounded response will display exact chunk IDs, RRF rank
                scores, abstention status (
                <code className="font-mono text-[12px]">grounded=false</code>),
                and a direct link to the OpenTelemetry{" "}
                <code className="font-mono text-[12px]">trace_id</code> in
                Jaeger.
              </p>
            </div>

            <div className="grid grid-cols-2 gap-3 font-mono text-[11px] text-[var(--ink-muted)]">
              <div className="rounded-md border border-[var(--border)] px-3 py-2">
                <span className="block text-[10px] uppercase tracking-[0.04em] text-[var(--ink-subtle)]">
                  Groundedness
                </span>
                <span className="mt-0.5 block text-[var(--ink)]">—</span>
              </div>
              <div className="rounded-md border border-[var(--border)] px-3 py-2">
                <span className="block text-[10px] uppercase tracking-[0.04em] text-[var(--ink-subtle)]">
                  Retrieval Latency
                </span>
                <span className="mt-0.5 block text-[var(--ink)]">—</span>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className="space-y-4">
        <div className="flex items-baseline justify-between">
          <h2 className="text-[14px] font-semibold tracking-[-0.01em] text-[var(--ink-strong)]">
            Architecture Contracts
          </h2>
          <span className="font-mono text-[11px] text-[var(--ink-muted)]">
            Source: plan.md §6–§7
          </span>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          {CONTRACT_CARDS.map((card) => (
            <article
              key={card.title}
              className="flex flex-col rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-[10px] uppercase tracking-[0.05em] text-[var(--ink-subtle)]">
                  {card.label}
                </span>
                <BadgePill tone={card.badgeTone}>{card.badge}</BadgePill>
              </div>

              <h3 className="mt-3 text-[15px] font-semibold tracking-[-0.01em] text-[var(--ink-strong)]">
                {card.title}
              </h3>
              <p className="mt-2 text-[13px] leading-relaxed text-[var(--ink-muted)]">
                {card.description}
              </p>

              <ul className="mt-4 space-y-1.5 border-t border-[var(--border)] pt-3 font-mono text-[11px] text-[var(--ink)]">
                {card.specs.map((spec) => (
                  <li key={spec} className="truncate" title={spec}>
                    {spec}
                  </li>
                ))}
              </ul>
            </article>
          ))}
        </div>
      </section>
    </div>
  );
}
