# Abstract corpus for retrieval

This optional local dataset gives academic retrieval a broader evidence base than the
[curated sample](../backend/data/rag-sample.jsonl). It contains **45,756 English abstracts** of journal
articles and reviews from all 26 OpenAlex fields, published from 1921 to 2026. The
[bibliographic catalogs](dataset.md) stay separate and contain no abstracts.

The import runs offline from files that are already pinned for the catalog. Git ignores the result,
the project does not distribute it, and nothing activates it by default. Aggregate counts are in the
[quality report](quality/rag-corpus.json), which contains no titles or abstract text.

## Build

First create `extended.jsonl` and its pinned Parquet cache as described in the
[dataset guide](dataset.md#frozen-snapshot-supplement). Then run from `backend/` with the snapshot
extra installed.

```bash
python scripts/build_rag_corpus.py
sha256sum data/rag/abstracts.jsonl
```

The [builder](../backend/scripts/build_rag_corpus.py) makes no network requests. It checks the size
and SHA-256 of all three Parquet files and compares the catalog with its manifest before writing. A
failed check leaves the previous corpus in place. The measured build took 37 seconds on a shared
eight-core Linux host.

| Output | Value |
| --- | --- |
| Local file | `backend/data/rag/abstracts.jsonl` |
| Size | 87,839,525 bytes |
| SHA-256 | `92402ec43578ecde55c4c62fa3079f7e2a381fb3ca2a9786b1c3da750cf3640b` |

Two builds with DuckDB 1.5.6 produced byte-identical corpus and report files. Records are sorted by
numeric work ID. A different `extended.jsonl` can change the result.

## Record format

Each UTF-8 line is one JSON object with exactly these fields.

| Field | Meaning |
| --- | --- |
| `id` | OpenAlex work ID such as `W123` |
| `title`, `authors`, `year`, `field` | Attribution and primary field from the extended catalog |
| `url` | HTTPS DOI link to the original publication |
| `license` | `cc-by` as recorded by OpenAlex |
| `text` | Complete cleaned abstract with at most 8,000 characters |

Curated notes use the same format with IDs starting with `note-` and the label `original-note`. They
are maintained separately and paraphrase their linked sources.

## Selection

Every record that passes the checks is included. There is no sampling, citation threshold, field
quota or topic-specific rule.

| Step | Remaining |
| --- | ---: |
| Records in the three Parquet files | 937,300 |
| Articles and reviews without a retraction, paratext or expansion-pack flag | 379,844 |
| With an abstract index | 248,686 |
| Primary location is open, published and labeled `cc-by` | 55,644 |
| Primary location is a journal and its metadata comes from Crossref | 53,458 |
| Language label is English | 50,232 |
| Present in `extended.jsonl` | 50,189 |
| Passed provenance and text checks | 45,764 |
| After removing duplicates | **45,756** |

The provenance check requires the same DOI in the work, its primary location, the landing page URL and
the catalog. Every listed author must have a usable name. Works are rejected if another published
location carries a different named license.

The builder decodes each inverted index only if every position from zero occurs exactly once. It
removes known markup tags, invisible characters, a leading “Abstract” heading and trailing keyword lists. It
also restores missing spaces between sentences. It never shortens a long abstract to fit.

The largest rejection groups were short texts (1,859), missing final punctuation (663), failed English
checks (563), and page elements such as contact details or submission dates (288). Other checks cover
truncation, encoding damage, rights statements, repeated sentences, second languages, notices and
abstracts that share no longer word with their title. Each record counts under its first failed check.
The report lists all reasons.

Eight records were removed as duplicates. Four shared an identical abstract with another ID, so the
text could not be assigned reliably. Two repeated a title and year, and two shared at least half of
their longer sentences with an earlier record.

## Coverage

| Published | Abstracts |
| --- | ---: |
| Through 2009 | 1,607 |
| 2010–2019 | 11,916 |
| 2020–2023 | 17,807 |
| 2024–2026 | 14,426 |

The median abstract has 208 whitespace-delimited tokens. The quality
check counts sequences of letters, so a hyphenated word can count twice
toward its minimum of 80. Medicine contributes 10,462 records (22.9%), while Chemical
Engineering has 91 and Veterinary has 131. Report retrieval quality by field because an overall score
mostly reflects the large ones.

## Fixed German questions

The [German lookup set](../backend/evals/rag_questions_de.json) has one target
per field. Within each field we chose the work with the smallest SHA-256 of
its OpenAlex ID, including the leading `W`. The selection uses the entire
corpus above. It was fixed before measuring retrieval.

A separate model saw only the English title and bibliographic identifiers
for each target. It wrote a question in German without looking at the
abstracts or search results. Four questions were edited to stay closer to
the scope of the titles. The file records field and target ID for evaluation.
Only the question goes to the search function.

This checks whether a German paraphrase can lead back to a known work
through its English abstract. There can be other useful results. One
question per field cannot establish how well a subject is covered. These
are model-written questions, and the targets come from titles. They are
unsuitable for estimating real users' success rates.

## License and provenance limits

OpenAlex releases [its own data under CC0](https://help.openalex.org/data/licenses/). Its
[attribute reference](https://help.openalex.org/data/works/attributes/) says that it “does not ship
plaintext abstracts for legal reasons” and tells users to reconstruct them from
`abstract_inverted_index`. The CC0 statement should therefore not be read as a license for the
abstract text.

The [location license](https://help.openalex.org/data/works/open-access/) is the license OpenAlex found
for that copy. It can be wrong, and it does not show that the abstract itself is covered. A
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) license requires attribution and an indication
of changes. The records retain authors, title and DOI link for this purpose, and the cleanup above is a
change to the source text. The label omits the license version.

A one-time check on 24 December 2026 compared 200 records, the first in SHA-256 order of their IDs, with
the [Crossref REST API](https://www.crossref.org/documentation/retrieve-metadata/rest-api/). All 200
DOIs resolved to journal articles with the same title apart from markup.

| License links in the Crossref record | Records |
| --- | ---: |
| Includes a CC BY link | 171 |
| None recorded | 22 |
| Publisher terms or text-mining links only | 6 |
| CC BY-NC-SA only | 1 |

The label was therefore not independently confirmed for 29 records, including one direct conflict.
Check the publisher page before reusing a particular abstract.

When this file is configured as an extra corpus, the
[passage agent](../backend/src/abundance_research/adapters/local_corpus.py)
searches the abstracts locally. It returns bibliographic details such as title,
year, DOI and URL. DeepSearch can send these details to a provider to find
and read a public original. The indexed abstract text stays local. Only
documents explicitly marked `original-note` can leave the passage agent as
text. Check the applicable terms before using another collection.

## Quality limits

- Abstracts leave out methods, data and qualifications found in the full paper. A matching passage
  supports a statement about the abstract only.
- Retraction status comes from the October 2026 snapshot and title checks. Later notices are missing.
- The rules favor well-formed English prose. Short, bulleted and non-English abstracts are
  underrepresented.
- Some mathematical notation and spacing remain irregular. OpenAlex notes that abstracts can contain
  trailing text from the source page, and the checks cannot catch every case.
- The three files are a convenience sample. Do not use the counts to estimate research output.

The [tests](../backend/tests/test_rag_corpus.py) use invented prose and synthetic Parquet files. They
cover decoding, each main rejection group, provenance conflicts, duplicates and repeat builds.

```bash
python -m pytest -q tests/test_rag_corpus.py
```
