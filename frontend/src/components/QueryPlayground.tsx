"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Badge, type BadgeTone } from "@/components/Badge";
import {
  ApiRequestError,
  fetchDocumentChunks,
  streamQuery,
  type DocumentChunk,
  type QueryAnswerEvent,
  type QueryCitation,
  type QueryDoneEvent,
  type QueryStepEvent,
} from "@/lib/api";
import { API_URL, CATEGORIES, jaegerTraceUrl } from "@/lib/config";

const SAMPLE_QUESTIONS = [
  {
    label: "Grounded · halfvec",
    category: "pgvector",
    question: "How does pgvector halfvec reduce HNSW index memory?",
  },
  {
    label: "Grounded · RRF fusion",
    category: "retrieval",
    question:
      "How does PostgreSQL Reciprocal Rank Fusion combine HNSW and TSVECTOR?",
  },
  {
    label: "Unanswerable · Abstain",
    category: "all",
    question: "zxqvbnm plokijuhy nonexisting mars protocol 9999",
  },
] as const;

type RunState = "idle" | "streaming" | "done" | "aborted" | "error";

function formatCategoryLabel(category: string): string {
  return category.replace(/_/g, " ");
}

function stepTone(node: string): BadgeTone {
  const normalized = node.toLowerCase();
  if (normalized.includes("retrieve")) return "blue";
  if (normalized.includes("reformulate")) return "yellow";
  if (normalized.includes("abstain")) return "red";
  if (normalized.includes("generate")) return "green";
  return "neutral";
}

function formatMs(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  if (value < 10) return `${value.toFixed(2)} ms`;
  return `${value.toFixed(1)} ms`;
}

function formatScore(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return value.toFixed(4);
}

function shortId(id: string): string {
  return id.length > 14 ? `${id.slice(0, 8)}…${id.slice(-4)}` : id;
}

