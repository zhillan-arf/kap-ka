# Sprint 001 · Paper evaluation backend

## Decision

Build a private editorial screening service under `eval/`. A reviewer submits one PDF and its subject, receives a session ID immediately after durable acceptance and comes back for a reproducible report. The central product question is **which claims warrant a closer look, why, and what evidence would resolve them?**

The checker can identify a numerical inconsistency, a potentially shared figure or a publication notice. An editor assesses the reliability of the particular claim and decides whether further review is warranted. Investigating a person's conduct requires an authorized process. Every output preserves that distinction.

[Research and design rationale](docs/research.md) · [Architecture and deployment](docs/architecture.md) · [Run and call the API](README.md) · [Model plan](docs/model-plan.md) · [Future inference contract](docs/llm.openapi.json)

## Scope and acceptance

| User outcome | Delivery in this sprint | How to verify |
|---|---|---|
| Start work on a paper | Multipart PDF and JSON metadata. Subject must be biology, economics, education, medicine, physics, psychology or sociology. Optional title, version, language, publication status and DOI. | `tests/test_api.py` covers validation, seven protocols, capacity and privacy. |
| Leave and return | A 202 response contains a random session ID. Poll queued, running, completed or failed. Expiration and deletion revoke access. | `tests/test_store.py` covers contention, expiry, restart and late writers. |
| Inspect a result without inference | Extract text and figure features, run numerical and duplication screens, optionally consult public records. Save checks, reasons, proposed evidence requests and limitations. | `tests/test_extraction.py`, `tests/test_checks.py` and `tests/test_references.py` use synthetic or simulated evidence. |
| Apply a subject protocol | A local review agent loads the common skill and one nine-criterion subject skill. Its optional evidence read is bounded. Exact page quotations and record IDs are checked in code. | `tests/test_agent.py` exercises the HTTP contract with simulated completions. A real model is deliberately deferred. |
| Compare related documents | A separate request joins the fingerprints of 2–8 explicitly selected completed sessions. No global search or publication of results. | `tests/test_compare.py` covers scaling, reordering, unrelated documents, duplicate inputs and revoked access. |
| Act on the result | JSON for downstream systems and a private Markdown report for editors. A finding contains evidence, impact, a competing explanation and the next check. | Run the Compose smoke checks in the [quick start](README.md). |
| Prepare the later evaluation | Keep the original articles, primary reports, notice metadata, checksums, investigation analysis and claim targets outside version control and runtime. | On the collection host, run `cd cases && sha256sum -c SHA256SUMS`. Do not score these cases until the model phase. |

A submitted manuscript stays offline except for the approved local inference endpoint. Only a published paper with explicit online permission and deployment support can use public metadata lookups. The API does not send emails, run manuscript code, expose originals for download, crawl arbitrary links or make editorial decisions. The journal catalogue is a sampling resource. It is never a reputation feature.

## Verdict policy

Processing state and editorial triage are independent. `completed` means a report is saved. Optional checks can be unavailable or incomplete. A corrupt, encrypted or over-budget PDF that cannot be extracted results in `failed` with a stable error code. A scan that yields sparse or no text gets a limited report so the reviewer sees the coverage gap.

| First applicable condition | Verdict | Next editorial step |
|---|---|---|
| At least one recorded candidate, even with partial coverage | `review_required` | Inspect its source and strongest benign explanation. Reproduce the decisive comparison. |
| No candidates and required subject review skipped, incomplete or failed, or other checks incomplete | `insufficient_evidence` | Resolve missing evidence, extraction or model coverage. |
| No candidates in the checks performed and sufficient coverage under the implemented policy | `no_flags_in_scope` | Continue ordinary editorial review. This offers no certification. |

A local model may describe an unresolved discrepancy and propose an impact. It cannot approve the paper or clear a deterministic flag. There is no numeric fraud score. The report always has `human_review_required=true` and `conduct=not_assessed`. Preserve contrary evidence and justified exclusions. The editor handles urgent risks, conflicts, author replies, independent review, policy decisions, referrals, appeals and signed closure outside the service.

## Delivery sequence and dependencies

