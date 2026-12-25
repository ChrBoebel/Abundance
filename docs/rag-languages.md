# Portuguese and Spanish abstracts for retrieval

This optional supplement adds Portuguese and Spanish abstracts from the 39 pinned
[atlas](atlas.md) files. It extends a corpus that already holds the English and
[German](rag-german.md) records. The larger file is opt-in. The original
collection remains usable with its existing index.

## What the filters retained

The [build report](quality/rag-atlas-pt-es.json) counts 33,810 candidate
records from the pinned snapshot. The final 21,897 span 26 fields and
publication years 1941–2026. They comprise 21,895 articles and two reviews.

| OpenAlex language | Candidates | Retained | Most frequent reasons for rejection |
| --- | ---: | ---: | --- |
| Portuguese | 20,145 | 14,002 | Language check (1,723), fewer than 80 words (1,592) |
| Spanish | 13,665 | 7,895 | Fewer than 80 words (1,826), language check (1,642) |

Within the supplement the builder removed 18 identical abstracts, one
near-duplicate and one repeated title and year. Another 26 records matched
the authors and year of an earlier record. They remain possible translations.
Treating a second language edition as an independent study would overstate
the evidence.

The combined input contains **521,736 abstracts**. Its SHA-256 is
`da02a8d0d3f894e1e122b86c82f5fe4c18ff7c8a449bfd36a55d6521203ef8db`.
The 499,839 existing documents appear first in their original order.
The [publication-notice audit](notices.md) found no additional matches
in the two new languages. This result is limited to the dated release and
the original DOI of each work.

Two local builds produced byte-identical supplements and reports. The
combined file also reproduced its digest. For a separate offset check,
16 queries retrieved 71 passages through the lexical index. All 71 ranges
selected the exact text of the corresponding record. This check covers
text binding only.

## Second language check

The [language audit](quality/rag-language-audit.json) ran a separate
detector on all four sets after selection. The detector received only
the abstract. The expected label came from the snapshot. For the two
new languages, the audit recovered the labels by ID from the 39 pinned
input files and verified the counts against the build.

| Expected language | Abstracts | Same leading language | Different or unknown | Detector error | No flag |
| --- | ---: | ---: | ---: | ---: | ---: |
| English | 499,013 | 499,001 | 6 | 6 | 498,674 |
| German | 826 | 826 | 0 | 0 | 816 |
| Portuguese | 14,002 | 14,002 | 0 | 0 | 13,693 |
| Spanish | 7,895 | 7,882 | 13 | 0 | 7,251 |

Of the **521,736 abstracts**, 1,302 triggered at least one flag. A flag
means a mismatch, a detector failure, an unreliable result, a leading
language share below 90%, or a known second language at 10% or more.
Flags can overlap. Among the Spanish records the first language was
Galician in seven cases, Catalan in five and unknown in one. The six
English disagreements were five Afrikaans and one Hungarian.

These are disagreements between two automated methods. Neither supplies
a human reference label. The audit leaves the frozen inputs unchanged.
For example, a title in another language, technical notation and text in
two languages can all complicate interpretation. The Spanish records have
the highest share of flags and warrant the closest review.

To reproduce the [audit](../backend/evals/corpus_languages.py), use the
snapshot extras and install the optional detector in the evaluation
environment. From `backend/`, run the following after building all files.

```bash
python -m pip install pycld2==0.42
python -m evals.corpus_languages --workers 2
```

## Damaged text

All six detector errors were English abstracts containing U+FFFE. A
second pass searched all 521,736 texts and titles for Unicode
noncharacters and counted U+FFFD separately. It found the same six
texts, no affected titles and no U+FFFD. The 19 language disagreements
remain searchable. A difference between two classifiers alone cannot
establish that a text is damaged.

The [exclusion list](../backend/src/abundance_research/adapters/text_exclusions.py)
binds each affected document ID to the SHA-256 of its exact text. The
[retriever](../backend/src/abundance_research/adapters/local_corpus.py)
checks each listed document present in the index before searching. At
the four pinned corpus digests a missing, invalid or mismatched list
disables the affected corpus. The catalog can still find the work and
DeepSearch can still open the original.

The combined input therefore has **521,730 searchable abstract texts**.
The nine affected passages keep their original row numbers, so stored
vectors still match the index. They still contribute to word statistics.
Both methods remove them from consideration before choosing the top
results. The run manifest records a separate identifier computed from
the corpus and list digests. Benchmark targets stay in the denominator
and `excluded_targets` gives their count. A new corpus digest needs a new
scan and an explicit entry in the adapter's table.

