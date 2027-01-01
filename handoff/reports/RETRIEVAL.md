# Trial retrieval and exploratory analysis

31 December 2026 UTC • [Two-phase plan](../planning/SCRAPING_PLAN.md) • [Code and replay](../../scrape/README.md)

**Outcome.** The two collectors issued 19,838 GET attempts and stored 13,411,351,597 unique source bytes in 15,827 objects. That is 13.41 decimal GB (12.49 GiB), above the 10 GB working goal and below 15 GB. They recorded 13,673,381,470 budget bytes including discovery, rejects, reservations for failed transfers and redirects. The two totals describe different stages. The portable archive adds discovery records and logs. The trial never needed cloud credentials.

| Asset | PMC route | Direct journal route |
|---|---:|---:|
| PDF | 5,233 · 12,654,190,331 B | 64 · 85,589,785 B |
| JATS | 5,233 · 657,540,356 B | — |
| JSON metadata | 5,233 · 7,461,690 B | — |
| HTML landing | — | 64 · 6,569,435 B |
| Accepted bytes | 13,319,192,377 | 92,159,220 |
| Requests / budget bytes | 19,483 / 13,563,103,329 | 355 / 110,278,141 |
| UTC first request to last disposition | 07:54:07–08:27:54 | 07:55:19–08:12:22 |
| Effective saved MB/s including discovery and pacing | 6.57 | 0.090 |
| Accepted PDF GET median / p95 / max seconds | 1.09 / 6.43 / 54.22 | 0.74 / 3.10 / 4.88 |

The lanes overlapped. The counts measure application response bodies and reservations. A header-only size rejection closes the stream and charges a small allowance. Interrupted body reads conservatively keep the full reservation. The trial had 450 MB of additional headroom outside the lane caps for small exploratory requests. Software installation, local S3 operations, file copies and working files do not count toward retrieved document volume. Separate reference checks include eight CC BY figure JPEGs totaling 655,132 bytes, one public cancer-audit workbook of 25,983 bytes and small web and bibliographic lookups. These sit outside the corpus. Their sizes fit comfortably within the remaining allowance. There is no byte-exact network capture including web searches, headers, TLS or buffering.

After freezing the archive, the [notice audit](LESSONS.md) added 907,365 bytes of successful NLM reference responses and 367,117 bytes of Europe PMC metadata. Even replacing those NLM bodies with their full 28,350,000 bytes of reservations, and including the eight figure references, workbook and Europe PMC notice metadata, gives 13,702,779,702 bytes before the other small lookups. Reference checks are separate from article yield.

## Selection and flow

I used the source order in the sprint notes with two controlled routes. The Europe PMC query in the plan returned 19,602 distinct PMCIDs, of which 19,571 survived the abstract filter. I ordered identifiers by a reproducible hash and took a byte-limited prefix. Eligibility was determined before analysis. The structured sample requires an Indonesia affiliation token and an open research article with paired files. Direct journal selection was purposive. The trial does not estimate error prevalence, national output or the fraction of Indonesian journals that allow automated retrieval.

