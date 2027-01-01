# New server handoff · 1 January 2027

The owner has purchased a server and configured S3 there. Start by inspecting that deployment. Preserve its existing objects, policies, volumes and credentials. The December local experiment is complete. The full retrieval has not started. The next objective is to validate the provisioned endpoint and build the production ingestion path for Indonesia-linked publications.

## First session

Use Linux, Python 3.12 and uv. The trial's isolated PDF workers also require Docker and currently target x86-64. From the repository root, check the branch, architecture, available storage, memory and existing services before deciding worker counts. Keep credentials out of logs.

```bash
git status -sb
uname -m
df -h .
cd scrape
umask 077
uv sync --locked --python 3.12
.venv/bin/python -I -m pytest -q
.venv/bin/python src/server_s3.py --help
```

Use the existing service configuration to set KAPKA_S3_ENDPOINT (HTTPS origin, or loopback HTTP for a server-local endpoint), KAPKA_S3_BUCKET (existing private bucket), KAPKA_S3_REGION (signing region) and optionally KAPKA_S3_STYLE (path by default or virtual). Use boto3's standard credential chain, such as a workload role or AWS_PROFILE. For a private CA set AWS_CA_BUNDLE. No dotenv loader is involved. Do not print credentials or send them to a model.

From scrape/, run `.venv/bin/python src/server_s3.py` for a signed HeadBucket only. If authorized to write test objects, use `.venv/bin/python src/server_s3.py --write-test` against a designated test bucket. It writes a random 4 KiB object, expects conditional replacement to fail with 412, verifies full and range reads and checks LIST. It leaves its unique kapka-probes/ key for lifecycle expiry. A successful probe establishes only these capabilities. Separately verify public access denial, permissions, multipart interruption, independent restore, inventory, version recovery and cost per the [plan](planning/SCRAPING_PLAN.md). The endpoint was unavailable on the original development host.

## First engineering tasks

1. Inventory the server and confirm how storage is backed up. A single server with its own S3 service still needs a separate recovery copy. Check applicable region, licence, storage and traffic constraints. Use [trial EDA](reports/RETRIEVAL.md) for sizing. Historical provider quotes are background.
2. Use [server_s3.connect](../scrape/src/server_s3.py) for the new adapter. The [trial collector](../scrape/src/acquire.py) still imports a socket-only client with fixed budgets. Its export assumes an exclusive bucket and stages every object on local disk. Never point that implementation at a shared or multi-TB bucket. Build scoped inventory, durable reservations, version-aware leases, conditional writes, streaming checksum verification, manifest snapshots and interrupted-run recovery. Exercise those paths with synthetic fixtures before ingesting papers.
3. Reconcile authorized prior manifests if available. The [catalogue](docs/JOURNAL_CATALOG.csv) is discovery input. Verify origins, permissions and aliases before requests. One invalid email URL and host were replaced by dashes in the tracked CSV/TXT pair. There are 5,143 remaining host strings. The [60-host sample](planning/NEXT_SAMPLE.csv) has the original selections with one smaller S5 candidate pool. Regenerate offline with `.venv/bin/python src/next_sample.py`. The plan records historical counts before cleaning.
4. The proposed next validation ceiling is 100 decimal GB, pending the owner's scope and budget. Reserve 50 GB for local journals, 25 for structured records, 10 for licensed aggregate supplements and figures, 10 for oversized items and 5 for discovery, status and retries. Keep deficits visible. Measure yield by host and year, rights, latency, parser failures and reviewer capacity before expanding. The 3.5 TB estimate is provisional.
5. Read [trial lessons](reports/LESSONS.md), [review strategy](reports/STRATEGY.md), [December public audit research](reports/DECEMBER_AUDITS.md) and the [blank review form](reports/REVIEW_FORM.md). The [evaluation service](../eval/README.md) and [subject protocols](../eval/src/paper_eval/skills/) are separate from the retrieval scripts. The owner prefers Astra for exploratory review. Keep independent expert adjudication separate.

## Private material on the original host

Git carries code, planning inputs and sanitized context. The original host retains two owner-only directories under /data/zhillan. Neither is required for a new server preflight. A Git pull does not transfer them. Preserve these SHA-256 values for each directory's SHA256SUMS file.

| Directory | Manifest digest |
|---|---|
| kap-ka-trial-20261231 | `9763c147ccb83d6f53f47159923f9cc489ba7c3347fe5dd481128d3c2ddca937` |
| kap-ka-trial-20261231-review | `6442414cc8c0461d1d46bbb7b02809ac07cf6e263644a47315452f1165a90088` |

If exact replay is needed, arrange an authorized private transfer separately. Verify both manifest digests before trusting the contents. Follow [archive verification](../scrape/README.md) for the source directory. For the companion, run `sha256sum --check SHA256SUMS` inside its directory and follow its README in an empty private directory. It includes the original tooling and confidential reports under ops/sprint-001, including the original catalogue. Keep that snapshot separate from this checkout. No need to recrawl missing trial evidence.
