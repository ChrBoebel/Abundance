# Scholarly search dataset

Abundance searches bibliographic records from [OpenAlex](https://openalex.org/). A fresh checkout includes a [compact catalog](#compact-offline-catalog) of **26,000 works** across 26 fields, including the [1,008 works](../backend/data/sample.jsonl) used for the standalone frontend. The [API importer](../backend/scripts/ingest_openalex.py) built a local collection of 191,995 frequently cited works. The optional [snapshot supplement](#frozen-snapshot-supplement) broadened that collection to 603,095 works, including 124,300 with no citations recorded. All four search exports contain metadata and citation links only.

## Evidence for retrieval-augmented generation

The [optional Atlas build](atlas.md) adds 36 pinned snapshot parts. Its
[audit](quality/atlas.json) counts **6,808,154 works** and **16,840,305
directed links** between them. The 603,095-work export remains available
as an exact prefix for comparisons. Both large catalog and abstract exports
stay local. The tables below describe the four smaller exports.

The search catalog helps find publications and follow references. Answer
generation needs passages to support its claims. The [curated evidence sample](rag-sample.md)
provides 16 German research notes for a fresh checkout. A separate, optional
[local corpus](rag-corpus.md) contains 45,756 English abstracts from records
in the extended collection. Each work appears in at most one row.
The [quality report](quality/rag-corpus.json) records the source hashes,
exclusions and coverage. The [larger Atlas subset](atlas.md#local-passage-corpus)
contains 499,013 English abstracts and an [optional German supplement](rag-german.md)
adds 826 more. The abstract texts stay out of Git.

## Reproduce the audit

The [audit script](../backend/scripts/audit_corpus.py) reads a JSONL file and its sibling manifest offline with Python 3.10+ and the standard library. Run from `backend/`. The first two commands check bundled data. The last two require local builds.

```bash
python scripts/audit_corpus.py --min-works 1008 --min-local-links 1600
python scripts/audit_corpus.py data/catalog.jsonl.xz --min-works 26000 --min-local-links 203944
python scripts/audit_corpus.py data/works.jsonl --min-works 191995 --min-local-links 2235824
python scripts/audit_corpus.py data/extended.jsonl --min-works 603095 --min-local-links 3488259
```

Each command writes deterministic JSON to stdout. Exit status 1 signals an unreadable file, invalid record, manifest mismatch or failed coverage check. The optional minima above match the snapshots below. Omit them to measure a new or smaller import before deciding on a baseline. The [regression tests](../backend/tests/test_audit_corpus.py) exercise the sample and deliberately damaged exports during the normal backend test run.

The audit checks the record schema, unique IDs and nonempty DOIs, canonical links, and reference IDs including duplicate and self-links. It compares SHA-256, field and year counts, and exported totals with the manifest, checks that input counts balance, and requires the same 26 fields in every publication window. For the extended file it also checks the hash of the original API records at the start of the file and reconciles each snapshot part. A second pass resolves references in either file order without retaining the entire graph. The report groups coverage by field, publication window and DOI presence. It cannot verify upstream metadata or the availability of linked articles.

## Compact offline catalog

The [Python API](../backend/README.md#local-catalog) and
[Docker demo](../compose.demo.yml) use the [3.1 MiB catalog](../backend/data/catalog.jsonl.xz)
on a fresh checkout. They index the compressed JSONL directly. No model or
OpenAlex download is required. The sample, catalog and extended export overlap.
Adding their sizes would count some works multiple times.

| Measured property | Result |
| --- | ---: |
| Works in each of 26 primary fields | 1,000 |
| Published through 2019 / in 2020–2023 / in 2024–2026 | 7,800 / 7,800 / 10,400 |
| Published in 2026 | 964 |
| With a DOI / without a DOI | 23,594 / 2,406 |
| Marked open access | 18,071 |
| No recorded incoming citations globally | 1,572 |
| Directed local citations / of which across fields | 203,944 / 86,789 |
| No local links in either direction | 2,624 |
| Original sample works with no local links | 27 of 1,008 |

The [selection script](../backend/scripts/build_catalog.py) starts from the
extended export described below. Each field gets 300, 300 and 400 slots in
the three publication windows. All 1,008 sample works remain present.
Within each field and window, it includes the first 25 works with a DOI
and the first 25 without one in SHA-256 order of the OpenAlex ID. This gives
less prominent work a route into the catalog independent of its citation count.

To keep the graph browsable, the remaining slots prioritize one citing work
per seed where available, preferring works that cite more seeds. Next come
works cited by the sample, then those citing the sample. Ties use the number
of linked seeds, followed by the same hash order. The sample and its
neighbors favor well-cited papers. Equal field quotas improve browsing but
cannot represent the distribution of research output.

The compact export keeps **only links within the 26,000 works**. The source
rows contained 2,293,500 outgoing references before projection. A zero in the
exported reference list means no local target. Global citation counts retain
their source values. All other bibliographic fields are unchanged. The
[manifest](../backend/data/catalog.manifest.json) records input hashes and
the SHA-256 of the uncompressed JSONL. The retrieval evaluators identify
their input file by its on-disk digest, which includes XZ compression.

To rebuild from matching sample and extended exports, run from `backend/`.
Use `--output` to compare a candidate without replacing the bundled files.

```bash
python scripts/build_catalog.py --output /tmp/abundance-catalog
python scripts/audit_corpus.py /tmp/abundance-catalog/catalog.jsonl.xz
cmp data/catalog.manifest.json /tmp/abundance-catalog/catalog.manifest.json
```

Two builds from the recorded inputs produced identical archives and manifests.
The [release tests](../backend/tests/test_compact_catalog.py) check all seed
records and their locally resolvable references, the quotas, isolation and
coverage. Updating the sample requires rebuilding this selection from the
same extended data and reviewing the release counts.

## Coverage measured on 23 December 2026

| Measure | Sample | API import | API + snapshot |
| --- | ---: | ---: | ---: |
| Unique OpenAlex works | 1,008 | 191,995 | 603,095 |
| Published through 2019 | 336 | 95,196 | 358,585 |
| Published in 2020–2023 | 336 | 43,199 | 122,762 |
| Published in 2024–2026 | 336 | 53,600 | 121,748 |
| Published in 2026 | 14 | 1,834 | 22,719 |
| With a DOI | 850 | 176,222 | 538,120 |
| Without a DOI | 158 | 15,773 | 64,975 |
| Marked open access | 667 | 108,720 | 306,120 |
| Missing author names | 9 | 456 | 456 |
| Missing venue | 45 | 3,775 | 14,927 |
| Zero global citations | 0 | 0 | 124,300 |
| No recorded references | 154 | 18,831 | 137,117 |
| Recorded references, all outside the collection | 372 | 11,364 | 86,171 |
| At least one reference to a local work | 482 | 161,800 | 379,807 |
| Cited by at least one local work | 440 | 157,493 | 226,432 |
| No local links in either direction | 345 | 8,770 | 189,002 |
| Outbound reference IDs | 94,425 | 14,903,360 | 27,270,011 |
| Directed links between included works | 1,600 (1.69%) | 2,235,824 (15.00%) | 3,488,259 (12.79%) |
| Works sharing a title and year with another ID | 9 | 548 | 887 |

Link percentages use all outbound reference IDs as the denominator, before the [search API](search.md#http-interface) limits results. An empty local reference list can mean the source supplied no references or every target lies outside the collection. A work can still have local incoming citations in either case.

The default API run received 192,000 records, excluded five incomplete or invalid records and found no duplicate IDs or DOIs. The 313,039,365-byte JSONL file had SHA-256 `823e060c7e047cf64f40266b130044679858822393087ddb11fc06702821c91a`. The 709,124,675-byte extended export had SHA-256 `042d94da4b23a7c3dc450c6f60d3149e2c412273e572181de86af10dca006d9b`. Updating the live API base can change both results.

The [field-level audit](field-coverage.md) breaks down these counts by field,
publication window and DOI status. **38.41%** of local citations cross field
boundaries. Works without a DOI have higher isolation rates in all 78
field and time groups. See the [aggregate CSV](quality/field-coverage.csv)
for exact counts and denominators.

### Blind spots in search

- **Recent work.** Publications from 2026 represent 3.42% of the API import's 2024–2026 window. The extended export raises this share to 18.66%. Median global citation counts by window, oldest first, change from 1,799, 440 and 112 to 27, 19 and 7. A ranking that favors highly cited works can still bury recent papers.
- **Citation browsing.** The supplement adds 1,252,435 local links, yet the share of works without any local link rises from 4.57% to 31.34%. Among extended records without a DOI, 81.79% lack recorded references, compared with 15.60% among those with a DOI. Check both the size of the graph and how often a reader can follow a link.
- **Field imbalance.** Computer Science accounts for 10.32% of the sample and 6.03% of the API import. The snapshot changes the mix again. Medicine accounts for 96,438 extended works (15.99%) and Veterinary for 8,135 (1.35%). Report retrieval performance by field before generalizing from the sample.
- **Possible versions.** The title check counts every work in a group with the same case-folded title and year. Different editions, preprints and unrelated works can share both. Review candidate groups before merging records or counting independent studies.

### Source metadata review

The separate [Retraction Watch audit](notices.md) found 121 publication
notices by original DOI across Atlas, including eleven retractions. The
1,508,257 records without a reliable DOI are outside its reach. The audit
uses stricter matching rules for conflicting identifiers and accepts a
different set of DOI forms than the browser's round-trip test below.

The extended export includes nine explicit withdrawal or retraction markers
in titles despite upstream filtering. These include two titles starting with
“WITHDRAWN”, two withdrawn abstracts, two notices of retraction and three
other retraction headings. The [web client](../frontend/lib/publication.ts)
warns readers and omits these records from recommendations and reading
lists. The original metadata stays available for lookup. A notice of
retraction can itself be a valid bibliographic record. The title check
cannot establish the current status of an article. Check the publisher.

The review also found 1,056 venue strings that repeated the same name around ` - `. The client collapses exact repeats, normalizes Unicode and whitespace for display and warns about replacement characters. It preserves publication identifiers, makes no guesses about names or initials and leaves the original JSONL untouched. In a separate round-trip check, all 2,278 percent-encoded DOI resolver links in the extended export returned their original work ID from the local search endpoint. This check covers identifier handling. External landing pages can still move or fail.

### Identifier quality

A local [round-trip audit](../frontend/evals/identifiers.test.ts) passed
every OpenAlex work ID through a German question. It also checked each
usable DOI as a bare identifier in a sentence and as a resolver URL
with a query string. All 603,095 work IDs and 538,096 accepted DOIs
round-tripped. These are parser checks. They do not contact publishers.

Of 538,120 nonempty DOI fields, 20 contained link markup or an embedded
resolver, three contained control characters, and one contained a
backslash. The [display and export layer](../frontend/lib/publication.ts)
keeps the work, flags the problem and uses the OpenAlex URL. It never
guesses the intended DOI. The source counts above include these 24
nonempty fields. In particular, angle brackets can occur in real
historical identifiers and are insufficient grounds for rejection.

Run the extended audit from the repository root with the local export in
place. The normal frontend tests exercise the sample without this flag.

```bash
cd frontend
AUDIT_IDENTIFIERS=1 npx vitest run evals/identifiers.test.ts
```

## Selection and limitations

The importer sorts each query by descending citation count and filters out works marked as retracted. Each page contains up to 200 records. For each of the 26 OpenAlex primary fields (IDs 11 through 36), the importer requests articles, books, reviews and preprints in three publication windows.

| Window | Pages with DOI per field | Pages without DOI per field | Additional conference pages across all fields |
| --- | ---: | ---: | ---: |
| 1800–2019 | 17 | 1 | 8 |
| 2020–2023 | 7 | 1 | 8 |
| 2024–2026 | 9 | 1 | 8 |

The sample takes the first ten DOI records and two records without a DOI per field and window, plus 24 conference papers per window. It uses the first page of each query. The [sample manifest](../backend/data/sample.manifest.json) lists field and year counts.

These quotas favor frequently cited work and give each field a baseline presence. Additional conference papers skew coverage toward computer science. Recent, less cited, interdisciplinary and unclassified work can be hard to find or absent. Each work has only one primary field here. Separate publications of the same study may have different IDs and DOIs. Check originals before drawing conclusions. This collection is unsuitable for estimating publication prevalence or claiming exhaustive literature coverage.

## Build, resume and refresh

Run from the repository root with Python 3.10+ and the backend environment active. The import itself uses only the standard library. The index builder requires the installed backend dependencies.

```bash
cd backend
python scripts/ingest_openalex.py
python -m abundance_research.scholar
```

The second command prepares the local search index before the first query. By default, search uses `extended.jsonl` when it is at least as new as `works.jsonl` or the latter is absent. Otherwise it uses `works.jsonl`, falling back to `catalog.jsonl.xz` and finally `sample.jsonl`. Set `SCHOLAR_DATASET` to `sample`, `catalog`, `works` or `extended` to select explicitly. Keep the page cache, export and manifest together to reproduce a particular import. The local builds and default cache are excluded from Git.

- **Resume** by running the same command. Completed pages in `data/.openalex/` include their source URL, retrieval time and normalized records. The default import requests 960 pages without credentials, at most four requests per second. It backs off on transient failures and stops on a long `Retry-After`. Observe the [OpenAlex request limits](https://help.openalex.org/api/authentication/) before retrying.
- **Rebuild offline** with `python scripts/ingest_openalex.py --offline`. Missing pages stop the build. With the same cache, code and options, the JSONL order and bytes are deterministic.
- **Fetch fresh records** with a new cache directory, for example `python scripts/ingest_openalex.py --cache-dir data/.openalex-refresh`. Reusing an old cache preserves old metadata. Keep the same directory argument to resume that refresh.
- **Adjust the size** with `--pages 2 1 1 --conference-pages 1`. The three numbers follow the window order above. Each option accepts 1–50 pages per query. Even a smaller run replaces the local collection on success.
- **Update the tracked sample intentionally** by adding `--write-sample` to an import. Review the JSONL and its manifest together. Run `python -m pytest -q tests/test_corpus.py tests/test_audit_corpus.py` and review any baseline changes.

Each build stages the JSONL and manifest in the destination directory. It replaces each file atomically after processing every requested page. Allow only one writer at a time. Compare the JSONL hash with the sibling `*.manifest.json` before archiving the pair. The manifest also records download times, input pages, rejection counts and missing metadata.

## Frozen snapshot supplement

After building `works.jsonl`, run from `backend/` with the backend environment active.

```bash
python -m pip install -e ".[snapshot]"
python scripts/extend_snapshot.py --download
python scripts/audit_corpus.py data/extended.jsonl
python -m abundance_research.scholar
```

The [supplement builder](../backend/scripts/extend_snapshot.py) pins three files from the [16 October 2026 OpenAlex mirror](https://huggingface.co/datasets/hashassemble/openalex-snapshot-2026-10-16/tree/8eb855a6543d1aff38d1e6bb906f481406e1125b). The first download needs 2,087,122,386 bytes of cache space under `~/.cache/abundance/openalex-20261016`. Use `--cache-dir` to relocate it. Each build verifies byte lengths and SHA-256 digests before reading Parquet. The default mode, also available as `--offline`, requires all three cached files. With `--download`, missing files are fetched and verified before publication. A checksum failure stops the build. Move the damaged file aside before retrying.

The cached Parquet files contain additional columns, including abstract data. For the bibliographic supplement, DuckDB projects only metadata and skips the abstracts. Eligible rows have a publication year from 1800 to 2026, one of the five API publication types and explicit false values for `is_xpac`, `is_retracted` and `is_paratext`. The same API normalizer cleans the rows. The supplement additionally requires a title, an author name, a primary field and a DOI or venue. It rejects common placeholders and titles starting with selected withdrawal or correction notices. These heuristics cannot establish author identity or current retraction status.

The builder copies the verified API export byte for byte, then processes the following files in order. The first work ID or nonempty normalized DOI wins. The original export remains available. The separate `extended.manifest.json` records the base hash, mirror revision, file URLs, digests and per-file counts. A second offline build with the same API export and DuckDB 1.5.6 reproduced the JSONL hash and byte-identical manifest. The [snapshot tests](../backend/tests/test_extend_snapshot.py) exercise the import with synthetic Parquet input and simulated downloads.

| Update partition and part | Input rows | Filtered by SQL | Rejected after normalization | Duplicate ID or DOI | Added |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2026-10-14 / 0017 | 315,301 | 173,973 | 20 | 584 | 140,724 |
| 2026-10-14 / 0077 | 317,003 | 174,845 | 22 | 652 | 141,484 |
| 2026-10-12 / 0032 | 304,996 | 175,789 | 19 | 296 | 128,892 |
| Total | 937,300 | 524,607 | 61 | 1,532 | 411,100 |

Partition dates describe metadata updates. These three files provide a convenience sample with no citation threshold. Of the additions, 346,441 have the language code `en`, 4,283 have `de` and 10,182 have no language code. These labels describe works and can differ from title language. Language and type counts are aggregate supplement statistics only. API and snapshot records have different observation dates, so citation counts and availability flags can have different ages.

## Record format

Each UTF-8 line encodes one JSON object. The first occurrence of a work ID or nonempty normalized DOI wins. Missing IDs, titles, years and fields, as well as malformed nonempty DOIs, cause exclusion.

| Property | Meaning |
| --- | --- |
| `id`, `source` | OpenAlex work identifier such as `W2024556021` and the string `OpenAlex` |
| `title`, `authors`, `venue`, `year` | Cleaned title, ordered list of available author names, primary source name or empty string, integer publication year |
| `doi`, `url` | Lowercase DOI or empty string, with a DOI resolver link or fallback OpenAlex work link |
| `field`, `keywords` | Primary field name and the available OpenAlex topic and subfield labels |
| `citations` | OpenAlex-wide incoming citation count at retrieval, or null |
| `references` | Unique outgoing OpenAlex work IDs excluding self-links. The search graph shows links whose endpoints are both present locally |
| `openAccess` | OpenAlex availability flag, or null when unknown |

[OpenAlex citation counts](https://help.openalex.org/data/works/citations/) can exceed the locally visible citing works. The [open access flag](https://help.openalex.org/data/works/open-access/) indicates availability of a free copy. Check that copy's license before reuse.

## Attribution

OpenAlex releases its [metadata under CC0](https://help.openalex.org/data/licenses/). The [CC0 1.0 dedication](https://creativecommons.org/publicdomain/zero/1.0/) applies to the metadata here. Publications linked from these records retain their own terms.

For research using this collection, follow the [OpenAlex citation guidance](https://help.openalex.org/how-to/citing-openalex/) and report the retrieval dates and selection criteria. See Priem, Piwowar and Orr (2022), [OpenAlex](https://arxiv.org/abs/2205.01833).
