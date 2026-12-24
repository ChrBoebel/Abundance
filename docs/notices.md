# Retraction and correction notices

The Python package includes a dated, offline index built from the Retraction Watch data that
[Crossref publishes](https://www.crossref.org/documentation/retrieve-metadata/retraction-watch/).
The index is independent of the retraction flag in OpenAlex. Catalog records
and vector files keep their original content.

**A match records a notice about a work. A missing match gives no assurance
about its quality.** The work may lack a reliable DOI, the notice may be missing from
the database, or it may have appeared after the export.

## What readers see

The catalog keeps withdrawn papers discoverable. With the Python service
running, try DOI `10.1016/j.compbiomed.2023.107789` in the extended collection
or Atlas. The row and detail view show the withdrawal and link to
[its notice](https://doi.org/10.1016/j.compbiomed.2026.112027).
The free reading path skips confirmed withdrawals. A citation in a graph
records a historical link, even when the target has since been withdrawn.

DeepSearch checks all three retrieval routes. It merges notices across
copies, checks again after opening originals and lists excluded works
separately. If a later round reveals a withdrawal, earlier findings from
that work also leave the pool of evidence. A run with only withdrawn
sources cannot produce a research report.

| Information at the time of the run | Treatment |
| --- | --- |
| Unambiguous retraction | Exclude from evidence and counterevidence |
| Retraction with an uncertain match or status | Warn and limit confidence to low |
| Expression of concern | Warn and limit confidence to medium |
| Correction or reinstatement | Show the notice and keep the work available |
| No match | Make no claim about the paper's standing |
| Missing or unusable index | Disclose the missing check. The browser-only sample also has no index. |

This is a snapshot. Older reports and saved library entries retain what
was known when they were written. RIS and BibTeX exports do not include
the warnings. A paper with no usable DOI, a different preprint DOI or a
secondary account may evade the check. The web reader also recognizes
explicit retraction notices at a paper's own heading. Those heuristics
can miss a notice or confuse it with a similar heading.

## What changed after the OpenAlex snapshot

The [23 December 2026 notice export](https://gitlab.com/crossref/retraction-watch-data/-/tree/067a3c4832d22af35b7700c5eea60499e6df102d)
found 11 retractions in the 6.8 million Atlas records. One also occurs
in the local abstract collection. The [November notice indexed by PubMed](https://pubmed.ncbi.nlm.nih.gov/42977625/)
postdates the October catalog snapshot. It illustrates why an import-time
filter alone cannot keep a research index current.

| Collection | Records | Without reliable DOI | Retraction | Concern | Correction | Reinstatement |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Browser sample | 1,008 | 158 | 0 | 0 | 0 | 0 |
| Compact | 26,000 | 2,406 | 0 | 0 | 1 | 0 |
| API export | 191,995 | 15,773 | 0 | 4 | 12 | 2 |
| Extended | 603,095 | 64,979 | 1 | 8 | 15 | 3 |
| Atlas | 6,808,154 | 1,508,257 | 11 | 61 | 40 | 9 |
| Editorial notes | 16 | 6 | 0 | 0 | 0 | 0 |
| Extended abstracts | 45,756 | 0 | 1 | 0 | 0 | 0 |
| Atlas abstracts, English and German | 499,839 | 0 | 1 | 16 | 8 | 1 |
| Portuguese and Spanish supplement | 21,897 | 0 | 0 | 0 | 0 | 0 |
| Atlas abstracts, four languages | 521,736 | 0 | 1 | 16 | 8 | 1 |

These are statuses per record on that date. Collections overlap. Among the
121 Atlas matches, three concerns have a later correction and remain
uncertain. Each appears once in the concern column. Of all Atlas records,
1,508,257 (22.15%) could not be matched by DOI. The
[aggregate audit](quality/publication-notices.json) records the source
and corpus hashes, types of notices, uncertainties and missing identifiers.

An additional check queried the Crossref REST API on 24 December 2026.
Four of the eleven retractions had a separate notice DOI. All four notice
records pointed back to the original paper with a retraction relationship.
The other seven lacked a distinct notice DOI in this export. The API can
draw on the same Retraction Watch records, so this checks identifier
consistency and cannot independently establish the status of each paper.

We also replayed all 121 matching DOIs against the local Atlas search API.
Each bare DOI, `doi:` value, resolver link with a query and fragment, and
`dx.doi.org` link with an encoded slash returned the same work with the
expected status. All 484 lookups agreed. For resolver links, the API removes
the query and fragment before decoding the path once. The
[regression tests](../backend/tests/test_scholar.py) distinguish a literal
`#` in a DOI name from a link fragment.

Crossref [lists the Retraction Watch database as CC0](https://www.crossref.org/documentation/retrieve-metadata/rest-api/rest-api-metadata-license-information/).
Data credit goes to the [Retraction Watch Database](https://retractiondatabase.org/),
Center for Scientific Integrity, New York, ISSN 2692-4579, accessed 24 December 2026.

## Reproduce the audit

Download the [pinned export](https://gitlab.com/crossref/retraction-watch-data/-/raw/067a3c4832d22af35b7700c5eea60499e6df102d/retraction_watch.csv)
of 23 December 2026 and run from `backend/`, once per dataset.

```bash
python scripts/audit_notices.py /path/to/retraction_watch.csv data/sample.jsonl
python scripts/audit_notices.py /path/to/retraction_watch.csv data/atlas.jsonl --matches data/rag/notices-atlas.json
```

The [script](../backend/scripts/audit_notices.py) uses the Python standard library and makes no network
requests. It stops if the export does not have SHA-256
`24701a3c4db51a9d4c60b482af56f90f5bb24da1f2b123a5f66371f8ccdf19ed`. For another release pass its hash with
`--sha256`. Datasets are read line by line, so memory use depends on the export and the matches.

Standard output contains aggregate counts, file names and hashes only. `--matches` additionally writes
the DOIs of matched works with status, notice types, dates and notice DOIs. That file is readable by its
owner only. Keep it out of Git, for example in the ignored `data/rag/`.

## Rebuild the runtime index

From `backend/`, with the project installed, use the same CSV and a temporary output.

```bash
python -m scripts.build_notices /path/to/retraction_watch.csv --output /tmp/publication-notices.txt.xz
cmp /tmp/publication-notices.txt.xz src/abundance_research/resources/publication-notices.txt.xz
python -m pytest tests/test_publication_notices.py tests/test_works.py
```

The [builder](../backend/scripts/build_notices.py) stores a release header
and the original DOI, state, date, notice DOI and uncertainty flags per work.
The compressed file has SHA-256
`07bb3e5f4af575a27bb2d77df3060a71d6b7666b834e1996f47057e63517e41b`.
The [loader](../backend/src/abundance_research/publication_notices.py)
checks the uncompressed digest and records version `2026-12-23+cc0f4f63b9df`
in the run manifest. Updating the list requires reviewing the source and
date, rebuilding, changing the pinned digest and rerunning the tests.
There is no automatic update on startup.

Across the whole release, 63,274 DOIs have an unambiguous retracted status
and another 89 have a retraction with an uncertainty flag. Retraction and
replacement can share a DOI. The filter can therefore also hide a replacement
when the record still reports a retraction.

### Integration checks on 24 December 2026

Two independent builds produced identical bytes. A replay of the 121 Atlas
matches in five identifier formats agreed with the audit in all 605 lookups.
For each of the 11 withdrawn DOIs, an offline test injected it through each
of the three retrieval routes in turn. All 33 runs listed the work as excluded
and omitted it from the evidence. The test used the real index and research
graph with synthetic source bodies and simulated providers. A separate
desktop and mobile browser check used the real extended catalog and DOI above.

## Matching

- Only the DOI of the **original** paper counts. A work that is itself published under the DOI of a
  notice is no match and appears as `doi_known_only_as_notice`.
- DOIs must be identical apart from ASCII case and the `doi.org` prefix. Percent signs are decoded only
  in links. Punctuation, typing errors and titles are never used to guess a match.
- A dataset record without a DOI, with an invalid one, or with a DOI that contradicts its link counts as
  `without_reliable_doi`.

The export holds 74,926 records. 5,956 of them have no usable original DOI and can never match. The rest
name 65,862 different original DOIs. In 14,121 records the notice has the same DOI as the original.

## Status

`status` is the last state that follows safely from the dated notices. Every notice stays in the list.

| Notices | Status |
| --- | --- |
| Retraction, also after a concern or correction | `retracted` |
| Reinstatement, also without a recorded retraction | `reinstated` |
| Expression of concern | `expression_of_concern` |
| Correction only | `corrected` |

Only a later reinstatement lifts a retraction. Doubts are listed separately under `uncertain`.

| Doubt | Effect |
| --- | --- |
| `doi_shared_by_several_papers` | No status, because the notice may concern another paper under this DOI |
| `retraction_and_reinstatement_on_one_day` | Keeps the state before that day, if there is one |
| `other_notice_after_retraction` | Stays `retracted` |
| `correction_after_expression_of_concern` | Keeps the concern, because a correction may not resolve it |
| `doi_also_used_for_another_notice` | Keeps the status, but the work may itself be a notice |
| `undated_notice` | Leaves the undated notice out of the order |

Fifteen original DOIs in the export stand for records with different titles. One of them covers 255
records. Different spellings of one title also count here, which errs on the side of doubt.

A correction is a normal part of publishing. Neither it nor an expression of concern shows that a
result is wrong. Read the linked notice before drawing conclusions about a work.

The [audit tests](../backend/tests/test_audit_notices.py) use invented records.
The [runtime tests](../backend/tests/test_publication_notices.py) also check
the packaged snapshot and exercise late exclusions across rounds.
