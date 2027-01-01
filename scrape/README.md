# Indonesia-linked retrieval pilot

Start with the [server handoff](../handoff/README.md). These historical trial tools handle open-access material, create no public links and send no review messages. Run from **scrape/**. The collector is a trial implementation with hard-coded bounds. Keep the completed run's ledgers, object inventory and source snapshots together. Do not start another scrape to analyze the archive.

## Analyze a completed archive

Linux x86-64, Python 3.12 via uv, Docker, and an archive containing objects.jsonl and raw/ are required. The trial archive is private. The environment reads no model credentials. Docker only needs its pinned Python base image and local dependencies.

```bash
umask 077
uv sync --locked --python 3.12
.venv/bin/python -I -m pytest -q
export CORPUS=/data/zhillan/kap-ka-trial-20261231
mkdir -p run
export ANALYSIS="$(mktemp -d "$PWD/run/replay-XXXXXXXX")"
# Verify this against the separately recorded hash in the private retrieval report.
TRUSTED_ROOT=9763c147ccb83d6f53f47159923f9cc489ba7c3347fe5dd481128d3c2ddca937
.venv/bin/python src/export.py verify "$CORPUS" "$TRUSTED_ROOT"
./isolate.sh profile_docs.py
.venv/bin/python src/frame.py > "$ANALYSIS/frame.txt"
.venv/bin/python src/summary.py
.venv/bin/python src/scenarios.py
./isolate.sh rights.py
./isolate.sh concordance.py
./isolate.sh screen.py
./isolate.sh visible.py
./isolate.sh triage.py
./isolate.sh plates.py
# Optional when the original private run/analysis is also present
.venv/bin/python src/compare_runs.py run/analysis "$ANALYSIS"
```

`summary.py` also requires the two tracked catalogue files in handoff/docs/. `next_sample.py` regenerates the planning CSV in handoff/planning/ without network access. Profiling stores a compressed native-text and placement cache under `$ANALYSIS/pages/` keyed by PDF hash. Use an empty cache to benchmark a new parser. The container sees the evidence read-only, has no network and can write only to the selected output directory within run/ and temporary space. With ANALYSIS unset the default is run/analysis. The screening files include excerpts. Keep them private. The 14-character ID is a PDF hash prefix, so it is pseudonymous and can be joined to objects.jsonl. Never use these files as a public list.

The source archive must contain exactly the manifest and the files it names. Do not store notes or derivatives there. Check the root hash stored on an independent system. `compare_runs.py` compares parsed content including individual page records, excluding CPU measurements and gzip header metadata. It also checks nine downstream files by SHA-256. A changed parser or dependency can legitimately yield different results. Preserve prior outputs.

## Recheck the private observations

These commands assume the local trial's private `run/analysis` or an unpacked companion bundle and the fresh output directory from the preceding section. The case inputs contain exact hashes, hand-transcribed values, box coordinates, a separate reviewer selection and eight reference images. The script verifies the NLM media link, file checksum and corresponding JATS figure. The external December workbook is a separate research example. The replay does not re-query any external service.

```bash
original="$PWD/run/analysis"
cp -R "$original/desk.json" "$original/reader-spec.json" "$original/checks" "$ANALYSIS/"
./isolate.sh replay.py
./isolate.sh packets.py
cmp "$original/replay.json" "$ANALYSIS/replay.json"
cmp "$original/reader-receipts.json" "$ANALYSIS/reader-receipts.json"
.venv/bin/python src/published_check.py "$original/check.xlsx"
```

For any one item, substitute the hash prefix from the private review, then use `./isolate.sh evidence.py "$prefix" --metadata` for original keys, `--table 3` for the third XML table wrapper, `--page 1 --render` for a page image or `--search 'pattern'` for native text. `./isolate.sh second_read.py "${prefix}:1,2"` uses PDFium to render both pages and extract text independently. Inspect the printed page and the chart or table headings. A matching token alone cannot establish row alignment.

Only `readers/<random code>/READ.md` and its accompanying exhibits are intended for an authorized independent first read. The mapping file, parent hashes, full pages, results and scores remain with the custodian. Text, references and subject matter may still reveal identity. Permission, conflict, version and attribution checks precede any transfer. `notices.py` is a separate optional online Crossref lookup by DOI. It stores a dated subset of the response and should be run in new output space for a fresh status check.

## Recheck the validation studies offline

The same fresh ANALYSIS directory must already contain the profile, rights, visible-pair, numerical and desk files. The first block reuses the original public notice snapshots and manual labels. Keep `--fetch-once` off. The second block checks the stored PDF benchmark and draws a reproducible visual sample. Neither block starts the evaluation service.

```bash
cp -R "$original/status" "$original/notices" "$ANALYSIS/"
./isolate.sh notice_audit.py
./isolate.sh notice_metrics.py
cmp "$original/status/overlap.json" "$ANALYSIS/status/overlap.json"

mkdir "$ANALYSIS/baseline"
cp "$original/baseline/checks.jsonl" "$ANALYSIS/baseline/"
./isolate.sh baseline_stats.py
./isolate.sh spotcheck.py
cmp "$original/baseline/summary.json" "$ANALYSIS/baseline/summary.json"
cmp "$original/baseline/spot/selection.json" "$ANALYSIS/baseline/spot/selection.json"
cp "$original/baseline/spot/labels.csv" "$ANALYSIS/baseline/spot/"
./isolate.sh row_geometry.py
./isolate.sh pixel_check.py 1.5
./isolate.sh pixel_check.py 2.0
./isolate.sh layout_stats.py
cmp "$original/baseline/routing.jsonl" "$ANALYSIS/baseline/routing.jsonl"
```

The pixel checks compare in-memory renderings with and without the digit-bearing text objects and verify restoration. No new PDFs are written. Treat an unchanged rendering as a reason for layout review. Only the first two anchors of each saved alert are compared. The scripts preserve missing matches and route ties for review.

To actually rerun the project's deterministic PDF checks, **replace** the mkdir and cp steps for baseline with the command below. It requires an installed image containing the matching paper_eval package, as identified in baseline/modules.json. Docker refuses to pull. The image ID was local to this host. The comparison runs with no network, queue, credentials, OCR or model, using a fresh PDFium subprocess per paper. Elapsed times and resource-limit failures can differ. Compare the locations of observations as well as document IDs.

```bash
EVAL_IMAGE="$(cat "$original/baseline/image.txt")" ./baseline.sh
```

## Reproduce acquisition on a fresh trial only

Recheck rights, site terms, host health, the allowlist and disk space before any new run. Live indexes change. For exact reanalysis use the original frozen files. Use a fresh working copy with no existing run/ or S3 state. The collector does not support parallel independent copies sharing a budget.

```bash
umask 077
unset CORPUS ANALYSIS
mkdir -m 700 run
uv sync --locked --python 3.12
../s3/start.sh
# Once ready, verify signed access.
.venv/bin/python src/store.py
.venv/bin/python src/pmc.py >run/pmc.log 2>&1 &
pmc_pid=$!
.venv/bin/python src/ojs.py >run/ojs.log 2>&1 &
ojs_pid=$!
wait "$pmc_pid"
wait "$ojs_pid"
# Only after both exit successfully and the results have been inspected
.venv/bin/python src/export.py final
./isolate.sh profile_docs.py
CORPUS="$PWD/run/stage" ANALYSIS="$PWD/run/analysis" .venv/bin/python src/summary.py
```

`export.py stage` may be used for an interim, unsealed read of committed objects. Final requires idle collectors, reconciles SQLite with paginated LIST, re-reads S3 in full and creates SHA256SUMS. Retain the printed root hash separately. The one-off `archive.sh ROOT_HASH` refuses to replace the dated trial destination. For a future run choose a different private path in that script. Verify the destination before stopping S3 with `../s3/stop.sh`. Do not delete storage on a failed check.

## Failure semantics

- The two local SQLite ledgers reserve up to 13.6 GB for PMC including discovery and 0.95 GB for OJS, measured as bounded response bodies. No transfer-meter claim is made about headers, TLS, TCP buffering, code downloads or internal reads. Reservations are made before sending. A crashed process leaves its open reservation charged. A second writer in the same lane cannot take the lock.
- The saved Europe PMC cursor pages determine the order. Re-running a lane with its own database and intact S3 state skips terminal refs. A partial article can be re-read within budget. Changed bytes in an existing ref/role fail closed. Reconcile interrupted fetches, uncommitted keys and new versions explicitly before a final seal. A budget cap never authorizes clearing the old ledger.
- Cached robots files and issue pages are intended for this one short run. Refresh permissions before later use. Terminal skips are retained, not retried by default. Automatic retry is limited to selected transport failures. Failed or denied hosts require review.
- The first OJS pass on 31 December stopped at redirects. The checked-in implementation incorporates the same-host issue redirect fix. The old and new attempts are preserved in the trial fetch history. New live runs will not reproduce those exact request counts.
- Never execute scripts or macros from a paper. Do not forward documents to a model or publisher automatically. Rights, access restrictions, corrections, cohorts and declared controls must be checked by a reviewer before any escalation.
