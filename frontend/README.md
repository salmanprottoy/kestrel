# Kestrel Console (Next.js 15)

Web console for [Kestrel](../README.md), built with Next.js 15 (App Router), TypeScript, and Tailwind CSS v4.

## Routes

- `/` — **Query Playground:** Live category-filtered queries, SSE agent step timeline (`step` -> `answer` -> `done`), Grounded / Abstained / Degraded badges, Jaeger trace links, clickable citation chips, and expandable Document Chunks Inspector.
- `/evals` — **Eval Diff Console:** Reads `GET /v1/evals/summary` (backed by real archived artifacts under `artifacts/benchmarks/`), with SLO target comparisons, interactive ablation profile diffs, ADR-0003 reranker gate status, `pgvector` storage/plan metrics, and per-category RAGAS breakdown.
- `/traces` — **Trace Waterfall Inspector:** Reads `GET /v1/traces/recent` (PII-allowlisted Jaeger proxy) with service filters (`kestrel-api`, `kestrel-mcp`), proportional span waterfalls, GenAI/MCP attribute inspection, and direct Jaeger deep-links.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | Base URL for the Kestrel FastAPI backend |

## Development

```bash
npm install
npm run dev
```

Open `http://localhost:3000`. The backend API should be running on `http://localhost:8000` (run `make run-api` from the repository root, or `make -C .. run-api` from `frontend/`).

## Checks & Production Build

```bash
npm run lint
npx tsc --noEmit
npm run build
```

Production containers use `output: "standalone"` (see `Dockerfile` and `next.config.ts`) and run as non-root UID `10001`.
