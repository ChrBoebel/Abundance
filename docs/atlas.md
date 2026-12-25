# Atlas · 6,808,154 publications across 26 fields

The atlas is an optional larger stage of the [scholarly dataset](dataset.md). It merges the API export
with the three snapshot files used for `extended.jsonl` and the additional files listed in
[atlas-shards.json](../backend/scripts/atlas-shards.json). The existing exports keep their names and content.

![Abundance shows 203,565 hits for Deep Learning in the full Atlas. The selected Nature paper connects to other works in the results and to its local citation network.](../assets/abundance-atlas.png)

This search on 25 December 2026 used the hybrid index and sorted by citation count.
The selected paper has 117,394 citations in its metadata. Atlas resolves 5,031
incoming links locally. The difference matters when following references
in a [partial citation graph](field-coverage.md).

Each pin is an object with the strings `date`, `part` and `sha256` and the integer `size`. The list
contains only additional files from the snapshot revision in the
[supplement builder](../backend/scripts/extend_snapshot.py).

The [source snapshot](https://huggingface.co/datasets/hashassemble/openalex-snapshot-2026-10-16/tree/8eb855a6543d1aff38d1e6bb906f481406e1125b)
is a third-party mirror of the October 2026 OpenAlex Works data. We pinned 36
additional parts across 21 update dates. Within each date we excluded the three
existing parts and sorted the rest by the SHA-256 of
`abundance:YYYY-MM-DD:NNNN`, where NNNN is the zero-padded part number.
The pins retain that order. The dates and counts were chosen to span several
large partitions within a local disk budget. An update date is not a
publication date. Treat this as a convenience sample.

The additional input is 24,605,612,299 bytes. The entire input cache needs
26,692,734,685 bytes, plus space for the original API selection, the exports
and indexes. The first step does not require an embedding or generation API.
Both steps verify all input parts. The separate 603,095-work and 45,756-abstract
exports still reproduced their [catalog](dataset.md) and
[corpus](rag-corpus.md) checksums after the importer was refactored.

## What the import produced

The [offline audit](quality/atlas.json) resolved references in two passes
on 24 December 2026. The 5,377,947,957-byte export starts with the exact
709,124,675 bytes of the earlier 603,095-work export. Counts overlap, so
adding these two collection sizes would count those records twice.

| Property | Measured count |
| --- | ---: |
| Raw snapshot rows examined | 12,342,575 |
| Filtered out / invalid / duplicate rows | 5,713,466 / 2,548 / 10,402 |
| New works added to the 191,995 API records | 6,616,159 |
| Unique work IDs | 6,808,154 |
| With a DOI | 5,299,909 (77.85%) |
| Marked open access | 3,091,389 (45.41%) |
| Published 2024–2026 | 1,162,852 |
| References recorded / resolved inside Atlas | 132,297,360 / 16,840,305 |
| Works without an incoming or outgoing local citation | 3,458,767 (50.80%) |
| Works with zero recorded citations | 2,801,187 (41.14%) |

Coverage varies considerably. Medicine has 1,407,488 records, computer science
404,982 and veterinary science 23,309. Of the local links, 95,723 point to
a later publication year. Version dates and source metadata can disagree.
The year check flags such links without reversing their direction.
There are 22,497 records sharing a normalized title and year with another
work. This signal alone cannot identify duplicates.

The import took 22 min 27 s after downloads on a shared host. The audit
took 8 min 20 s and peaked at about 1.73 GiB RSS. Its schema checks and
hashes verify the export against the inputs. They cannot establish that
the upstream publications are correct, peer reviewed or freely reusable.

A separate [publication status check](notices.md) compared original DOIs
against Retraction Watch after the snapshot. It identified 11 retractions,
including one in the English passage collection.

## Local passage corpus

The [second-stage report](quality/rag-atlas.json) records the filtering
decisions and the SHA-256 digest of each input file. Starting from the
12,342,575 snapshot rows, 565,518 met the initial journal, language, access
and license filters. Of those, 564,691 matched the catalog. Quality checks
removed another 65,222 records. We removed 390 copies of shared abstracts,
39 title-and-year duplicates and 27 near-duplicates.

The result is **499,013 English abstracts** from 488,757 articles and 10,256
reviews across 26 fields. They cover publication years from 1898 to 2026,
with a median of 209 words per abstract. This is a subset of Atlas, so do
not add these counts to the publication count. Medicine contributes 127,858
abstracts, compared with 1,134 in chemical engineering.

The [German supplement](rag-german.md) adds 826 articles from the same
source files. The combined index input holds **499,839 abstracts**. Its
first 499,013 records are exactly the English file, in the same order.
The [Portuguese and Spanish supplement](rag-languages.md) adds another
21,897 abstracts. This brings the optional four-language input to
**521,736 abstracts**, all from works already in the catalog. A separate
[text check](rag-languages.md#damaged-text) identified six damaged English
documents. Their nine passages are excluded from search. This leaves
**521,730 searchable texts** in the combined file.

An independent pass recomputed the output digest, checked all field totals,
confirmed unique work IDs and unique exact texts, and found all 26 targets
of the earlier [German question set](rag-vectors.md#carry-the-same-questions-to-a-larger-corpus).
Combined word and vector search recovered 10 targets in the first five
on the English Atlas and nine on the four-language index. The earlier
45,756-abstract collection recovered 14. See the [build checks](rag-vectors.md#checks-on-the-full-atlas)
and [retrieval results](rag-vectors.md#what-changed-on-atlas).

Each record contains a reconstructed abstract. The upstream
`cc-by` label is a selection filter. The [license spot check](rag-corpus.md)
on the smaller collection found conflicting information. Keep the text,
its indexes and its embeddings private. The public text exclusion list
contains work identifiers, text digests and a reason code.

## Steps

Build `works.jsonl` as described in the [dataset guide](dataset.md#build-resume-and-refresh). Then run from
`backend/` with the snapshot extra installed.

```bash
python scripts/build_atlas.py catalog --download
python scripts/audit_corpus.py data/atlas.jsonl --min-works 6808154 --min-local-links 16840305
python scripts/build_atlas.py abstracts
```

Omit `--download` to work offline. The [builder](../backend/scripts/build_atlas.py) then stops if a pinned
file is missing. Every run verifies the size and SHA-256 of all files. An existing result is kept unless
`--replace` is given. `--data-dir`, `--cache-dir` and `--pins` accept independent paths, and `abstracts`
also accepts `--report`.

| Step | Output |
| --- | --- |
| `catalog` | `data/atlas.jsonl` and `data/atlas.manifest.json` |
| `abstracts` | `data/rag/atlas.jsonl` and `docs/quality/rag-atlas.json` |

The catalog begins with the same bytes as an `extended.jsonl` built from the same API export. The first
work ID or DOI wins, in the order of the built-in files followed by the pins. The second step requires a
catalog built from the same pins. It applies the rules of the [abstract corpus](rag-corpus.md) without
changes and removes duplicates across all files.

The abstract step reads one Parquet file at a time and keeps candidate text in a temporary directory
under the cache. Results replace earlier files only after all checksums and checks succeed.

For local semantic passage retrieval, install the same model as for the
title index below. Use a private cache and run from `backend/`.

```bash
export RAG_INDEX_DIR="$HOME/.cache/abundance/rag-index"
python -m abundance_research.adapters.passage_vectors data/rag/atlas.jsonl --workers 4
```

## Search the larger export

On [780 fixed title queries](title-hints.md#repeat-the-same-queries-on-atlas),
hybrid search put the target first 586 times on Atlas, down from 684 on the
earlier catalog. Another 141 targets still made the first ten on Atlas. The
[citation test](atlas-citations.md) sampled 500 other works from the
larger catalog. Adding E5 to short lists recovered more cited works, but
missed the speed and accuracy targets for changing the catalog agent.

The atlas is opt-in. The automatic dataset selector never picks it up.
After installing the [multilingual dependencies and model](search.md#multilingual-title-search),
run the following commands from `backend/` on Linux or macOS.

```bash
export SCHOLAR_DATASET=atlas
python -m abundance_research.scholar_multilingual --workers 6 --threads 1 --no-block-cache
python scholar_server.py
```

The first command with Python builds SQLite and the local SVD projection if
needed. Each E5 title vector adds 1,536 bytes. The disk-saving option reads
existing cached blocks and appends any new blocks directly to a temporary
matrix. Run the same command after an interruption. It checks row norms,
resumes at the first incomplete or invalid block and publishes the completed
array with a rename. Keep the underlying export unchanged during a build.
Use fewer workers on smaller hosts. With multiple workers the total number
of inference threads is limited to six. Omit the multilingual step for a
lexical and SVD index alone.

### Checking a resumed E5 build

On 25 December 2026 the title builder resumed at row 6,164,480. The
finished array held **6,808,154 × 384** float32 values in 10,457,324,672
bytes including the NumPy header. All rows contained finite values. The
largest absolute difference between a row's L2 norm and one was 1.79 × 10⁻⁷.

Two comparisons checked that the vectors still matched the catalog order.

- The first 602,112 rows were bit-for-bit equal to the corresponding rows
  from the 603,095-work index. This covers all 147 complete blocks of the
  earlier build. Adding titles changes the batches in its final partial block.
- A separate pass encoded six blocks again with the pinned local model and
  one thread. All **21,082** vectors matched bit for bit. The zero-based
  starting rows were 0, 602,112, 3,403,776, 6,160,384, 6,164,480 and
  6,807,552. This covers both sides of the interruption and the final
  602 titles.

To repeat the second check, read up to 4,096 titles ordered by SQLite
`rowid` at each starting row. Use [`encode_titles`](../backend/src/abundance_research/scholar_multilingual.py)
on the whole block so that each title has the same padding as in the build.
Compare its bytes with the same slice of the memory-mapped array. The
SHA-256 of all vector bytes in row order, excluding the header, was
`a2a76d99f8c840964d75fca2593e1def83c25871fb773d259a1e6eac348b9a8e`.
This fingerprint describes one build. Hardware and runtime versions can
affect floating-point results. Only the six blocks were re-encoded.

## Operating a large index

For a private server, follow the [prepared DeepSearch startup](atlas-private.md).
It checks the title index, passage indexes and vectors before opening the
port. The following notes describe startup on the regular catalog server.

The first request opens the selected index. Call
`GET /api/v1/scholar/stats` before sending traffic and probe each search
method you use. Statistics can be available while the background thread is
still preparing the vector indexes. A query can occupy one of four search
slots while it waits for its own matrix. Test a cold restart as well as a
warm server.

At 250,000 works or more, each worker can keep a signed one-byte copy of
each vector component, plus eight bytes per row for scale and error.
At this size that is about 0.93 GB for SVD and 2.67 GB more for E5.
The [shortlist](../backend/src/abundance_research/scholar_vectors.py) uses
the reconstruction error of each row and the query norm to rule out rows
that cannot enter the top results. It scores the remaining candidates with
the original floating-point vectors. Equal scores prefer the lower row ID.
The original files stay on disk.

The same worker can cache BM25 contributions for frequent stems drawn
from catalog metadata. The cache holds up to 30 million postings. User
queries never populate it. The memory check for a vector copy uses the
smaller of host and detected Linux cgroup headroom. It skips a copy
requiring over half that space. That check cannot predict the memory
other workers will subsequently need. Start with one worker. On a
constrained host use `SCHOLAR_SEARCH_MEMORY=0` to skip both the vector
copies and the BM25 cache. Searches then scan the original arrays.

From `backend/`, compare full responses, including result order, counts
and profiles, against the same index with both optimizations disabled.
Pass the directory containing `papers.db` and `filters-v2.npz`.

```bash
python -m evals.atlas_latency /path/to/index --verify
```

This benchmark runs in process and exercises lexical and SVD searches.
It excludes HTTP overhead and multilingual inference. The
[regression tests](../backend/tests/test_scholar_speed.py) also cover
ties, an interrupted startup, memory limits and damaged vector files.

### Measured search times on Atlas

The [15-case run](quality/atlas-latency.json) on 25 December 2026 used
an eight-core Linux host and one BLAS thread. Loading and warming the
catalog together took 99.6 seconds. The process reported 4.37 GB of private
memory at that point. All three repetitions of each case matched the
full-scan response, including result order, total count and profile.

| Query with profile | Matches | Median of three requests, one at a time |
| --- | ---: | ---: |
| Empty query | 6,808,154 | 385 ms |
| Deep Learning, lexical | 203,565 | 384 ms |
| Deep Learning, hybrid | 203,565 | 911 ms |
| Climate Change, by citations | 186,727 | 775 ms |
| Neuroplasticity | 2,874 | 458 ms |
| science | 2,484,485 | 1,088 ms |
| what is the impact of social media on mental health | 1,573,171 | 1,574 ms |

With four queries in flight, the same mix of 15 took **4,971 ms per
request at the median** and up to **6,830 ms**. Concurrency remains a
limit on this machine. Each full scan ran just once for comparison,
after its three accelerated runs. The operating system could still have
cached the matrix. Some full scans were faster, and those individual
timings do not establish a general speedup.

### What happens when filters change quickly?

Closing a request in the browser can leave the index working on it.
Four abandoned requests can occupy all four slots. In one browser test,
following a citation, changing the year and immediately going back left
two paper lookups and two searches running. The next search received a 503.

The [results page](../frontend/components/scholar/Explorer.tsx) now updates
the address and controls immediately, then waits 225 ms after the last
change to year, field or open access before querying the local catalog.
Submitting a new query cancels the pending timer and starts immediately.
Each filter change retains its own browser history entry.
[Browser tests](../frontend/e2e/filters.e2e.ts) check the outgoing queries,
navigation and late replies with a controlled clock.

Requests already running can still overlap. With `RESEARCH_BACKEND_URL`
set, a busy catalog returns a visible error with a retry button. The app
never substitutes the sample catalog for a failed request to that service.

### Does the shortlist change semantic results?

On 25 December 2026 we checked the first 100 neighbors for each of the
[26 German questions](../backend/evals/scholar_de.json) twice. One search
considered all 6,808,154 works. The other considered the 1,631,750 open
access works published from 2020 onward. All **5,200 positions** matched
the full calculation, including row order and every byte of the scores.

To reproduce the reference ranking, encode each original question once
with [`NeuralIndex.vector`](../backend/src/abundance_research/scholar_multilingual.py).
Compute `np.einsum("ij,j->i", block, vector)` for every block of 2,048
original float32 rows, including the final partial block. Concatenate the
scores in catalog order. Use `np.argsort(-scores, kind="stable")` to
preserve the smaller row ID on ties. For each filter, take the first 100
eligible rows with positive scores and compare them and their scores to
`Shortlist.nearest`. The comparison tests whether acceleration changes
the results. The [fixed-target test](search.md#fixed-target-test) measures
how often those results contain a particular paper.