| Phase | Implementation and dependency | Exit condition |
|---|---|---|
| 1 · Evidence and protocol | Review `ops/sprint-001/docs`, trace each subject to a versioned skill, decide the boundary between observations and conduct. | Seven distinct routes with nine criteria each and a reproducible skill digest. |
| 2 · Durable intake | Bound multipart uploads and record the original bytes, digest, metadata and expiry in a single transaction. Add polling, deletion, backpressure and fenced worker claims. | No result before commit. Reclaimed or deleted work cannot publish stale results. |
| 3 · Checking | Isolate PDF parsing, add OCR fallback and numerical, figure, reference and comparison tools. Record skipped work. | Positive and negative controls with inspectable evidence. Unknown records remain unknown. |
| 4 · Agent and reports | Define the external model contract, validate its evidence, derive the verdict in code and render two views of the same stored result. | Simulated valid responses, errors, truncation, malicious instructions and missing anchors covered. |
| 5 · Deployment | Ship one image with three roles. Exercise the local API, asynchronous work, public lookups and persistent storage. | A fresh Compose deployment works without `ops/`, case files or model infrastructure. |
| 6 · Local model, later | Select a model and serving stack after hardware inventory. Use the contract, measure context and throughput, then run the controlled evaluation below. | A separate decision supported by latency, grounding, false positives and review burden. No weights or inference service are part of sprint 001. |

## Sprint verification on 29 December 2026

The [verification commands](README.md#develop-and-verify) passed with the locked Python 3.12 environment. The offline suite completed 226 tests with 94% statement coverage measured by pytest-cov. Both OpenAPI 3.1 documents validated, and the protected intake contract matched the deployed API.

| Exercise | Observed result |
|---|---|
| Seven synthetic documents, one per subject | Seven distinct nine-criterion protocols. The Indonesian scan used OCR. All seven flag-free documents returned `insufficient_evidence` without inference. |
| Synthetic PDF with five planted inconsistencies | The offline smoke test located the proportion, integer SD, test probability, 95% interval and repeated image regions. The opt-in run resolved two DOIs and one trial ID, adding a notice for the known retracted reference. |
| Disposable Compose project | Two jobs submitted while the worker was stopped finished after restart. A second restart preserved both reports. A rescaled numeric row matched across the two sessions. The test removed the disposable volume. |
| Isolation and cleanup | The extractor had no default network route, application keys or session data. Test sessions were deleted. Both the session and original-file tables were empty after the runs. |
| Private collection | Eleven unchanged downloads verified by SHA-256. Five paper identifiers checked against three retraction notices. Ten claim targets and 24 Bell Labs allegations indexed separately. |

These results cover software behavior on controlled inputs. Model quality and accuracy on the historical collection remain unmeasured. Model responses in the suite use simulated HTTP exchanges. No model server or weights were installed.

## Later validation plan

1. **Freeze a reference set.** Have two qualified reviewers mark claims, page locations, admissible comparison evidence, legitimate reuse, alternatives and dependencies before reviewing model output. Include clean controls and honest errors across all seven subjects, English and Indonesian, scans and born-digital layouts. Group translations, preprints and close versions before splitting. Preserve disagreements.
2. **Separate retrieval from detection.** Prepare visually verified, de-identified working copies outside the service. Remove author, venue, title, DOI, metadata, retraction banners, appended notices and adjacent articles without changing the scientific exhibit. Preserve the original and a page map. Start offline. Keep the answer key and case papers out of training and prompts. Then run a separate metadata experiment on unmasked public copies. Famous-case memorization remains a risk.
3. **Use matched comparisons.** Evaluate deterministic checks alone, the same checks with a local model, and separately authorized comparisons of related papers. Freeze versions and context limits. Compare model candidates at the same budget using independent contexts. Have a second reviewer reproduce high-impact findings and sample negative cases.
4. **Score by evidence access.** Count a hit only with the right mechanism and location. If the decisive data were external, score abstention and the quality of the verification request. Count correlated exhibits once. Measure precision among adjudicated flags, recall of PDF-visible leads, unsupported flags per control, grounding rejection rate, abstention, OCR coverage and review minutes. Report denominators and uncertainty by subject and document type. Record median and p95 queue, extraction and inference time, peak memory and cost per page.
5. **Release conservatively.** Block deployment on private data egress, invented citations accepted as evidence, leaked credentials, silent evidence loss or any automatic conduct finding. Establish quantitative thresholds with editors using a pilot and the cost of each error before opening a held-out split. Five retracted articles alone cannot estimate real-world accuracy.

## Boundaries for later sprints

A large corpus index, phrase-level plagiarism search, native data or code replay, authenticated editorial teams, panel segmentation, statistical support for complex designs, blinded independent model consensus and institutional case management each require separate evidence, access policy or validation. Keep `scrape/` and `web/` independent until their interfaces are specified.