We tested all nine affected passages on both the English and the
[four-language vector index](rag-vectors.md#checks-on-the-full-atlas).
The query for each passage was its first 210 characters, kept on the
local machine. With the filter temporarily disabled in an isolated test
process, all nine queries returned an affected passage in the first
five results in each method. With the filter active, none did. For
both FTS5 and E5 the remaining order and scores matched the unfiltered
ranking with the excluded rows removed. The test did not edit either
index.

To check the list independently from `backend/`, run this after building
the combined file. It prints only counts.

```bash
python - <<'PY'
from hashlib import sha256
from operator import itemgetter
from pathlib import Path
import json, lzma, re

path = Path("src/abundance_research/resources/text-exclusions.json.xz")
expected = json.loads(lzma.decompress(path.read_bytes()))
ends = "".join(chr(n) + chr(n + 1) for n in range(0xfffe, 0x110000, 65536))
pattern = re.compile("[\ufdd0-\ufdef" + ends + "]")
damaged = []
with Path("data/rag/atlas-en-de-pt-es.jsonl").open(encoding="utf-8") as f:
    for count, line in enumerate(f, 1):
        work = json.loads(line)
        assert not pattern.search(work["title"])
        assert "\ufffd" not in work["text"] + work["title"]
        if pattern.search(work["text"]):
            digest = sha256(work["text"].encode()).hexdigest()
            damaged.append(dict(id=work["id"], sha256=digest, reason="unicode_noncharacter"))
by_id = itemgetter("id")
assert count == 521736 and sorted(damaged, key=by_id) == sorted(expected, key=by_id)
print(count, len(damaged))
PY
```

## Retrieving a known work

After building the vectors for the combined file, run
`python -m evals.rag_languages` from `backend/`. The
[evaluation](../backend/evals/rag_languages.py) selects the 50 lowest
SHA-256 digests of work IDs per abstract language. The query contains only
the full title. It reports ranks one and five, other results only and
empty results separately for word search and combined search. Missing
vectors or a switch to lexical search invalidate the comparison.

On 25 December 2026 both methods searched the same 521,736-abstract
file. The [measured results](quality/rag-atlas-languages.json) include
the corpus hashes, model and exclusion versions. None of the 200 targets
was excluded. Each row represents 50 title queries.

| Abstract language | FTS5 first | FTS5 top five | FTS5 + E5 first | FTS5 + E5 top five |
| --- | ---: | ---: | ---: | ---: |
| English | 43 | 46 | 44 | 46 |
| German | 41 | 45 | 44 | 45 |
| Portuguese | 37 | 41 | 39 | 45 |
| Spanish | 41 | 45 | 44 | 48 |

Adding E5 increased the number of targets in the first five by four
in Portuguese and three in Spanish. The German and English top-five
counts stayed the same. The combined method always returned a result.
Between two and five queries per language still returned only other
works. The [German questions about English abstracts](rag-vectors.md#what-changed-on-atlas)
were substantially harder.

The title can be in a different language from the abstract. The index
knows the title and can reduce the required word overlap for that work.
This tests recovery of known works. It cannot establish how well a free
question in another language will be answered.

## Measure and build

Build `atlas-en-de.jsonl` [as described there](rag-german.md#measure-and-build), then run from `backend/`.
The first command prints the complete report as JSON and writes no files.

```bash
python scripts/build_language_supplement.py --dry-run
python scripts/build_language_supplement.py --combined data/rag/atlas-en-de-pt-es.jsonl
```

| File | Content |
| --- | --- |
| `backend/data/rag/atlas-pt-es.jsonl` | New records of both languages, sorted by numeric work ID |
| `docs/quality/rag-atlas-pt-es.json` | Aggregate counts and hashes without titles or text |
| `backend/data/rag/atlas-en-de-pt-es.jsonl` | Exact bytes of `atlas-en-de.jsonl` followed by the new records, only with `--combined` |

The unchanged beginning allows the [vector build](rag-vectors.md) to reuse the vectors of the base
corpus. The [builder](../backend/scripts/build_language_supplement.py) holds only the language rules. All
other steps and options come from the [German supplement](../backend/scripts/build_german_supplement.py),
including verified inputs, `--replace` and `--against` for another base.

The report lists candidates, rejection reasons and retained documents for each language under
`languages`. Check these before accepting the supplement. No threshold was lowered to gain records.

## Selection

Source, access, license, DOI and author checks match the [English corpus](rag-corpus.md#selection), as do
the limits for words, characters, sentences and function words. The label must be `pt` or `es`, and the
text must confirm it.

- Portuguese and Spanish share many function words. Words that belong to only one of them decide which
  language a text is in. Galician texts are rejected.
- One sentence in the other language, English, Catalan, French or Italian rejects the whole record.
  Names and quoted titles inside a sentence are allowed.
- A text without any accent is rejected, as are undecoded characters and question marks inside words.
- Statements about rights holders, licenses, submission dates and withdrawals are rejected in both
  languages. Copyright law or the date of a decree remain valid subjects.
- Corrections, retractions, book reviews, letters and replies are recognized by title. Clinical and
  agricultural titles such as “Corrección de” or “Respuesta a la” are not.

A record is dropped if its ID, DOI link, text or combination of title and year already occurs in the base
corpus. Duplicates among the new records follow the English rules across both languages.

## Limits

- The records keep the label `cc-by` and never `original-note`. The passage agent searches the text
  locally and passes on bibliographic details only. The
  [license limits](rag-corpus.md#license-and-provenance-limits) apply without change.
- The word lists were tuned on synthetic examples. Short texts, code-switching
  and dialects can make both the source labels and the filters unreliable.
- A translation with its own DOI cannot be proven. The report field
  `same_authors_and_year_in_base_corpus` counts retained works that share all authors and the year with a
  record of the base.
- The title check leaves open how well Portuguese and Spanish research
  questions work. The lexical index uses stemming rules for German and
  English.

The [tests](../backend/tests/test_language_supplement.py) use invented abstracts and synthetic files.

```bash
python -m pytest -q tests/test_language_supplement.py tests/test_german_supplement.py
```
