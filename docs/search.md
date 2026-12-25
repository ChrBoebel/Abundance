# Local scholarly search

The FastAPI service searches [OpenAlex metadata](dataset.md) from the local filesystem. Index building, retrieval, ranking, citation lookup and evaluation run without network access or provider credentials. These routes never start a research run. The separate Crossref option in the web client sends queries to Crossref.

## What the tests cover

| Reader task | Evidence | Limitation |
| --- | --- | --- |
| Recover a particular work from three words in its title | [780 OpenAlex queries](title-hints.md). Hybrid placed 684 targets first on 603,095 works and 586 on Atlas. BM25 placed 634 and 495 first respectively. | Query terms came from the target title. |
| Find papers cited by a different paper | [1,000 BEIR SCIDOCS queries](scidocs.md). E5 found at least one labeled citation in the top ten for 487 queries, BM25 for 431 and hybrid for 401. | The test uses only titles and sampled citation labels. |
| Explore a topic from a German question | [26 questions](#pooled-title-relevance). E5 found a directly related title in the top five for 20 questions according to the median model judgment. | Three passes of the same model rated titles without full texts. |
| Explore a question with two distinct aspects | On [52 held-out questions](lesepfad.md#the-same-52-questions-on-atlas), 47 of 260 reading-list titles matched both topics on 603,095 works. On Atlas, 80 matched. | At least one title matched on 22 and 30 lists respectively. Word matches cannot establish a relationship or answer the question. |

These tasks reward different behavior. The result of known-paper lookup alone
would have hidden the loss against BM25 on the independent citation task.

## Prepare the index

Use the backend Python environment with SQLite FTS5 support. From the repository root, run the following commands after installing the [backend dependencies](../backend/README.md).

```bash
cd backend
python -m abundance_research.scholar
python scholar_server.py
```

The standalone catalog process loads no provider credentials. With `SCHOLAR_DATASET=auto`, the indexer and HTTP routes select `extended.jsonl` if it is at least as new as `works.jsonl` or the latter is absent. Otherwise they use `works.jsonl`, falling back to the bundled [26,000-work catalog](dataset.md#compact-offline-catalog) and finally `sample.jsonl`. Select a specific file by setting `SCHOLAR_DATASET` to `sample`, `catalog`, `works`, `extended` or [`atlas`](atlas.md#search-the-larger-export). The last option is always explicit. See [dataset preparation](dataset.md) to build the larger collection. The Docker image includes both bundled files. To use a larger collection in the demo container, mount it at `/app/data/works.jsonl` and set `SCHOLAR_DATASET=works` on the catalog service.

The first request builds a missing index. For larger imports, prebuild before starting the API so clients avoid the initial wait. Run the prebuild under the same user, file paths and cache settings as the backend. Set `SCHOLAR_CACHE_DIR` to a writable private directory to override `~/.cache/abundance/scholar`. The container uses `/app/scholar-cache`. A directory holds one SQLite database, two numeric NumPy arrays, a JSON vocabulary and compact filter data. An optional E5 title matrix lives beside them. A schema version and the source path, inode, size and modification time identify each generation. Replacing the source triggers a new build. Each build publishes its directory atomically. Old generations remain on disk so in-flight requests can complete. With the service stopped, you can discard stale generations or clear the cache and rebuild.

On the development host the 191,995-record import took about 40 seconds to index and occupied about 625 MiB of cache. The existing index opened in 0.58 seconds. Timings depend on hardware, file cache and corpus size.

Opening an existing extended index without E5 took 24.45 seconds when filters had to be reconstructed from SQLite. The indexer now writes a 10.3 MB `filters-v1.npz` archive. Two subsequent local loads took 0.17 and 0.31 seconds. These timings describe loading the index in a running Python process. They exclude process startup, the initial index build and neural model loading.

## HTTP interface

The three public GET routes return JSON and share four concurrent search slots per worker. Invalid parameters return HTTP 422. The API returns 503 when all slots are busy or the index is unavailable.

`GET /api/v1/scholar/search?q=climate%20change&since=2020&oa=true&limit=12`

| Parameter | Meaning |
| --- | --- |
| `q` | Up to 256 characters. Lexical and hybrid queries use at most 16 distinct non-stopwords. A quoted phrase counts all tokens, including repetitions, toward 16. An empty query browses the collection. DOI and OpenAlex work identifiers support exact lookup, including standard resolver URLs. |
| `field` | Exact primary field from the response's `fields` array, up to 120 characters. Omit for all fields. |
| `since` | Inclusive publication year, 0 to 2100. Defaults to 0. |
| `oa` | `true` for open access, `false` for closed. Omit to include unknowns and both states. |
| `sort` | `relevance` by default, or descending `year` or `citations`. Blank queries default to descending citation count. |
| `offset`, `limit` | Offset 0–10,000, page size 1–50. Defaults are 0 and 20. |
| `method` | `hybrid` by default, `lexical` or `semantic`. The latter requires a built multilingual index and otherwise returns HTTP 503. |
| `translate` | Optional `de-en` for a semantic text query when local translation is enabled. Returns the actual English input as `translatedQuery`. Unsupported modes, identifiers and quoted phrases return 422. |
| `profile` | Set to `true` for field and year counts and the number marked open access across the filtered result set, independent of pagination. |

The response includes the current page in `items`, the filtered match count in `total`, the full collection count in `size`, the list of available `fields` and the selected `method`. Each item follows the [record format](dataset.md#record-format).

`GET /api/v1/scholar/paper?id=W2626778328`

Pass a local work ID of up to 80 characters. An unknown ID returns HTTP 404. The response includes the original `paper`, complete local edge counts (`referenceCount` and `citedByCount`), up to 40 locally resolved `references` and 40 locally resolved `citedBy` works, ordered by global citation count. The source paper retains the IDs present in its export. The extended export includes IDs outside the index. The compact catalog includes only local references. The `related` array contains up to 10 other works with cosine similarity of at least 0.5. Similarity indicates topical proximity and does not imply a citation.

`GET /api/v1/scholar/stats`

Returns the exact index size, counts with a DOI or open-access flag, locally resolved edge count, per-field and per-year histograms, `semanticAvailable` and `translationAvailable`. The Next.js route `/api/scholar?stats=1` exposes the same data. The BFF strips long reference lists from neighboring papers and result rows, preserving them on the selected graph record.

Set `RESEARCH_BACKEND_URL` explicitly when serving a particular catalog.
If the service times out, is busy or sends incomplete data, `/api/scholar`
returns HTTP 503 with an empty body. The query stays in the address bar
for a retry. Only the demo with this variable unset can switch to the
1,008-work sample. A reading path can use the remaining searches after
one fails and lists the gap in its limitations.

The browser endpoint `/api/scholar?sort=citations&limit=36` supports 1–50
results per page and defaults to 12. Each result's `links` lists only IDs
on this page that it cites. Self links, repeated references and links off
the page are omitted. An empty list says nothing about references elsewhere.
The [same projection](../frontend/lib/catalog-links.ts) runs on the sample.
The [local integration test](../scripts/ci.py) checks every edge on this
page against the unabridged records returned by the Python service.

## Identifiers and phrases

Paste an OpenAlex ID, a bare DOI, a DOI with the `doi:` prefix or a resolver link. A resolver path is percent-decoded once. An identifier uses the 256-character bound and counts as a single lookup. On the extended index, all 2,278 percent-encoded resolver links returned exactly their original work ID via HTTP.

For a contiguous phrase, enclose the entire input in matching quotation marks such as `"deep learning"`, `„deep learning“` or `“deep learning”`. In lexical and hybrid modes the server retains stopwords and repetitions and searches the token sequence in a single FTS field. Complete title matches come first, with BM25 ordering within each group. The server skips vector expansion. SQLite's Unicode normalization and Porter stemming still apply, so related word forms can match. The standalone preview requires matching tokens without stemming. Semantic mode compares the submitted text as a whole.

## Ranking

The [page selector](../backend/src/abundance_research/scholar.py) partitions
eligible rows at the end of the requested page. It resolves boundary ties
with the next sort key and preserves index order for complete ties.
It sorts only the retained prefix. Counts and profiles still cover all
eligible rows. [Regression tests](../backend/tests/test_ranking.py)
compare each page with a full sort, including ties and out-of-range pages.

On the 603,095-work index, a 12-row browse by year took 11.4 ms with the
selector and 57.0 ms using a full sort. For a hybrid search for “Deep Learning”
the difference was smaller, 64.7 vs 67.1 ms. These are medians of five
warm calls to `Scholar.search` per implementation in alternating order on
the same host under load. They include SQLite reads and exclude HTTP.

1. **Lexical retrieval** uses SQLite FTS5 with Porter stemming and Unicode tokenization. A short English stop list filters common words. Remaining terms are quoted and combined with OR. BM25 weights title, topics, authors, venue and field by 8, 2, 4, 1 and 1 respectively. User input cannot supply FTS operators.
2. **Vector retrieval** uses latent semantic analysis. The indexer trains TF-IDF and truncated SVD with a fixed seed on up to 30,000 evenly spaced works. Each training document contains the title twice and topic labels once. It projects the full collection into up to 128 dimensions and stores unit-normalized document embeddings. Queries use the same IDF-weighted projections and cosine similarity. These embeddings reflect statistical associations in the metadata. English queries typically work best.
3. **Hybrid ranking** combines the filtered lexical list and up to 100 filtered vector neighbors with cosine similarity of at least 0.65. Each list contributes its weight divided by 30 plus the zero-based rank. Lexical weight is 1 and vector weight is 0.65. The top 150 candidates receive a multiplier of `1 + coverage + complete + phrase + 4 × whole`. Coverage is the share of distinct query terms present in the title. Complete adds one for matching all terms on a multi-term query, even when scattered. Phrase and whole indicate a contiguous match or equality after stopword removal and deduplication. Queries with no usable vector fall back to lexical scores.

## Multilingual title search

The optional [E5 encoder](../backend/src/abundance_research/scholar_multilingual.py) uses the [quantized ONNX model and tokenizer](https://huggingface.co/intfloat/multilingual-e5-small/tree/614241f622f53c4eeff9890bdc4f31cfecc418b3/onnx) from [multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small). Install from the backend directory.

```bash
python -m pip install -e ".[multilingual]"
python -m abundance_research.scholar_multilingual --sample --download
python -m evals.multilingual_retrieval
```

Only `--download` fetches missing files. The loader verifies both SHA-256 digests before use. The downloads total about 130 MiB. This particular int8 artifact targets x86 CPUs. Set `SCHOLAR_E5_DIR` to relocate the files. To embed the active dataset after preparing the model, omit `--sample` and restart the API when the build finishes.

```bash
python -m abundance_research.scholar_multilingual --threads 4
python scholar_server.py
```

The tokenizer prefixes questions with `query: ` and titles with `passage: `, truncating each to 80 tokens. Masked pooling and L2 normalization produce 384-dimensional vectors. The builder keeps reusable blocks of 4,096 titles and publishes the completed matrix atomically. For 603,095 works, the final float32 matrix uses 926 MB and the block cache about as much again. The ordinary SQLite and LSA index uses another 1.6 GB. Leave space for staged output during rebuilds. On Linux and macOS, [`--no-block-cache`](atlas.md#search-the-larger-export) uses a single resumable matrix for new blocks.

The server computes exact cosine similarity against the memory-mapped matrix. It retains up to 100 filtered neighbors with positive similarity. Exact DOI and work-ID lookups bypass nearest-neighbor scoring. A positive cosine can still be irrelevant. Counts and profiles in this mode describe the capped shortlist. In the UI, a full question on the start page can preselect KI-Suche when available. Explicit choices take precedence. Crossref is a separate external service.

## Local German query translation

For a separate English search, Abundance can translate a German question with
[MarianMT](https://huggingface.co/Helsinki-NLP/opus-mt-de-en). The
[translator](../backend/src/abundance_research/scholar_translation.py) uses a
[pinned ONNX conversion](https://huggingface.co/Xenova/opus-mt-de-en/tree/399dfd68706739fffd503f876093e455ae268a06)
with a quantized encoder and merged decoder, the two SentencePiece files
and their shared vocabulary. These five files total about 109 MB. They stay
outside Git. Prepare the E5 index first, then run from `backend/`.

```bash
python -m pip install -e ".[multilingual,translation]"
python -m abundance_research.scholar_translation --download
export SCHOLAR_QUERY_TRANSLATION=1
python -m evals.multilingual_retrieval --corpus data/extended.jsonl --details
python scholar_server.py
```

For the compact catalog, set `SCHOLAR_DATASET=catalog` when building embeddings and pass `--corpus data/catalog.jsonl.xz` to the evaluator. Omit the corpus argument to evaluate the 1,008-work sample. The installer and
runtime check all five SHA-256 digests. Only `--download` contacts the model
repository. Set `SCHOLAR_TRANSLATION_DIR` to change the weight location.
The HTTP server needs both a prepared E5 index and the explicit environment
flag. A missing or corrupt translator leaves the original search available.

```bash
curl -G 'http://127.0.0.1:8000/api/v1/scholar/search' \
  --data-urlencode 'q=Wie funktionieren große Sprachmodelle?' \
  -d 'method=semantic' -d 'translate=de-en' -d 'limit=5'
```

The example returned “How do large language models work?” in the local test.
Each worker permits two translations within its four search slots. Decoding
uses one CPU thread and keeps attention state local to a single request.
The model accepts at most 80 source tokens including the end marker and
takes at most 64 decoding steps. It rejects incomplete translations. A
failure leaves the German question available for a separate search.

### Fixed-target test

The [evaluation](../backend/evals/multilingual_retrieval.py) compares separate
queries against the same indexed titles. The 26 German questions and their
target IDs predate the translation experiment. All 41 target IDs are present
in all four collections.

| Index | Query supplied to E5 | Hit@5 | Recall@5 | nDCG@5 |
| --- | --- | ---: | ---: | ---: |
| 1,008 | German | 24/26 | 0.9103 | 0.8773 |
| 1,008 | Machine-translated English | 25/26 | 0.9423 | 0.9095 |
| 26,000 | German | 17/26 | 0.5128 | 0.4000 |
| 26,000 | Machine-translated English | 20/26 | 0.6346 | 0.5293 |
| 603,095 | German | 9/26 | 0.2628 | 0.2037 |
| 603,095 | Machine-translated English | 13/26 | 0.3718 | 0.2461 |
| 6,808,154 | German | 3/26 | 0.0962 | 0.0620 |
| 6,808,154 | Machine-translated English | 7/26 | 0.1795 | 0.1374 |

On the 603,095-work index, English gained six queries and lost two relative
to German. An English search can distort technical terms. For example, the
translator rendered *Selbstwirksamkeit* as “self - effectiveness” instead of
the established *self-efficacy*. The original remains useful. These are
single-pass measurements with sparse reference labels. Combined reading
lists use more than one query and need a separate evaluation.

On the [full Atlas](quality/atlas-german-questions.json) each language
recovered a designated target for six fewer questions. The evaluator
checks that every target is present before scoring. A different edition
or another relevant paper still counts as a miss. The [pooled judgments](#pooled-title-relevance)
below apply only to the 603,095-work collection.

To repeat the Atlas run, prepare its [E5 title vectors](atlas.md#search-the-larger-export)
and the local translation model. From `backend/` run

```bash
SCHOLAR_QUERY_TRANSLATION=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
  python -m evals.multilingual_retrieval --corpus data/atlas.jsonl
```

## Reproduce the evaluation

Run from `backend/` with the development dependencies installed. The first two commands use only files included in a checkout.

```bash
python -m pytest -q tests/test_scholar.py tests/test_scholar_eval.py
python -m abundance_research.scholar_eval
```

The following commands require the [full import](dataset.md#build-resume-and-refresh). The full evaluation fails if the corpus is missing or any combination of field and period has too few eligible works. Each command writes JSON to standard output. Add `--details` to `scholar_eval_full` to inspect individual queries, target IDs and titles, both ranks and each method's first result. A null rank means the target missed the first ten.

```bash
python -m abundance_research.scholar_eval_full --split dev
python -m abundance_research.scholar_eval_full --split test --details > /tmp/scholar-test.json
python -m abundance_research.scholar_eval_full --split test --baseline no_neighbors
python -m abundance_research.scholar_eval --corpus data/works.jsonl
```

### Extended corpus

The [supplemented collection](dataset.md#frozen-snapshot-supplement) contains 603,095 works, 485,540 eligible for the title-hint protocol. Run the following in `backend/` after preparing that file.

```bash
python -m abundance_research.scholar_eval_full --split test --corpus data/extended.jsonl --details
```

| Method | First of 780 | Hit@1 | Hit@5 | MRR@10 |
| --- | ---: | ---: | ---: | ---: |
| BM25 | 634 | 0.8128 | 0.9538 | 0.8735 |
| Hybrid without neighbors | 682 | 0.8744 | 0.9731 | 0.9192 |
| Hybrid | 684 | 0.8769 | 0.9692 | 0.9186 |

The [recorded title cases and replay instructions](title-hints.md) let reviewers check every rank without downloading the corpus. Comparing hybrid with the control without neighbors gives an MRR@10 difference of −0.0006 (95% interval −0.0057 to +0.0042). The evidence supports title reranking for this task. An incremental gain from vector neighbors remains uncertain.

Against BM25, hybrid improved 87 reciprocal ranks and worsened 14, with 679 ties. The mean paired gain in MRR@10 was 0.0452 (stratified 95% bootstrap interval 0.0336–0.0565). This comparison tests the whole ranking system, including the title boosts. Sampling with the same protocol from a different corpus changes the target IDs. Avoid treating the difference from the API-only figures below as a time trend.

### Finding a known work from three title words

On the [23 December 2026 import](dataset.md#coverage-measured-on-23-december-2026), hybrid search returned the target first in **671 of 780** simulated lookups. The lexical baseline found 610 first. The comparison below keeps all 191,995 records searchable for every query.

| Method | Hit@1 | Hit@5 | MRR@10 |
| --- | ---: | ---: | ---: |
| Lexical (weighted BM25) | 0.7821 | 0.9449 | 0.8542 |
| Hybrid with vector neighbors disabled | 0.8526 | 0.9667 | 0.9043 |
| Hybrid | 0.8603 | 0.9705 | 0.9090 |

Hit@k is the fraction of target IDs found in the first k results. MRR@10 averages the reciprocal of each target's one-based rank, assigning zero to misses. A win means a higher reciprocal rank on that query. Two misses tie.

| Hybrid compared with | Wins | Ties | Losses | Difference in MRR@10 | Paired 95% interval |
| --- | ---: | ---: | ---: | ---: | ---: |
| Lexical | 103 | 664 | 13 | +0.0548 | [+0.0426, +0.0675] |
| Hybrid with vector neighbors disabled | 23 | 740 | 17 | +0.0047 | [−0.0020, +0.0114] |

Most of the gain over BM25 remains when the experiment suppresses vector neighbors. This control keeps the lexical rank transformation, title reranking and fallback for queries without a vector. The interval for the additional contribution of neighbors includes zero. A benefit from LSA alone remains uncertain on this task.

The [evaluation code](../backend/src/abundance_research/scholar_eval_full.py) uses the following protocol, `title-hints-v1`.

1. Exclude the 25 targets of the English sample check from sampling. Lowercase titles and retain distinct alphabetic tokens of 3–40 characters, omitting `and are for from the with`. Require at least six surviving tokens. The import had 147,931 eligible works.
2. Group works by primary field and publication period (1800–2019, 2020–2023, 2024–2026). Within each group, order by SHA-256 of `title-hints-v1:<work ID>`. Use the first five for development and the next ten for testing. The 26 fields contribute 390 development and 780 test IDs in total.
3. For each target, keep the three words with the lowest SHA-256 of `title-hints-v1:<work ID>:<word>`, in original title order. Pass only these words to search. Both methods see identical queries without field, author, citation or date filters.
4. Calculate paired differences within each query. Resample those differences with replacement inside each field and period, preserving group sizes. Report the 2.5th and 97.5th percentiles over 2,000 replicates with NumPy seed 42. The intervals reflect sampling variation under this protocol. A different corpus or different user behavior introduces other uncertainty.

The development queries exposed a failure where a close vector neighbor omitted a distinctive term. For `role investor evidence`, a paper on evidence-based medicine outranked the target about investor confidence. Rewarding complete title coverage moved the target from second to first. Across the 390 development cases this change raised hybrid MRR@10 from 0.8564 to 0.9095, improving 48 ranks and worsening two. The 780 test IDs were reserved until after that change.

The target IDs are held out from tuning, while all works remain in the index and can contribute to vector training. These queries share vocabulary with the desired title and favor lexical overlap. The scores describe incomplete reference lookup only. They leave open how well the system handles paraphrases, exploratory questions, multiple relevant studies and other collections. Separate editions or preprints with different IDs count as misses.

### Failure analysis

The JSON contains field and period breakdowns. Hybrid MRR@10 was 0.9344 for 1800–2019, 0.8872 for 2020–2023 and 0.9055 for 2024–2026, with 260 queries in each period. Hybrid MRR fell below BM25 in Environmental Science (0.868 vs 0.890) and Neuroscience (0.961 vs 0.967). Each field contributes only 30 queries.

| Query | Target ID | BM25 rank | No neighbors | Hybrid rank | What happened |
| --- | --- | ---: | ---: | ---: | --- |
| `education use learning` | `W4402125515` | Miss | Miss | 3 | Vector neighbors brought a study on chatbots in programming education into the top ten. |
| `animal health review` | `W4396887471` | 1 | 1 | 5 | The hybrid first result was a review of long-acting formulations. The query omitted microplastics, the target review's subject. |
| `large language models` | `W4402670231` | Miss | Miss | Miss | The title hints dropped both vision and hallucinations. All three top results matched the broad topic. |
| `reyleri anksi yetesi` | `W3025517016` | Miss | Miss | Miss | Lowercasing Turkish `İ` introduced combining marks. The query generator split words into fragments and neither search returned any results. This case remains in the denominator. |

Compare the JSON `sha256` to the [recorded corpus fingerprint](dataset.md#coverage-measured-on-23-december-2026) before comparing runs. The measured environment used Python 3.11.18, SQLite 3.54.1, NumPy 2.4.6 and scikit-learn 1.9.1. The test comparison with BM25 took about 34 seconds on the development host using an existing index. A fresh import can change both targets and rankings. Numerical library versions can also affect ordering.

### Quoted short titles

A phrase such as `„Segment Anything“` can occur in hundreds of other
publications. The [index](../backend/src/abundance_research/scholar_index.py)
now caches a four-byte bucket per row for ordered, lowercased title tokens
with Unicode NFC normalization. After FTS phrase matching the ranker
checks candidate titles against the actual words before giving them priority.
Bucket collisions cannot add or promote an unrelated work. Existing caches
refresh the filter file without rebuilding vectors. Explicit year and
citation sorts still take priority over relevance.

The [comparison](../backend/evals/quoted_titles.py) quotes the complete title
and compares the same FTS matches before and after the change. The diagnostic
set contains the 53 titles in the 1,008-work sample with at most three
whitespace-separated words. A disjoint set takes up to ten titles of two or
three words per field outside that sample in deterministic hash order.
It requires 2–16 tokens and room for both quotation marks. In the compact
catalog five fields had fewer than ten eligible works.

| Catalog | Queries | Intended ID first, BM25 → new | Intended ID in top six, BM25 → new | Matching title first, BM25 → new |
| --- | ---: | ---: | ---: | ---: |
| 26,000 works | 53 diagnostic | 41 → 51 | 51 → 53 | 41 → 53 |
| 26,000 works | 245 additional | 232 → 243 | 244 → 245 | 233 → 245 |
| 603,095 works | 53 diagnostic | 33 → 48 | 43 → 53 | 35 → 53 |
| 603,095 works | 260 additional | 238 → 250 | 258 → 260 | 244 → 260 |

Multiple works can share a title. In the large collection, a search for
`„Alzheimer's disease“` placed the intended review sixth even after title
promotion. A DOI lookup can distinguish such works. This check covers known
titles and says little about exploratory questions. Run from `backend/`.

```bash
python -m evals.quoted_titles
python -m evals.quoted_titles --corpus data/extended.jsonl
```

### Fixed questions on the sample

The [English regression check](../backend/src/abundance_research/scholar_eval.py) defaults to the bundled 1,008 works. It compares ten English queries against 25 manually selected target work IDs. Recall measures the fraction of target works in the first five results. Binary nDCG discounts lower ranks using a base-two logarithm and normalizes against the ideal ranking. Scores are averaged across the queries.

| Corpus | Method | Recall@5 | nDCG@5 |
| --- | --- | ---: | ---: |
| 1,008 works | Lexical | 0.885 | 0.823 |
| 1,008 works | Hybrid | 0.925 | 0.913 |
| 26,000 works, same targets | Lexical | 0.400 | 0.356 |
| 26,000 works, same targets | Hybrid | 0.367 | 0.303 |
| 191,995 works, same targets | Lexical | 0.317 | 0.170 |
| 191,995 works, same targets | Hybrid | 0.367 | 0.250 |

The judgments were chosen while developing retrieval. Replaying them on the full import illustrates their limited coverage. For example, BM25 ranked a review of deep neural networks first for `image classification networks`. It earned no credit because its ID was absent from the sample judgments. Treat these numbers as a regression check for specific IDs. The evaluator stops if a target is missing.

The separate [German question set](../backend/evals/scholar_de.json) has 26 questions, one per primary field, and 41 target IDs from the sample. The questions and one to three targets each were chosen from metadata before inspecting rankings for these queries. They identify works to retrieve. Titles and topic labels alone cannot establish what those publications conclude.

### German questions and known targets

| Corpus | Method | Questions with a target in the top five | Recall@5 | nDCG@5 |
| --- | --- | ---: | ---: | ---: |
| 1,008 works | BM25 | 5 / 26 | 0.1731 | 0.1687 |
| 1,008 works | Hybrid | 6 / 26 | 0.2115 | 0.1938 |
| 1,008 works | E5 | 24 / 26 | 0.9103 | 0.8773 |
| 26,000 works | BM25 | 0 / 26 | 0.0000 | 0.0000 |
| 26,000 works | Hybrid | 2 / 26 | 0.0577 | 0.0344 |
| 26,000 works | E5 | 17 / 26 | 0.5128 | 0.4000 |
| 603,095 works | BM25 | 0 / 26 | 0.0000 | 0.0000 |
| 603,095 works | Hybrid | 0 / 26 | 0.0000 | 0.0000 |
| 603,095 works | E5 | 9 / 26 | 0.2628 | 0.2037 |
| 6,808,154 works | BM25 | 0 / 26 | 0.0000 | 0.0000 |
| 6,808,154 works | Hybrid | 0 / 26 | 0.0000 | 0.0000 |
| 6,808,154 works | E5 | 3 / 26 | 0.0962 | 0.0620 |

These searches use the original German query. The [translation comparison](#fixed-target-test) uses the same E5 indexes. A question counts as a hit if any of its designated targets occurs in the first five. Recall averages the fraction retrieved per question. Matching isolated German words with English-oriented tokenization and stemming can promote unrelated German titles. On larger collections, more plausible alternatives also compete for a slot. The next comparison inspects those alternatives on the 603,095-work collection.

### Pooled title relevance

For each question, pool the top five from all three methods on the **extended corpus**, add the preselected targets and deduplicate work IDs within the question. This gave 321 question–title pairs. Three separate runs of GPT-6.3 Astra graded all pairs, each receiving the same question and a different shuffled list of titles with opaque labels. They did not receive work IDs, ranks, methods or other judgments. The [frozen registry](../backend/evals/title_pool_de.json) includes the complete rubric, all three votes, candidate titles and recorded rankings. A reader can inspect them under **Suchvergleich** in the application.

Take the median grade per pair. A grade of 2 means the title directly addresses the central subject and requested relationship or method. A grade of 1 indicates potentially useful related material with an important aspect unclear. A grade of 0 indicates little evidence of a match. All three votes agreed on 307 of 321 pairs. Pairwise agreement was 97.1%. Shared model biases can yield high agreement. There was no human or full-text adjudication.

| Method | Questions with a direct hit | Direct titles / 130 | Related or direct / 130 | Graded nDCG@5 |
| --- | ---: | ---: | ---: | ---: |
| BM25 | 0 / 26 | 0 | 1 | 0.0056 |
| Hybrid | 0 / 26 | 0 | 1 | 0.0056 |
| E5 | 20 / 26 | 45 | 88 | 0.6010 |

The [scorer](../backend/evals/title_relevance.py) uses gain `2^grade − 1`, discounts by `log2(rank + 1)` and normalizes against the best five titles in each question's pool. Its ideal list depends on this pool. A new search method needs fresh judgments for unseen titles. Replaying only the fixed rankings requires Python 3.10+ and the repository.

```bash
cd backend
python -m evals.title_relevance --details
```

To independently regenerate the rankings, prepare the identical extended corpus and E5 matrix. The comparison rejects an unexpected corpus hash or a change to any ordered top five.

```bash
python -m evals.multilingual_retrieval --corpus data/extended.jsonl --details > /tmp/abundance-de.json
python -m evals.title_relevance --compare /tmp/abundance-de.json
```

Question 7 on particle swarm optimization had five directly matching E5 results. Question 3 on combining single-cell measurements and question 15 on fall prevention had none even at the related grade. This is a small, deliberately multilingual challenge. Neither comparison estimates overall search accuracy or the probability that a study supports a claim.