export function QueryPlayground() {
  const [question, setQuestion] = useState("");
  const [category, setCategory] = useState<string>("all");
  const [runState, setRunState] = useState<RunState>("idle");
  const [steps, setSteps] = useState<QueryStepEvent[]>([]);
  const [answer, setAnswer] = useState<QueryAnswerEvent | null>(null);
  const [doneMeta, setDoneMeta] = useState<QueryDoneEvent | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [errorOffline, setErrorOffline] = useState(false);

  // Citation / Document chunk inspection drawer state
  const [selectedCitation, setSelectedCitation] = useState<QueryCitation | null>(
    null,
  );
  const [drawerChunks, setDrawerChunks] = useState<DocumentChunk[]>([]);
  const [drawerLoading, setDrawerLoading] = useState(false);
  const [drawerError, setDrawerError] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const chunkAbortRef = useRef<AbortController | null>(null);
  const closeDrawerBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
      chunkAbortRef.current?.abort();
    };
  }, []);

  const closeChunkDrawer = useCallback(() => {
    chunkAbortRef.current?.abort();
    setSelectedCitation(null);
    setDrawerChunks([]);
    setDrawerError(null);
    setDrawerLoading(false);
  }, []);

  useEffect(() => {
    if (!selectedCitation) return;
    closeDrawerBtnRef.current?.focus();

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        closeChunkDrawer();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [selectedCitation, closeChunkDrawer]);

  const executeQuery = useCallback(
    async (queryText: string, filterCategory: string) => {
      const trimmed = queryText.trim();
      if (!trimmed) return;

      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setRunState("streaming");
      setSteps([]);
      setAnswer(null);
      setDoneMeta(null);
      setErrorMessage(null);
      setErrorOffline(false);
      closeChunkDrawer();

      try {
        await streamQuery({
          question: trimmed,
          category: filterCategory,
          signal: controller.signal,
          onEvent(streamEvent) {
            if (streamEvent.event === "step") {
              setSteps((prev) => [...prev, streamEvent.data]);
            } else if (streamEvent.event === "answer") {
              setAnswer(streamEvent.data);
            } else if (streamEvent.event === "done") {
              setDoneMeta(streamEvent.data);
            } else if (streamEvent.event === "error") {
              setErrorMessage(streamEvent.data.message);
              setRunState("error");
            }
          },
        });
        setRunState((prev) => (prev === "streaming" ? "done" : prev));
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          setRunState("aborted");
          return;
        }
        if (err instanceof ApiRequestError) {
          setErrorMessage(err.message);
          setErrorOffline(err.offline);
        } else if (err instanceof Error) {
          setErrorMessage(err.message);
          setErrorOffline(false);
        } else {
          setErrorMessage("Unexpected error while running query.");
          setErrorOffline(false);
        }
        setRunState("error");
      }
    },
    [closeChunkDrawer],
  );

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    void executeQuery(question, category);
  };

  const handleStop = () => {
    abortRef.current?.abort();
  };

  const handleInspectCitation = useCallback(async (citation: QueryCitation) => {
    chunkAbortRef.current?.abort();
    const controller = new AbortController();
    chunkAbortRef.current = controller;

    setSelectedCitation(citation);
    setDrawerChunks([]);
    setDrawerError(null);
    setDrawerLoading(true);

    try {
      const chunks = await fetchDocumentChunks(
        citation.document_id,
        controller.signal,
      );
      setDrawerChunks(chunks);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return;
      setDrawerError(
        err instanceof Error
          ? err.message
          : "Unable to load chunks for this document.",
      );
    } finally {
      setDrawerLoading(false);
    }
  }, []);

  const activeTraceId = doneMeta?.trace_id ?? answer?.trace_id ?? null;

  const statusBadge = (() => {
    if (!answer) {
      if (runState === "streaming") return <Badge tone="blue" dot>Streaming</Badge>;
      if (runState === "error") return <Badge tone="red" dot>Error</Badge>;
      if (runState === "aborted") return <Badge tone="yellow">Stopped</Badge>;
      return <Badge tone="neutral">Idle</Badge>;
    }
    if (answer.degraded) return <Badge tone="yellow" dot>Degraded</Badge>;
    if (answer.grounded) return <Badge tone="green" dot>Grounded</Badge>;
    return <Badge tone="red" dot>Abstained</Badge>;
  })();

  return (
    <div className="space-y-6">
      {/* Query Composer Card */}
      <section
        aria-label="Query composer"
        className="rounded-lg border border-[var(--border)] bg-[var(--surface)]"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <h2 className="text-[13px] font-semibold text-[var(--ink-strong)]">
              Query Composer
            </h2>
            <span className="hidden font-mono text-[11px] text-[var(--ink-subtle)] sm:inline">
              POST /v1/query · SSE
            </span>
          </div>
          {statusBadge}
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 p-5">
          <div>
            <label
              htmlFor="kestrel-question-input"
              className="mb-1.5 block text-[12px] font-medium text-[var(--ink-muted)]"
            >
              Ask a technical question across indexed documentation
            </label>
            <textarea
              id="kestrel-question-input"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => {
                if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
                  e.preventDefault();
                  if (runState !== "streaming" && question.trim()) {
                    void executeQuery(question, category);
                  }
                }
              }}
              rows={3}
              placeholder="e.g., How does pgvector halfvec reduce HNSW index memory?"
              className="w-full resize-y rounded-md border border-[var(--border-strong)] bg-[var(--surface-muted)] px-3.5 py-2.5 text-[14px] leading-relaxed text-[var(--ink-strong)] placeholder:text-[var(--ink-subtle)] focus:border-[var(--ink)] focus:bg-[var(--surface)] focus:outline-none"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-[10px] uppercase tracking-[0.05em] text-[var(--ink-subtle)]">
              Samples:
            </span>
            {SAMPLE_QUESTIONS.map((sample) => (
              <button
                key={sample.label}
                type="button"
                onClick={() => {
                  setQuestion(sample.question);
                  setCategory(sample.category);
                }}
                className="rounded-full border border-[var(--border)] bg-[var(--canvas)] px-2.5 py-1 text-[11.5px] text-[var(--ink)] transition-colors hover:border-[var(--border-strong)] hover:bg-[var(--surface-muted)]"
              >
                {sample.label}
              </button>
            ))}
          </div>

          <div className="flex flex-col gap-3 border-t border-[var(--border)] pt-4 sm:flex-row sm:items-end sm:justify-between">
            <div className="flex flex-wrap items-end gap-3">
              <div>
                <label
                  htmlFor="kestrel-category-filter"
                  className="mb-1 block font-mono text-[10px] uppercase tracking-[0.05em] text-[var(--ink-subtle)]"
                >
                  Category filter
                </label>
                <select
                  id="kestrel-category-filter"
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
                  className="h-9 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] px-2.5 font-mono text-[12px] text-[var(--ink-strong)] focus:border-[var(--ink)] focus:outline-none"
                >
                  <option value="all">all categories (12)</option>
                  {CATEGORIES.map((cat) => (
                    <option key={cat} value={cat}>
                      {cat} ({formatCategoryLabel(cat)})
                    </option>
                  ))}
                </select>
              </div>
              <span className="hidden pb-2 font-mono text-[11px] text-[var(--ink-subtle)] md:inline">
                Cmd/Ctrl+Enter to run
              </span>
            </div>

            <div className="flex items-center gap-2">
              {runState === "streaming" ? (
                <button
                  type="button"
                  onClick={handleStop}
                  className="h-9 rounded-md border border-[var(--pastel-red-border)] bg-[var(--pastel-red-bg)] px-4 text-[13px] font-medium text-[var(--pastel-red-ink)] transition-colors hover:border-[var(--pastel-red-ink)]"
                >
                  Stop
                </button>
              ) : null}
              <button
                type="submit"
                disabled={runState === "streaming" || question.trim().length === 0}
                className="h-9 rounded-md bg-[var(--ink-strong)] px-4 text-[13px] font-medium text-white transition-colors hover:bg-[#3a3c3e] disabled:cursor-not-allowed disabled:opacity-40"
              >
                {runState === "streaming" ? "Running…" : "Run Grounded Query"}
              </button>
            </div>
          </div>
        </form>
      </section>

      {/* Error Banner */}
      {errorMessage ? (
        <section
          role="alert"
          className="rounded-lg border border-[var(--pastel-red-border)] bg-[var(--pastel-red-bg)] px-5 py-4 text-[var(--pastel-red-ink)]"
        >
          <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-[13px] font-semibold">
              {errorOffline ? "API Backend Unreachable" : "Query Error"}
            </p>
            <span className="font-mono text-[11px] opacity-85">{API_URL}</span>
          </div>
          <p className="mt-1 text-[13px] leading-relaxed">{errorMessage}</p>
          {errorOffline ? (
            <p className="mt-2 font-mono text-[11.5px] opacity-90">
              Start the stack with <code>make up</code> and the API with{" "}
              <code>uv run uvicorn kestrel.entrypoints.api_main:app --port 8000</code>.
            </p>
          ) : null}
        </section>
      ) : null}

      {/* Main Results Grid */}
      <section className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Answer + Citations */}
        <div className="space-y-5 lg:col-span-7">
          <article className="rounded-lg border border-[var(--border)] bg-[var(--surface)]">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] px-5 py-3.5">
              <h2 className="text-[13px] font-semibold text-[var(--ink-strong)]">
                Grounded Answer
              </h2>
              <div className="flex flex-wrap items-center gap-2">
                {statusBadge}
                {answer || doneMeta ? (
                  <span className="font-mono text-[11px] text-[var(--ink-muted)] tabular-nums">
                    {doneMeta?.attempts ?? answer?.attempts ?? 0} attempt
                    {(doneMeta?.attempts ?? answer?.attempts ?? 0) === 1 ? "" : "s"}
                  </span>
                ) : null}
                {doneMeta ? (
                  <span className="font-mono text-[11px] text-[var(--ink-muted)] tabular-nums">
                    · {formatMs(doneMeta.duration_ms)}
                  </span>
                ) : null}
              </div>
            </div>

            <div className="p-5">
              {!answer && runState === "idle" ? (
                <div className="rounded-md border border-dashed border-[var(--border-strong)] bg-[var(--surface-muted)] px-5 py-8 text-center">
                  <p className="text-[13.5px] font-medium text-[var(--ink-strong)]">
                    Submit a question to stream live retrieval &amp; generation
                  </p>
                  <p className="mt-1.5 text-[12.5px] text-[var(--ink-muted)]">
                    Kestrel executes PostgreSQL hybrid RRF search, verifies
                    confidence floors, retries reformulation at most once, and
                    abstains cleanly when evidence is insufficient.
                  </p>
                </div>
              ) : null}

              {!answer && runState === "streaming" ? (
                <div className="space-y-2.5 py-2" aria-live="polite">
                  <p className="font-mono text-[12px] text-[var(--ink-muted)]">
                    Executing corrective RAG graph…
                  </p>
                  <div className="h-3 w-3/4 rounded-xs bg-[var(--canvas)]" />
                  <div className="h-3 w-5/6 rounded-xs bg-[var(--canvas)]" />
                  <div className="h-3 w-1/2 rounded-xs bg-[var(--canvas)]" />
                </div>
              ) : null}

              {answer ? (
                <div className="space-y-4">
                  <p className="whitespace-pre-wrap text-[14.5px] leading-[1.65] text-[var(--ink-strong)]">
                    {answer.answer}
                  </p>

                  {!answer.grounded && answer.abstention_reason ? (
                    <div className="rounded-md border border-[var(--pastel-red-border)] bg-[var(--pastel-red-bg)] px-3.5 py-2.5 text-[12.5px] text-[var(--pastel-red-ink)]">
                      <span className="font-mono text-[10.5px] font-medium uppercase tracking-[0.04em]">
                        Abstention reason:
                      </span>{" "}
                      <span className="font-mono">{answer.abstention_reason}</span>
                    </div>
                  ) : null}

                  {answer.degraded ? (
                    <div className="rounded-md border border-[var(--pastel-yellow-border)] bg-[var(--pastel-yellow-bg)] px-3.5 py-2.5 text-[12.5px] text-[var(--pastel-yellow-ink)]">
                      Response generated in degraded mode. Verify upstream LLM
                      provider health and telemetry spans.
                    </div>
                  ) : null}

                  <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border)] pt-3.5 text-[12px]">
                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-[11px] text-[var(--ink-muted)] tabular-nums">
                      <span>
                        Candidates: {doneMeta?.candidates_considered ?? answer.citations.length}
                      </span>
                      <span>Citations: {answer.citations.length}</span>
                      {activeTraceId ? (
                        <span title={activeTraceId}>
                          trace: {shortId(activeTraceId)}
                        </span>
                      ) : null}
                    </div>

                    {activeTraceId ? (
                      <div className="flex items-center gap-2">
                        <Link
                          href={`/traces?trace_id=${encodeURIComponent(activeTraceId)}`}
                          className="rounded-md border border-[var(--border)] bg-[var(--canvas)] px-2.5 py-1 text-[11.5px] font-medium text-[var(--ink-strong)] transition-colors hover:border-[var(--border-strong)]"
                        >
                          Inspect in Traces
                        </Link>
                        <a
                          href={jaegerTraceUrl(activeTraceId)}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1 text-[11.5px] font-medium text-[var(--ink)] transition-colors hover:border-[var(--border-strong)] hover:text-[var(--ink-strong)]"
                        >
                          Open in Jaeger ↗
                        </a>
                      </div>
                    ) : null}
                  </div>
                </div>
              ) : null}
            </div>
          </article>

          {/* Citation Evidence Panel */}
          <article className="rounded-lg border border-[var(--border)] bg-[var(--surface)]">
            <div className="flex items-center justify-between border-b border-[var(--border)] px-5 py-3.5">
              <h2 className="text-[13px] font-semibold text-[var(--ink-strong)]">
                Citation Evidence Panel
              </h2>
              <span className="font-mono text-[11px] text-[var(--ink-muted)] tabular-nums">
                {answer ? `${answer.citations.length} cited` : "0 cited"}
              </span>
            </div>

            <div className="p-5">
              {!answer || answer.citations.length === 0 ? (
                <p className="text-[13px] text-[var(--ink-muted)]">
                  {answer && !answer.grounded
                    ? "No chunks met the grounding confidence threshold for this query."
                    : "Supporting chunk IDs, RRF fusion scores, and source excerpts appear here after a grounded query completes."}
                </p>
              ) : (
                <div className="space-y-3">
                  {answer.citations.map((citation, idx) => {
                    const isSelected =
                      selectedCitation?.chunk_id === citation.chunk_id;

                    return (
                      <div
                        key={citation.chunk_id}
                        className={`rounded-md border p-3.5 transition-colors ${
                          isSelected
                            ? "border-[var(--ink-strong)] bg-[var(--surface-muted)]"
                            : "border-[var(--border)] bg-[var(--surface-muted)]/60 hover:border-[var(--border-strong)]"
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-mono text-[10.5px] font-semibold text-[var(--ink-subtle)]">
                              [{idx + 1}]
                            </span>
                            <code
                              className="rounded-xs bg-[var(--canvas)] px-1.5 py-0.5 font-mono text-[11px] text-[var(--ink-strong)]"
                              title={citation.chunk_id}
                            >
                              {shortId(citation.chunk_id)}
                            </code>
                            <Badge tone="blue" className="tabular-nums">
                              RRF {formatScore(citation.rrf_score)}
                            </Badge>
                          </div>

                          <button
                            type="button"
                            onClick={() => void handleInspectCitation(citation)}
                            aria-expanded={isSelected}
                            className="rounded-md border border-[var(--border-strong)] bg-[var(--surface)] px-2.5 py-1 text-[11.5px] font-medium text-[var(--ink-strong)] transition-colors hover:bg-[var(--canvas)]"
                          >
                            {isSelected ? "Viewing Chunks" : "Inspect Document Chunks"}
                          </button>
                        </div>

                        <p className="mt-2 text-[13px] leading-relaxed text-[var(--ink)]">
                          {citation.excerpt}
                        </p>

                        <p
                          className="mt-2 truncate font-mono text-[11px] text-[var(--ink-subtle)]"
                          title={citation.source_uri}
                        >
                          {citation.source_uri} · doc {shortId(citation.document_id)}
                        </p>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </article>
        </div>

        {/* Agent Step Timeline */}
        <div className="lg:col-span-5">
          <aside
            aria-label="Agent step timeline"
            className="rounded-lg border border-[var(--border)] bg-[var(--surface)]"
          >
            <div className="flex items-center justify-between border-b border-[var(--border)] px-5 py-3.5">
              <h2 className="text-[13px] font-semibold text-[var(--ink-strong)]">
                Agent Step Timeline
              </h2>
              <span className="font-mono text-[11px] text-[var(--ink-muted)] tabular-nums">
                {steps.length} {steps.length === 1 ? "step" : "steps"}
              </span>
            </div>

            <div className="p-5" aria-live="polite">
              {steps.length === 0 ? (
                <div className="rounded-md border border-dashed border-[var(--border-strong)] bg-[var(--surface-muted)] p-5 text-[12.5px] leading-relaxed text-[var(--ink-muted)]">
                  Live SSE events stream here in order:
                  <p className="mt-2 font-mono text-[11.5px] text-[var(--ink-strong)]">
                    retrieve → reformulate? → generate / abstain
                  </p>
                  <p className="mt-2 text-[12px]">
                    Each step reports attempt index, candidate count, mean RRF
                    score, and execution latency in milliseconds.
                  </p>
                </div>
              ) : (
                <ol className="relative space-y-3 border-l border-[var(--border)] pl-5">
                  {steps.map((step, index) => (
                    <li
                      key={`${step.node}-${step.attempt}-${index}`}
                      className="relative"
                    >
                      <span
                        aria-hidden="true"
                        className="absolute top-2 -left-[25px] h-2.5 w-2.5 rounded-full border-2 border-[var(--surface)] bg-[var(--ink-strong)]"
                      />
                      <div className="rounded-md border border-[var(--border)] bg-[var(--surface-muted)] p-3">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <Badge tone={stepTone(step.node)}>{step.node}</Badge>
                            <span className="font-mono text-[10.5px] text-[var(--ink-subtle)] tabular-nums">
                              attempt {step.attempt}
                            </span>
                          </div>
                          <span className="font-mono text-[11px] font-medium text-[var(--ink-strong)] tabular-nums">
                            {formatMs(step.duration_ms)}
                          </span>
                        </div>

                        <div className="mt-2.5 grid grid-cols-2 gap-2 font-mono text-[11px] tabular-nums">
                          <div className="rounded-xs border border-[var(--border)] bg-[var(--surface)] px-2 py-1">
                            <span className="block text-[9.5px] uppercase tracking-[0.04em] text-[var(--ink-subtle)]">
                              Candidates
                            </span>
                            <span className="text-[var(--ink-strong)]">
                              {step.candidate_count}
                            </span>
                          </div>
                          <div className="rounded-xs border border-[var(--border)] bg-[var(--surface)] px-2 py-1">
                            <span className="block text-[9.5px] uppercase tracking-[0.04em] text-[var(--ink-subtle)]">
                              Mean RRF
                            </span>
                            <span className="text-[var(--ink-strong)]">
                              {formatScore(step.mean_rrf)}
                            </span>
                          </div>
                        </div>

                        {step.detail ? (
                          <p className="mt-2 text-[12px] leading-snug text-[var(--ink-muted)]">
                            {step.detail}
                          </p>
                        ) : null}
                      </div>
                    </li>
                  ))}
                  {runState === "streaming" ? (
                    <li className="relative">
                      <span
                        aria-hidden="true"
                        className="absolute top-1.5 -left-[25px] h-2.5 w-2.5 rounded-full border-2 border-[var(--surface)] bg-[var(--ink-subtle)]"
                      />
                      <span className="font-mono text-[11.5px] text-[var(--ink-subtle)]">
                        Waiting for next node…
                      </span>
                    </li>
                  ) : null}
                </ol>
              )}
            </div>
          </aside>
        </div>
      </section>

      {/* Expandable Document Chunks Drawer */}
      {selectedCitation ? (
        <section
          aria-label="Document chunks inspector"
          className="rounded-lg border border-[var(--border-strong)] bg-[var(--surface)]"
        >
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--border)] px-5 py-3.5">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-[13px] font-semibold text-[var(--ink-strong)]">
                  Document Chunks Inspector
                </h2>
                <Badge tone="neutral">
                  {drawerLoading ? "Loading…" : `${drawerChunks.length} chunks`}
                </Badge>
              </div>
              <p className="mt-1 truncate font-mono text-[11px] text-[var(--ink-muted)]">
                document_id: {selectedCitation.document_id} · highlighted:{" "}
                {shortId(selectedCitation.chunk_id)}
              </p>
            </div>
            <button
              ref={closeDrawerBtnRef}
              type="button"
              onClick={closeChunkDrawer}
              className="rounded-md border border-[var(--border-strong)] bg-[var(--canvas)] px-3 py-1 text-[12px] font-medium text-[var(--ink-strong)] transition-colors hover:bg-[var(--surface-muted)]"
            >
              Close (Esc)
            </button>
          </div>

          <div className="max-h-[460px] space-y-3 overflow-y-auto p-5">
            {drawerLoading ? (
              <p className="font-mono text-[12px] text-[var(--ink-muted)]">
                Fetching GET /v1/documents/{shortId(selectedCitation.document_id)}/chunks…
              </p>
            ) : null}

            {drawerError ? (
              <div
                role="alert"
                className="rounded-md border border-[var(--pastel-red-border)] bg-[var(--pastel-red-bg)] px-4 py-3 text-[12.5px] text-[var(--pastel-red-ink)]"
              >
                {drawerError}
              </div>
            ) : null}

            {!drawerLoading && !drawerError && drawerChunks.length === 0 ? (
              <p className="text-[13px] text-[var(--ink-muted)]">
                No chunks returned for this document.
              </p>
            ) : null}

            {drawerChunks.map((chunk) => {
              const isCited = chunk.id === selectedCitation.chunk_id;
              return (
                <article
                  key={chunk.id}
                  className={`rounded-md border p-4 ${
                    isCited
                      ? "border-[var(--pastel-blue-border)] bg-[var(--pastel-blue-bg)]/45"
                      : "border-[var(--border)] bg-[var(--surface-muted)]"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-[11px] font-semibold text-[var(--ink-strong)] tabular-nums">
                        Chunk #{chunk.chunk_index}
                      </span>
                      <code className="rounded-xs bg-[var(--canvas)] px-1.5 py-0.5 font-mono text-[10.5px] text-[var(--ink-muted)]">
                        {chunk.id}
                      </code>
                      {isCited ? <Badge tone="blue">Cited</Badge> : null}
                    </div>
                    <span className="font-mono text-[11px] text-[var(--ink-muted)] tabular-nums">
                      {chunk.token_count} tokens
                    </span>
                  </div>

                  <p className="mt-2.5 whitespace-pre-wrap text-[13px] leading-relaxed text-[var(--ink)]">
                    {chunk.content}
                  </p>

                  {chunk.metadata && Object.keys(chunk.metadata).length > 0 ? (
                    <div className="mt-3 flex flex-wrap gap-1.5">
                      {Object.entries(chunk.metadata).map(([k, v]) => (
                        <span
                          key={k}
                          className="rounded-xs border border-[var(--border)] bg-[var(--surface)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--ink-muted)]"
                        >
                          {k}: {String(v)}
                        </span>
                      ))}
                    </div>
                  ) : null}
                </article>
              );
            })}
          </div>
        </section>
      ) : null}
    </div>
  );
}
