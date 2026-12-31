# Kap-ka Eval

Submit a PDF, poll its session and retrieve an evidence-backed editorial screen. Sprint 001 supports biology, economics, education, medicine, physics, psychology and sociology. The API, queue, PDF tools and reports work without a model. The local agent activates when an approved inference endpoint is configured.

[Product requirements and delivery plan](PRD.md) · [Research](docs/research.md) · [Architecture and operations](docs/architecture.md) · [API contract](docs/api.openapi.json) · [Model contract](docs/llm.openapi.json)

## Start on one host

Run these commands from `eval/`. Use Docker Engine with Compose v2 and Python 3 for the one-time settings helper.

```bash
test -f .env || python3 scripts/init_env.py
docker compose up --build -d --wait
curl -fsS http://127.0.0.1:8010/health/ready
```

The helper creates a private `.env` with a random bearer key. It leaves existing settings alone. Compose binds the API to loopback. A blank key disables the deployment-wide credential. Protect the session ID in either case. Health checks and [the running API specification](http://127.0.0.1:8010/openapi.json) work without a key.

With [uv](https://docs.astral.sh/uv/) installed, exercise the stack using an in-memory synthetic PDF. Each command checks the verdict, both report formats and deletion. The second sends two public DOIs to Crossref and one trial ID to ClinicalTrials.gov. One DOI is a [known retracted article](https://pubmed.ncbi.nlm.nih.gov/32450107/) outside the held-out collection. This tests notice retrieval only.

```bash
uv sync --locked
uv run --locked python -I scripts/smoke.py
uv run --locked python -I scripts/smoke.py --online
```

After building the image, run `uv run --locked python -I scripts/check_restarts.py` to exercise queued and completed sessions across restarts, then compare two synthetic papers. This uses a separate Compose project, random local port and temporary volume. The test removes its own project and volume on exit.

## Submit and retrieve a paper

The example uses Bash, curl and Python. Replace `paper.pdf` with a local document you are authorized to process. The default submission makes no public lookups. Use a trusted terminal and keep the response, report and session URL private.

```bash
umask 077
source .env
base="http://127.0.0.1:${EVAL_PORT:-8010}"
auth=(-H "Authorization: Bearer $EVAL_API_KEY")
curl -fsS "${auth[@]}" "$base/v1/subjects"

submission=$(curl -fsS "${auth[@]}" "$base/v1/sessions" \
  -F 'file=@paper.pdf;type=application/pdf' \
  -F 'metadata={"subject":"physics","version":"submission-1","language":"en"}')
sid=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["session_id"])' <<<"$submission")
session="$base/v1/sessions/$sid"
echo "$submission"

while true; do
  result=$(curl -fsS "${auth[@]}" "$session") || break
  state=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["state"])' <<<"$result") || break
  case "$state" in
    completed)
      curl -fsS "${auth[@]}" "$session/report" -o report.json
      curl -fsS "${auth[@]}" "$session/report.md" -o report.md
      break ;;
    failed) echo "$result"; break ;;
  esac
  sleep 2
done
```

A completed report includes the original byte count and SHA-256, physical page coverage, tool and skill versions, checks with negative and skipped results, evidence locations, competing explanations, public record provenance and review limitations. PDF boxes use points in left, bottom, right, top order. Text offsets are zero-based in normalized page text. Page and line numbers start at one.

For a `regions` finding, the two PDF boxes locate matching texture within a placed image. The transform maps the first region to the second in the reduced grayscale grid, with the origin at top left and y increasing downward. Rotate about the origin first, then add the pixel translation. Inspect the source figure, caption, masks and any disclosed reuse. These are candidate matches.

The JSON field `stage_ms` measures elapsed time in the four processing stages before final report assembly. It excludes queueing and the final write. Each page has a SHA-256 of its normalized UTF-8 text. A configured model review also records the system prompt digest. The verdict stays limited if an applicable criterion cannot be checked in any window.

| HTTP operation | Purpose |
|---|---|
| `GET /health/live` and `GET /health/ready` | Process health and recent worker heartbeat |
| `GET /v1/subjects` | Enumerate subjects, criteria and protocol digests |
| `POST /v1/sessions` | Enqueue one file with a metadata string. Returns 202, a session ID, `Location` and `Retry-After`. |
| `GET /v1/sessions/{id}` | Inspect state, stage, attempts, expiry, verdict or error |
| `GET /v1/sessions/{id}/report` | Retrieve the stored JSON report |
| `GET /v1/sessions/{id}/report.md` | Download a confidential editorial report |
| `DELETE /v1/sessions/{id}` | Revoke the session and delete its stored input and result. Returns 204. |
| `POST /v1/comparisons` | Join fingerprints across explicitly selected completed sessions. Body is JSON, e.g. `{"session_ids":["<first-id>","<second-id>"]}`. The response does not contain session IDs. |

### Metadata

Send one multipart field named `metadata` containing a JSON string. Only `subject` is required. Unknown keys are rejected. `language` is one of `en`, `id` or `other`. The OCR language packs are a deployment setting. A published article with explicitly authorized identifier lookups can use the following example.

```json
{
  "subject": "medicine",
  "publication_status": "published",
  "allow_online": true,
  "language": "id",
  "version": "version of record",
  "title": "Illustrative study"
}
```

Add `doi` as a bare identifier when known. `publication_status` defaults to `submitted`, and `allow_online` defaults to false. Online checks require all three conditions described in [the data policy](docs/architecture.md#tool-and-inference-boundary). The worker sends DOIs and trial IDs only. Titles, summaries and even the list of papers cited can be sensitive. For fully offline operation set `EVAL_WEB_ENABLED=false` in `.env` and leave the local model settings empty or use an approved isolated endpoint.

### Interpret a response

- **`review_required`** means follow up on a specific candidate. The presence of an update to a cited work calls for context, even if a paper cites that work critically.
- **`insufficient_evidence`** means coverage is incomplete. This includes a flag-free run without the model.
- **`no_flags_in_scope`** means the implemented checks found no candidates within their scope. It is not an acceptance recommendation.

Missing or expired sessions return 404. A report requested before completion or after failure returns 409. Check `error` on the session for invalid or encrypted PDFs, limits and processing failures. A malformed request returns 400, unsupported media 415, oversized uploads 413 and invalid metadata or PDF envelopes 422. An invalid credential returns 401. Capacity or storage issues return 503. The [runbook](docs/architecture.md#resource-policy) lists limits and expiry behavior.

## Attach a model later

Set `EVAL_LLM_URL` to the complete private POST endpoint, `EVAL_LLM_MODEL` to the served model ID, and optionally `EVAL_LLM_KEY`. Run `docker compose up -d --wait` again. Both URL and model ID are required together. No weights are downloaded and no model process is launched. Existing reports remain snapshots. Submit a fresh session when changing model settings.

The [outbound OpenAPI](docs/llm.openapi.json) defines a small chat-completions contract. The first choice must contain a JSON string matching [the agent reply schema](docs/agent-reply.schema.json) and the runtime grounding constraints. See the [model plan](docs/model-plan.md) for the proposed Qwen comparison, capacity estimates and release tests.

## Develop and verify

Use Linux and Python 3.12. The Docker build includes English and Indonesian Tesseract. Local OCR tests require the `tesseract` executable and English language data. The suite otherwise runs offline once dependencies are installed.

```bash
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked python -I -m mypy
uv run --locked python -I -m pytest -q
docker compose config --quiet
```

Regenerate the checked-in API and model contracts after changing the wire types with `uv run --locked python -I scripts/export_contracts.py`. The static API contract describes a bearer-protected deployment. Production-like verification uses Compose. For local debugging on trusted fixtures only, run these in separate terminals from this directory. The bare processes inherit exported `EVAL_*` variables. They do not automatically read the Compose `.env` file.

```bash
uv run --locked python -I -m paper_eval.worker
uv run --locked python -I -m uvicorn paper_eval.api:create_app --factory --host 127.0.0.1 --port 8010 --no-access-log
```

The historical benchmark is deliberately absent from Git, Docker images, tests and prompts. On the collection host open `cases/ANALYSIS.md` and `cases/manifest.json`. Verify downloads there with `sha256sum -c SHA256SUMS`. Keep those originals out of smoke tests and prompts until the planned model evaluation.
