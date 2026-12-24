# German abstracts for retrieval

This optional supplement adds **826 German abstracts** from 1946–2026 to the
[English Atlas corpus](atlas.md#local-passage-corpus). The combined file holds
**499,839 abstracts**. The language labels come from OpenAlex. The German
subset covers all 26 fields, with 265 articles in social sciences, 125 in
medicine and only one each in veterinary medicine and in immunology and
microbiology. The [aggregate report](quality/rag-atlas-de.json) includes
field counts, exclusions, source versions and checksums.

| Selection, in order | Records retained |
| --- | ---: |
| Snapshot rows in 39 pinned files | 12,342,575 |
| Eligible article or review with abstract index, journal, OA and license metadata | 659,594 |
| German label | 2,603 |
| Present in the catalog | 2,584 |
| Passed provenance and text checks | 833 |
| After removing seven records with shared text | **826** |

The largest rejection groups were short texts (711), failed German language
checks (426), title notices (240) and incomplete endings (181). The filters
favor longer prose. Six retained works have the same authors and year as an
English record. That is a reason to check for translations.

## Measure and build

Build the atlas catalog and the English abstracts [as described there](atlas.md#steps), then run from
`backend/`. The first command prints the complete report as JSON and writes no files.

```bash
python scripts/build_german_supplement.py --dry-run
python scripts/build_german_supplement.py --combined data/rag/atlas-en-de.jsonl
```

| File | Content |
| --- | --- |
| `backend/data/rag/atlas-de.jsonl` | German records alone, sorted by numeric work ID |
| `docs/quality/rag-atlas-de.json` | Aggregate counts and hashes without titles or text |
| `backend/data/rag/atlas-en-de.jsonl` | Exact bytes of the English corpus followed by the German records, only with `--combined` |

The [builder](../backend/scripts/build_german_supplement.py) has no download option and builds no
vectors. It verifies every pinned file, the catalog checksum and the pins behind the catalog. Existing
files are kept unless `--replace` is given. Inputs can never be chosen as outputs, and nothing is
replaced before all new files are complete.

`--against` selects another English corpus for the comparison. The report records its SHA-256 and
number of documents. Compare the hash with the report of the English build. After a rebuild of the
English corpus, rebuild the supplement too.

DeepSearch reads one optional corpus file. Set `ABUNDANCE_RAG_CORPUS` to the combined file to search
both languages, or to `atlas-de.jsonl` for German alone. Vectors belong to one corpus file, so the
combined file needs its own [vector build](rag-vectors.md).

Two builds reproduced the same German file and report byte for byte.
The SHA-256 of the concatenation was checked independently by streaming
the English file followed by the German file.

| Local file | SHA-256 |
| --- | --- |
| `atlas-de.jsonl` | `a4a01263183192b72b0f2e196ac05c2127b70c81eadc96d5d592047314bf8213` |
| `atlas-en-de.jsonl` | `4e3f96c8814b1f6122608274e5f31eb474554aa3309fa242f934847cc1bf7bf5` |

## Selection

Type, access, `cc-by` label, journal, Crossref, DOI, author and license checks are the same as for the
[English corpus](rag-corpus.md#selection). Both require 400 to 8,000 characters, at least
three sentences and at least 80 sequences of letters. The report's `words` statistic
splits at whitespace. Hyphens and punctuation can separate sequences within a single
whitespace token. Nine records contain fewer than 80 whitespace tokens, and the median is 151.

- The language label must be `de`. Common German words must make up a fifth of the text and at least
  8% of every quarter.
- A sentence with mostly English function words rejects the whole record. Quoted English titles inside a
  German sentence are allowed.
- A text without any umlaut or ß is rejected, as are undecoded characters and repeated leftovers of
  line-break hyphenation.
- Headings, keyword lists, rights statements, submission dates, withdrawals, book reviews and
  corrections are recognized in German and English.
- Abbreviations and ordinals such as “z. B.” and “19. Jahrhundert” do not count as sentence ends.

A record is dropped if its ID, link, text or combination of title and year already occurs in the
English corpus. Shared texts, repeated titles and near-duplicates within the supplement follow the
English rules.

## Looking up the source of a German abstract

The [title test](quality/rag-atlas-de-titles.json) used up to ten works per
field in the German supplement alone. Small fields reduce the total to 190.
It searched the 1,144 passages with each selected work's title and compared
the returned work IDs with the expected one.

| Search | First result | First five | No results |
| --- | ---: | ---: | ---: |
| FTS5 | 169/190 | 177/190 | 8/190 |
| FTS5 plus local multilingual E5 | 171/190 | 179/190 | 8/190 |

Run after [building vectors](rag-vectors.md) for the German file.

```bash
python -m evals.rag_retrieval data/rag/atlas-de.jsonl
```

The query shares words with the answer and may repeat an entire phrase.
These results measure known-item lookup in a small corpus. They cannot
predict performance on research questions or in the combined index.

## Limits

- The records keep the label `cc-by` and never `original-note`. The passage agent therefore searches
  the text locally and passes on bibliographic details only. The
  [license limits](rag-corpus.md#license-and-provenance-limits) apply without change.
- A translation with its own DOI cannot be proven from this metadata. The report field
  `same_authors_and_year_in_english_corpus` counts retained works that share all authors and the year
  with an English record. Such a pair may be one study and should not count as independent evidence.
- German texts with another language label are not searched for. Strict rules also drop some good
  texts, for example those that mention the English word “abstract”.
- Compounds can lower the count of letter sequences for a German text of a given length.

The [tests](../backend/tests/test_german_supplement.py) use invented prose and synthetic Parquet files.

```bash
python -m pytest -q tests/test_german_supplement.py
```
