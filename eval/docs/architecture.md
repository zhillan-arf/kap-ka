# Architecture and operation

## Single-host topology

```mermaid
flowchart LR
    reviewer[API client] -->|loopback HTTP| api[FastAPI]
    api -->|enqueue, poll, compare, delete| db[(SQLite WAL volume)]
    worker[Worker and agent] -->|claim, renew, commit| db
    worker -->|internal HTTP, PDF only| parser[Extractor]
    parser -->|one short-lived child| pdf[PDFium and Tesseract]
    worker -->|approved DOI or NCT ID only| public[Crossref and ClinicalTrials.gov]
    worker -.->|optional private HTTP| local[Future local model]
```

One image runs three roles. The API is the only published port. An internal [Compose network](https://docs.docker.com/reference/compose-file/networks/#internal) connects the worker to the extractor. The extractor has neither a database mount nor application or model keys. Only the worker has the model connection settings. Compose attaches a second network for the worker's permitted outbound requests. Network isolation is at the extractor boundary. The worker's source allowlist is enforced by code. Use a firewall or egress proxy as an additional control on a sensitive host.

The design targets one trusted editorial team on one machine. The application receives private manuscripts. Neither the API nor the worker runs code from a submission. The Docker services use a non-root user, read-only filesystem, private temporary storage and resource caps. Uploaded filenames are discarded. A parser crash is confined to a child process. These choices follow the [OWASP upload guidance](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html). Local non-Docker development uses a child process with the developer's host privileges and lacks container/network isolation. Use synthetic data there.

## Request, lease and failure semantics

1. Authorize access and bound multipart bytes, including chunked requests. Parse exactly one PDF and one JSON field. Validate the subject, publication status and online permission. Check the file header and end marker before enqueue. The parser performs structural checks asynchronously.
2. Generate a 32-byte random URL-safe session ID. Store its SHA-256 digest as the key. A successful transaction includes the original PDF bytes, a separate content digest, normalized metadata and UTC expiry. Send 202 only after commit. A retry after a lost response creates a new session. There is no global deduplication, listing or recovery of lost IDs.
3. A worker opens a short [immediate transaction](https://www.sqlite.org/lang_transaction.html) to claim the oldest queued or abandoned item. Each attempt receives a new private lease token. Work outside the transaction may run more than once after a crash. Stage changes, renewals and final writes require the current unexpired lease, matching token and active session. Long steps renew every third of a lease. After the default three interrupted attempts, another claim marks the abandoned item failed. Terminal input and processing errors do not auto-retry.
4. The worker checks the PDF digest on read. The extractor returns a bounded JSON representation of physical pages, text, extraction source, object fingerprints and warnings. The worker runs deterministic checks, optional public lookups, and optionally the local agent. Results are persisted atomically with the verdict. Report rendering reads the same stored JSON. An optional dependency failure is visible in the report.
5. The status progresses through `queued → extracting → checking → references → reviewing → reporting → done`. A non-recoverable step moves to `failed`. The state is `running` for the five processing stages. A reclaimed job restarts at extraction. Readiness checks database access and a recent worker heartbeat. They do not certify upstream service health.
6. Deletion cascades to the original. Expiry hides a session immediately, and the worker removes expired rows on a subsequent queue poll. A running call can finish in memory. Checkpoints prevent further publication after revocation. Neither logical deletion nor the TTL guarantees erasure from WAL pages, snapshots or operator backups. Use encrypted storage and a backup retention policy appropriate for the team.

The database uses [SQLite WAL](https://www.sqlite.org/wal.html) on a local Docker volume. Keep the API and worker on the same host. Short writes avoid a separate broker and a dual-write failure between queue and files. Only one writer can commit at a time. Start with one worker and one extractor slot. For multi-host or high-throughput ingestion, measure queue latency and storage pressure first. A later design could move claims to PostgreSQL, store immutable inputs under per-tenant object keys and give each parser its own bounded queue. Never put the WAL volume on a network share.

## Resource policy

| Budget | Default and behavior |
|---|---|
| Upload | 20 MiB PDF plus 64 KiB multipart allowance. Metadata is limited to 16 KiB. The API admits at most four concurrent submissions or comparisons, fewer if the configured maximum file size would exceed 96 MiB of combined spool space. Excess POST requests receive 503 with a retry delay. At most 50 queued or running sessions and 2,048 MiB of retained **PDF payloads**. Reserve additional capacity for reports, the WAL and backups. |
| Retention and worker | 168 hours from submission, one-second idle poll, 90-second lease, three interrupted attempts. An unavailable worker can leave accepted jobs queued. |
| PDF processing | 80 pages, 400,000 extracted characters, 800 indexed visual objects. Parse timeout 120 seconds, child CPU soft limit 60 seconds, address space 768 MiB, 8 MiB extraction response. Oversized documents fail. A skipped feature leaves a warning. |
| Image regions | Compare textures inside the first 24 distinct, eligible top-level images. Each must be at least 192 pixels on both sides. The image decoder skips sources over 12 megapixels. Retain at most one alignment per source. See the [alignment method](research.md#deliberate-limits-and-evaluation-priorities). |
| OCR | Up to eight pages with fewer than 40 native characters. Render at up to 2.5 pixels per PDF point and 2,400 pixels on the longer side. Allow 15 seconds per Tesseract call within the total extraction budget. Keep OCR only if it supplies more text. |
| Checks | Up to 5,000 supported tests per numerical rule, first 20 exhibits per screen with aggregate counts retained. Compare 2–8 distinct selected documents using one index per request. Return up to 100 matching groups with counts and first locations. |
| Public web | Up to 10 distinct identifiers per session, serial requests, seven-second HTTP timeout, 2 MiB per response. Retain 16 updates per work, prioritizing notices, and five primary outcomes per registry entry. Record omitted counts and mark limited coverage. Pause a source on rate limits, transport failure, 403 or server errors. [Crossref pool limits](https://www.crossref.org/blog/announcing-changes-to-rest-api-rate-limits/) are per client, so coordinate across workers before scaling. |
| Local review | Up to six windows of 12,000 text characters, one optional extra read per window of up to two page prefixes (4,000 characters each) and two public records. At most two model calls per window, 90-second HTTP timeout per call and 3,500 output tokens requested per call. Character bounds are not tokenizer guarantees. |

Configuration is in [the template](../.env.example) and [settings](../src/paper_eval/config.py). Lower the concurrency or individual upload size if using a smaller host. A full queue or breached PDF budget rejects intake with 503. For a 503 inspect Docker health, disk headroom and retention before retrying.

## Tool and inference boundary

Public tools run deterministically when online checks are enabled, the paper is published and the submitter opts in. The source hosts and paths are fixed. The worker sends only validated DOI or NCT IDs as path components, plus ordinary connection headers. It sends no article text to those services. The sequence of queried IDs can itself reveal reading interests. Opt out if that is sensitive. `trust_env=False` disables implicit HTTP proxies, redirects are disabled and private model credentials use a separate client. The agent may request already fetched successful records by their session-local handle. It cannot initiate a new external lookup.

**MCP decision.** The [Model Context Protocol](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) offers standardized discovery and invocation for tools shared across clients. Here one worker owns two fixed read-only integrations, the extraction boundary and a small in-memory evidence reader. The bounded JSON action works with a model server that has no native tool-calling support. Adding a general server would add discovery, transport, permission and failure handling without a second consumer. Revisit if separate applications need the same authorized repository or if a custodian offers an MCP endpoint. Preserve the identifier allowlist, access scope and call budgets at the tool boundary.

**OpenAPI decision.** [OpenAPI 3.1](https://spec.openapis.org/oas/v3.1.0.html) describes an HTTP contract. It does not define what an inference payload looks like. This service specifies a non-streaming chat-completions subset, compatible in shape with the [vLLM chat endpoint](https://docs.vllm.ai/en/latest/serving/online_serving/openai_compatible_server/). No model server or weights are in this project.

- The intake service serves its own specification at `/openapi.json`. The future provider must implement [the outbound specification](llm.openapi.json) or use a local adapter. Point `EVAL_LLM_URL` at its full POST endpoint and set `EVAL_LLM_MODEL` to a pinned model identifier. Set `EVAL_LLM_KEY` only if the provider requires a bearer token.
- The worker sends UTF-8 JSON messages, temperature zero, a JSON object response format and no streaming. It parses the first choice's `message.content` as a JSON-encoded [agent reply](agent-reply.schema.json). The inference envelope may include other fields. A truncated completion is discarded.
- The system message combines the shared and selected skills with the output contract. Untrusted page text, a bounded selection of automated leads and available record handles travel in the user message. The client never needs to send a title or author to select a skill. Extracted text can still contain identifying material. Only configure an approved private endpoint with suitable logging and retention controls. This is an operator trust boundary.
- An `inspect` action can request more local evidence once. A `finish` response must address all nine criteria exactly once. The first two cannot be skipped as inapplicable. Both positive and negative assessed claims require contiguous quotations in the supplied pages. Unresolved observations also require an alternative and next check. If any row fails validation, the window is discarded. Any missing window or applicable criterion left untestable across the paper limits the review. The worker never forwards arbitrary actions or lets the model set the verdict. Quotation matching proves the words were present. Reviewers must check interpretation and overlooked contrary evidence.
- These controls follow the [OWASP prompt injection guidance](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html). Model narratives remain untrusted. The Markdown output is a private attachment. Sanitize it before rendering in any future UI.

## Future model commissioning

See the [model commissioning plan](model-plan.md) for the host inventory, candidate Qwen configurations, weight and cache estimates, storage constraint, token budgets and acceptance tests. Use synthetic documents first. Pin weights, quantization, tokenizer, serving version and decoding defaults alongside benchmark results.

Keep inference on a private network with internet access disabled for the model. On Linux, the worker has a `host.docker.internal` gateway mapping. A host process must be reachable from that bridge and restricted from public ingress. A future model container can instead share a dedicated private network with the worker. Verify failures and offline operation, then use the [held-out evaluation plan](../PRD.md#later-validation-plan). If a second model is added, use separated contexts, compare evidence rather than votes and record disagreements. Roll back by clearing the model settings and recreating the worker.

## Operational checks

- Keep access logging disabled or redact session paths in proxies and tracing. Only the health endpoints and machine-readable API description are public when a deployment key is set. A key is shared by a trusted team. Add identity-based access, rate limiting, TLS and tenant isolation before exposing the service beyond loopback.
- Use `docker compose ps` and `docker compose logs --tail 50` from `eval/`. The worker logs failure classes without prompts or exception bodies. Keep `.env`, session IDs, reports and expanded Compose configuration out of issue trackers.
- Before upgrading the schema, stop intake, let active jobs finish and use a protected, consistent SQLite backup that includes committed WAL data. Verify a restore privately. Version 1 initializes empty storage automatically. An incompatible schema change requires a migration.
- Use `docker compose down` to stop while keeping the named volume. Removing the volume discards retained sessions. Expiry cleanup pauses while the worker is stopped.