**Data credit.** NIH NLM NCBI PubMed Central (PMC) Article Datasets, full-text biomedical and life sciences articles on AWS, accessed 31 December 2026 via the [NLM open-data collection](https://registry.opendata.aws/ncbi-pmc/), with [Europe PMC](https://europepmc.org/) discovery. The journal PDFs come from the publishers named in the retained landing pages. Preserve article authorship, licence and source links when permitted material is reused. Machine-readable labels are screening evidence. Review rights of embedded content before transfer, redistribution or training.

### Structured route

Of 7,153 candidates attempted, 5,233 (73.16%) produced complete packages. Another 1,791 were other article types including 837 reviews, 365 case reports and 51 corrections. The remainder were 88 licence failures, 13 status exclusions, two missing PDFs, three HTTP failures and 23 oversized PDFs. Six metadata connection failures were retried. The search needed 21 calls including a terminal page. A positive search filter did not assure eligibility. The collector requested only version .1, never inferred latest status and did not retain skipped papers for later scientific assessment. A production notice feed has to run separately.

All accepted XML and PDF bytes matched the publisher-distribution checksums recorded in the corresponding NLM JSON. Of the accepted packages, 5,211 were labelled CC BY and 22 CC0. The direct route found 49 BY-SA and 15 BY page signals. SHA-256 deduplication saved no space within this selected set. We had already selected unique PMCIDs and disjoint routes. Never assume the same duplicate rate after adding repository copies and multiple languages.

**Licence reconciliation.** [Checking the JATS article permissions](../../scrape/src/rights.py) including NISO license_ref yielded a recognized matching family in 5,232 of 5,233 files. Six records included a noncanonical or extra URL, one of which repeated a path segment and had no recognized alternative. Keep the full grant, including any additional terms. All 64 OJS pages had a rel=license link or named rights metadata. Only 41 PDFs contained one of three simple CC markers on the first or last page. This is evidence about parsing coverage. A parser miss does not revoke a grant, and a footer alone does not authorize later processing. Require a purpose-specific rights review when moving from private study to hosted access.

### What the journal route taught us

Eight hosts and 29 configured journal slugs yielded 21 current-issue HTML responses. The first pass exposed a redirect problem. I retried eligible sites with a constrained same-host issue resolver and a fresh permission check for each path. Results below count actual requests including the first pass. A 200 response alone did not qualify a file.

| Step | Observation | Decision |
|---|---|---|
| Host policy | Seven robots responses and one 404. One usage signal required manual review. Two hosts later returned 500 at issue or article level. | Pause these hosts. Use per-host state and a terms queue. Do not bypass errors. |
| Discovery | 50 issue redirects, 21 issue successes, one issue 500. Landing requests returned 208 successes, one disconnect and one 500. | Normalize issue paths and approved aliases. Preserve final URL and source journal independently. |
| Eligibility | 35 pages lacked a recognized CC link, 67 had a noncommercial family alone and 26 had mixed detected families. Eleven lacked a citation PDF tag, two lacked a usable DOI. | The trial allowed a single BY or BY-SA family detected on the page. Review actual article-level grants. An absent tag or NC licence is a different problem from an offline server. |
| Download | 65 PDF HTTP successes, one exceeded the local 8 MB threshold. 64 stored with landing pages. | Use a separate queue for larger items. Treat very small files, editorials and front matter as distinct item types. |

Four hosts contributed accepted files. Airlangga supplied 24, UGM 19, IPB 15 and UNY six. All 64 matched SINTA ISSNs and span six journal names. This concentration makes estimating yield from 5,144 hosts by multiplication indefensible. Two IPB items explicitly titled Front-matter and Back-matter are preserved retrieval controls and excluded from substantive review. A confirmed editorial can likewise be outside a study-specific test.

Six direct DOI string checks missed, including two issue items. Resolve metadata against the printed first page before joining versions.

### Selection by first publication date

| Year | Non-abstract search frame | Attempted | Archived PMC |
|---|---:|---:|---:|
| 2017 | 435 | 158 | 127 |
| 2018 | 709 | 252 | 200 |
| 2019 | 1,115 | 400 | 312 |
| 2020 | 1,574 | 571 | 408 |
| 2021 | 2,284 | 854 | 645 |
| 2022 | 2,992 | 1,070 | 806 |
| 2023 | 2,630 | 1,010 | 724 |
| 2024 | 2,331 | 866 | 636 |
| 2025 | 2,606 | 939 | 655 |
| 2026 | 2,895 | 1,033 | 720 |
| Total | 19,571 | 7,153 | 5,233 |

[Frame audit](../../scrape/src/frame.py) reproduced the precise attempted prefix of the saved search results. Every year was represented. Acceptance was about 80% in 2017 and 70% in 2026. Selection and index latency limit any time-trend inference. Four accepted records lacked pubYear and 197 others had a publication year different from the first publication date. Keep both fields, use the latter for this analysis and make refreshes overlap across year boundaries. Searching only by PMID would miss other record types.

## What the documents look like

| Measure | PMC | OJS |
|---|---:|---:|
| PDF size MB, mean / median | 2.418 / 1.425 | 1.337 / 0.710 |
| PDF size MB, p95 / p99 / max | 7.57 / 16.24 / 30.56 | 4.72 / 6.05 / 6.05 |
| PDFs over 5 MB / 10 MB | 589 / 161 | 3 / 0 |
| Mean package MB, including metadata | 2.545 | 1.440 |
| PDF pages total, median / p95 / max | 68,671 · 12 / 23 / 87 | 884 · 12 / 28 / 33 |
| Pages with fewer than 100 stripped native characters | 153 | 2 |
| Distinct case-folded journal names | 992 | 6 |
| Distinct nonempty DOI / DOI visible in native PDF text | 5,216 / 5,189 | 64 / 58 |
| Documents with eligible embedded image placements | 4,485 | 56 |

All quantiles use nearest rank. The PDF limits censor the upper tail. Just the largest 52 accepted PMC PDFs consume 9.15% of that route's PDF bytes. PDFs occupy 94.99% of stored bytes. For tabular work the JATS file has a median size of 113,646 B. Keep it indexed separately to avoid repeatedly reading the PDF.

**Coverage and identity.** All 5,297 native PDF extractions completed without requiring password or reported repair. All crossed a mean of 500 characters per page. The 155 sparse pages include possible figures and covers. Preview before paying for OCR. This sample is weak evidence for older scans. No case-folded titles or nonempty DOIs repeated. All specified PMC JSON DOIs agreed with their XML representation. A whitespace-stripped DOI search hit 5,189 of 5,216 populated PMC records. Applying the catalogue's literal ISSN patterns matched 5,054 PMC records to the international section, leaving 179 unmatched. Journal-name counts can still merge or split titles. The top three case-folded titles contributed 354, 271 and 221 PMC records.

All PMC language tags were English, with 59 English and five Indonesian tags on OJS. Landing metadata may describe a different language version. Only 1,358 PMC titles matched “Indonesia”, despite the affiliation check. A title keyword screen for cancer, carcinoma, oncology stems, neoplasms or tumors matched 259, and “Alzheimer” matched nine. These are text hits with limited specificity. The trial cannot estimate field-wide differences. Europe PMC citation counts were skewed, with median three, p95 30, maximum 1,942. Use age-adjusted reach after evidentiary review.

**Table and figure opportunity.** There were 16,976 JATS table wrappers in 4,649 records and 17,045 structured tables in 4,632. One wrapper can contain several tables or only an image. There were 22,342 figure elements in 4,580 records and 4,025 had both figures and structured tables. One record had no extracted XML body text. Among 259 records with related-article metadata, 65 had forward correction links and three had expression-of-concern links. Those links require reading. Europe PMC marked 2,162 saved records with supplements while JATS exposed supplementary-material elements in 2,155, including 5,278 such elements. An element is not a usable independent file. We did not harvest these supplements.

**Media inventory.** The [offline metadata pass](../../scrape/src/triage.py) counted 34,032 media URLs for 4,778 packages. These include 27,023 JPGs, 1,939 DOCX files, 1,348 PDFs and 440 ZIPs. A further 734 XLSX, 37 XLS and 43 CSV links occur in 350 distinct articles, about 6.7% of the structured sample. Many could be blank templates or additional tables and some could contain identifiable information. Classify captions, terms and purpose before download. Sample safe aggregate files separately to estimate attachment sizes. Do not multiply all articles by 814/350. The JSON includes figure and other ancillary URLs, so these counts and the supplement flags measure different things.

**Image extraction limits.** Fourteen pages across 11 documents exceeded the 55-million-pixel page budget. They remain available for controlled rerendering. The native placement scanner also excludes very small images and cannot resolve independent subpanels in a flat montage. Separate media was particularly useful in [R4](LESSONS.md), where the PDF and companion figure disagree. Store the article–figure association, the file digest and the display version separately.

**Cross-format test.** [The decimal-token check](../../scrape/src/concordance.py) enumerates unsigned decimal strings with 1–7 integer digits and 1–6 fractional digits in JATS body cells. It compares counts against native text anywhere in the paired PDF. Of 679,449 occurrences across 4,145 records, 674,614 (99.29%) found counterparts, and 3,988 records matched in full. Among the 3,538 records with at least 20 occurrences, 58 matched fewer than 90%. This permissive comparison can match a number in an unrelated reference, lose signs and overlook swapped columns. It measures token availability only. Route low-overlap documents to layout recovery and visually check all decisive rows.

**Processing.** The compressed page text and image placement cache occupied 112.6 MB. The accumulated PDF extraction CPU cost was 1,548.5 seconds, about 0.29 s per document. This excludes corpus download, model review, XML processing, OCR, container startup and image forensics. Six isolated worker processes had private read-only access to source files. Repeated profile runs reused the digest cache. Use the saved per-document CPU timings for planning, not the last run's wall time.

### Sensitivity of the 3.5 TB target

[Scenario code](../../scrape/src/scenarios.py) divides 3.5 trillion bytes by the observed mean package size at different shares of PMC-style records. Direct-journal inputs exclude the two obvious issue files. This arithmetic does not measure the actual mix or imply that millions of Indonesia-linked PMC records exist.

| PMC-style share by item | PDF-bearing records | Raw objects | Pages | Native extraction core-hours |
|---|---:|---:|---:|---:|
| 0% | 2.446 M | 4.891 M | 34.24 M | 179 |
| 10% | 2.269 M | 4.765 M | 31.57 M | 168 |
| 50% | 1.760 M | 4.401 M | 23.87 M | 136 |
| 100% | 1.375 M | 4.125 M | 18.05 M | 112 |

At 5, 10 and 25 sustained useful MB/s, the payload alone takes 8.10, 4.05 and 1.62 days. This omits retries, permissions, long-tail hosts and verification. A separate lower bound comes from the busiest origin. For example 50,000 articles at two requests each with a 10-second start interval need at least 11.57 days there, even with unlimited bandwidth. Adding workers cannot speed up that host safely. Prefer authorized bulk feeds or publisher exports. Do not derive a national completion date by extrapolating the fast PMC route.

The local trial service passed restart, inventory and full readback. See [handoff](../README.md) for recovery and server setup.

## Buying capacity

Prices are illustrative USD list rates checked 31 December, before allowances, taxes, negotiated terms or compute. Budget for storage, versions, derivatives, a separate recovery copy, requests, minimum retention and traffic independently. [B2 pricing](https://www.backblaze.com/cloud-storage/pricing) lists $6.95/TB per 30 days and included egress up to three times average monthly storage, then $0.01/GB. [R2 Standard pricing](https://developers.cloudflare.com/r2/pricing/) announces $0.0185/GB-month for new subscriptions from 1 January 2027, with free internet egress, $4.50 per million class A and $0.36 per million class B operations. Confirm before purchase.

| Decimal stored | B2 storage | R2 Standard storage |
|---|---:|---:|
| 3.50 TB raw | $24.33 | $64.75 |
| 4.55 TB with illustrative 30% headroom | $31.62 | $84.18 |
| 7.00 TB for two full raw copies | $48.65 | $129.50 |
| 8.05 TB for 4.55 TB working plus 3.50 TB raw recovery | $55.95 | $148.93 |

At 4.1–4.9 million objects, an R2 scenario with one single-part write per object would use five rounded million-request billing units, $22.50 before allowances. Inventory, multipart operations, head checks and additional reads must be modeled separately. Two copies in one account share failure risks. A second provider, different region, legal retention, traffic during ramp-up and support can change the comparison. At steady 3.5 TB with five full external reads in a month, B2 overage would be about 7,000 GB or $70 if none is otherwise exempt. Repeated analysis favors a local or same-region derivative cache. Prefer B2 if region, controls, performance and planned reads pass the canary. Reconsider R2 for frequent external replay. No subscription was bought.
