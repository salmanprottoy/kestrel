"use client";

import { useEffect, useState } from "react";
import { API_URL } from "@/lib/config";

type StatusState =
  | { kind: "checking" }
  | { kind: "ready"; pgvectorVersion?: string }
  | { kind: "offline"; detail?: string };

interface ReadyzPayload {
  status?: string;
  pgvector_version?: string;
}

const POLL_INTERVAL_MS = 15_000;

export function BackendStatus({ showUrl = false }: { showUrl?: boolean }) {
  const [state, setState] = useState<StatusState>({ kind: "checking" });

  useEffect(() => {
    let active = true;
    let currentController: AbortController | null = null;

    async function checkReadyz() {
      currentController?.abort();
      const controller = new AbortController();
      currentController = controller;
      const timeoutId = window.setTimeout(() => controller.abort(), 4_000);

      try {
        const res = await fetch(`${API_URL}/readyz`, {
          cache: "no-store",
          signal: controller.signal,
        });

        if (!active) return;

        if (res.ok) {
          const data = (await res.json()) as ReadyzPayload;
          if (!active) return;
          setState({
            kind: "ready",
            pgvectorVersion:
              typeof data.pgvector_version === "string" &&
              data.pgvector_version.trim().length > 0
                ? data.pgvector_version.trim()
                : undefined,
          });
        } else {
          setState({
            kind: "offline",
            detail: `HTTP ${res.status}`,
          });
        }
      } catch {
        if (!active) return;
        setState({ kind: "offline" });
      } finally {
        window.clearTimeout(timeoutId);
      }
    }

    void checkReadyz();
    const intervalId = window.setInterval(() => {
      void checkReadyz();
    }, POLL_INTERVAL_MS);

    return () => {
      active = false;
      currentController?.abort();
      window.clearInterval(intervalId);
    };
  }, []);

  if (state.kind === "ready") {
    return (
      <span
        role="status"
        aria-live="polite"
        className="inline-flex items-center gap-2 rounded-full border border-[var(--pastel-green-border)] bg-[var(--pastel-green-bg)] px-2.5 py-1 font-mono text-[11px] font-medium tracking-[0.02em] text-[var(--pastel-green-ink)]"
        title={`Backend ready at ${API_URL}/readyz`}
      >
        <span
          aria-hidden="true"
          className="h-1.5 w-1.5 rounded-full bg-[var(--pastel-green-ink)]"
        />
        <span>
          Ready
          {state.pgvectorVersion ? (
            <span className="hidden sm:inline"> · pgvector {state.pgvectorVersion}</span>
          ) : null}
        </span>
        {showUrl ? (
          <span className="hidden opacity-75 sm:inline">({API_URL})</span>
        ) : null}
      </span>
    );
  }

  if (state.kind === "checking") {
    return (
      <span
        role="status"
        aria-live="polite"
        className="inline-flex items-center gap-2 rounded-full border border-[var(--border)] bg-[var(--surface-muted)] px-2.5 py-1 font-mono text-[11px] font-medium tracking-[0.02em] text-[var(--ink-muted)]"
        title={`Checking ${API_URL}/readyz`}
      >
        <span
          aria-hidden="true"
          className="h-1.5 w-1.5 rounded-full bg-[var(--ink-subtle)]"
        />
        <span>Checking</span>
      </span>
    );
  }

  return (
    <span
      role="status"
      aria-live="polite"
      className="inline-flex items-center gap-2 rounded-full border border-[var(--pastel-red-border)] bg-[var(--pastel-red-bg)] px-2.5 py-1 font-mono text-[11px] font-medium tracking-[0.02em] text-[var(--pastel-red-ink)]"
      title={`Backend unreachable at ${API_URL}/readyz`}
    >
      <span
        aria-hidden="true"
        className="h-1.5 w-1.5 rounded-full bg-[var(--pastel-red-ink)]"
      />
      <span>Offline{state.detail ? ` · ${state.detail}` : ""}</span>
      {showUrl ? (
        <span className="hidden opacity-75 sm:inline">({API_URL})</span>
      ) : null}
    </span>
  );
}
