# Security Policy

## Supported Versions

| Version | Supported |
| ------- | --------- |
| 0.1.x   | Yes       |

## Reporting a Vulnerability

Please report suspected security vulnerabilities, prompt-injection bypasses, or PII telemetry leaks privately rather than opening a public GitHub issue.

- **Preferred:** Open a [GitHub Private Security Advisory](https://github.com/salmanprottoy/kestrel/security/advisories/new).
- **Email:** Contact `salman.prottoy@gmail.com` with `[SECURITY]` in the subject line.

Include a clear description, minimal reproduction steps, affected component/version, and expected impact.

### Response Targets

- **Acknowledgement:** Within 3 business days.
- **Triage & initial assessment:** Within 7 business days.
- **Remediation plan or fix target:** Communicated after triage based on severity.

## PII Telemetry Suppression Policy

Kestrel exports OpenTelemetry traces and Prometheus metrics for debugging and SLO tracking. Raw prompts, retrieved document bodies, and LLM completions are **excluded by default**:

- `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false` is enforced in `.env.example`, backend settings, `configure_telemetry()`, and Docker images.
- Spans (`kestrel.agent.*`, `kestrel.hybrid_search`, `kestrel.postgres.hybrid_search`) emit only aggregate operational metadata (counts, latency, `ef_search`, `alpha`, abstention reason, status codes, and trace IDs).
- `GET /v1/traces/recent` applies a strict attribute allowlist (OTel/GenAI/MCP/FastMCP and safe `kestrel.*` keys) and strips arbitrary span tags, logs, and process tags before returning responses to the console.
- Verified with canary audits in [`artifacts/benchmarks/m2_trace_proof.json`](./artifacts/benchmarks/m2_trace_proof.json) (`pii_leak_count=0` across `22` Jaeger traces) and `scripts/verify_m4_console.py`.

If you find any code path that leaks raw user prompts or document content while capture is disabled, report it privately.

## Prompt-Injection Isolation Policy

Ingested Markdown, PDF, and prose content is treated strictly as **untrusted data**, never as executable instructions:

- Retrieved chunks are wrapped inside `<retrieved_context>` and `<chunk>` delimiters: `backend/src/kestrel/application/prompts.py` escapes closing `</retrieved_context>` and `</chunk>` tag variants case- and whitespace-insensitively, while `OpenAICompatibleLLMAdapter` in `backend/src/kestrel/adapters/llm_provider.py` currently escapes literal `</retrieved_context>` only.
- `validate_and_bind_citations()` filters and aligns structured `response.citations` records against retrieved candidates and converts responses with zero valid citation records into structured abstention (`grounded=false`); it does not parse or rewrite inline `[chunk <id>]` markers inside `response.answer` text.
- Caller-supplied `metadata_filter` (`JSONB @>`) is executed inside the PostgreSQL query, but is **optional** and **not** a built-in authorization boundary (omitting it runs the unfiltered query).
- Layer 2 and Layer 3 CI execute the Python red-team suite (`backend/tests/evals/test_prompt_injection_redteam.py`). `backend/tests/evals/promptfooconfig.yaml` is provided for optional manual/live Promptfoo runs and is not invoked by GitHub Actions workflows.

## Container, Kubernetes & Cloud IaC Hardening

- **Containers:** Multi-stage `backend/Dockerfile` and `frontend/Dockerfile` run as non-root UID/GID `10001:10001`, drop unnecessary build tools, and pass Layer 4 Trivy `CRITICAL,HIGH` scans (`ignore-unfixed: true`).
- **Kubernetes (`infra/helm/kestrel/`):** `runAsNonRoot: true`, `allowPrivilegeEscalation: false`, dropped `ALL` Linux capabilities on `api`, `mcp`, and `ui` pods, plus bounded resource requests/limits and PDB/HPA defaults.
- **Terraform (`infra/terraform/`):** VPC isolates EKS nodes (`private_app`) and RDS (`private_db`), enforces TCP `5432` strictly from EKS node security groups (no `0.0.0.0/0`), enables KMS encryption, `rds.force_ssl=1`, AWS Secrets Manager (`manage_master_user_password = true`), IMDSv2 (`http_tokens = "required"`), and least-privilege EKS OIDC/IRSA roles with zero static cloud keys.

## Secrets & Credentials

- Never commit `.env` files, API keys, cloud credentials, or private certificates.
- Use environment variables or secret stores (Kubernetes Secrets / AWS Secrets Manager / OIDC IRSA in production).

## Known Security Gaps for a Production Review

- **API authentication, document authorization & rate limiting:** Kestrel v0.1.0 does not ship built-in API-key auth, identity-bound document authorization, or per-client rate limiting. `metadata_filter` is caller-controlled and optional, and `GET /v1/documents/{document_id}/chunks` reads by UUID without a principal check. If deploying over a corpus with mixed user permissions, enforce trusted identity-bound document authorization on every exposed read path (REST and MCP)—or restrict the deployment to corpora all admitted callers may read.
- **Local Grafana defaults:** Local Docker Compose enables anonymous Viewer access and default `admin`/`admin` credentials for developer ergonomics.
- **Cloud validation status:** `infra/terraform/` passes `terraform fmt -check` and `terraform validate` (locally and in CI), and `infra/helm/kestrel` is verified on local `kind`, but neither has been applied against a live AWS account.
- **Optional ML dependency:** Setting `ENABLE_RERANKER=true` requires installing optional `sentence-transformers` and should be paired with a fresh ablation benchmark and dependency scan.
