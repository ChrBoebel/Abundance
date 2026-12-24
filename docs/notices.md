# Retraction and correction notices

This offline check compares one local dataset with the Retraction Watch data that
[Crossref publishes](https://www.crossref.org/documentation/retrieve-metadata/retraction-watch/). It is
independent of the retraction flag in OpenAlex and changes no dataset.

**A match records a notice about a work. A missing match gives no assurance
about its quality.** The work may lack a reliable DOI, the notice may be missing from
the database, or it may have appeared after the export.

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

Crossref [lists the Retraction Watch database as CC0](https://www.crossref.org/documentation/retrieve-metadata/rest-api/rest-api-metadata-license-information/).
Data credit goes to the [Retraction Watch Database](https://retractiondatabase.org/),
Center for Scientific Integrity, New York, ISSN 2692-4579, accessed 24 December 2026.

## Run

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

The [tests](../backend/tests/test_audit_notices.py) use invented records only.
