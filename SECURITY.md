# Security Policy

## Supported Versions

| Version | Supported |
| ------- | --------- |
| 0.1.x   | Yes       |

## Reporting a Vulnerability

Please report suspected security vulnerabilities privately rather than opening a public GitHub issue.

- **Preferred:** Use GitHub Security Advisories for this repository.
- **Email:** Send details to `salman.prottoy@gmail.com` with `[SECURITY]` in the subject line.

Include a clear description, reproduction steps, affected component/version, and potential impact.

### Response Targets

- **Acknowledgement:** Within 3 business days.
- **Triage & initial assessment:** Within 7 business days.
- **Remediation plan or fix target:** Communicated after triage based on severity.

## PII Telemetry Suppression Policy

Kestrel exports OpenTelemetry traces and Prometheus metrics for operational debugging and SLO tracking. By default, raw prompts, retrieved document bodies, and LLM completions are **excluded** from telemetry exports:

- `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false` is enforced as the default in `.env.example` and backend settings.
- Only operational metadata (token counts, chunk IDs, latency, RRF scores, status codes, and trace IDs) should be emitted to collectors in shared or production environments.

If you identify a code path that leaks raw user prompts or document content into traces, logs, or metrics while capture is disabled, treat it as a security vulnerability and report it privately.

## Prompt-Injection Isolation Policy

Ingested Markdown, PDF, and prose content is treated strictly as **untrusted data**, never as executable instructions:

- Retrieved chunks are isolated inside explicit context boundaries (e.g., `<retrieved_context>` tags) separate from system instructions.
- Tool execution boundaries and metadata/ACL filters are enforced outside the LLM prompt layer.
- Layer 3 CI (planned in M3) runs `Promptfoo` injection test suites against untrusted-document scenarios.

## Secrets & Credentials

- Never commit `.env` files, API keys, cloud credentials, or private certificates.
- Use environment variables or secret stores (e.g., Kubernetes Secrets / OIDC / IRSA in production).
