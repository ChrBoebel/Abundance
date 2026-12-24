# Retrieval over a local evidence corpus

Every DeepSearch run searches the catalog, a local passage corpus and the web
together. Editorial notes enter the [LangGraph workflow](orchestration.md) as
ordinary evidence records. All other local documents only give leads, whose
originals are then opened on the web. There is no second answer generator. This is
a form of
[retrieval-augmented generation](https://arxiv.org/abs/2005.11401) with a
lexical retriever. Learned embeddings are optional.

For a first look, [try the local demonstration](rag-demo.md).
It includes four recorded answers and a replay command that needs no API key.

## Modes for operators

Users never choose a source. The setting isolates tracks for offline demos and
comparisons.

| `ABUNDANCE_RETRIEVAL_MODE` | Tracks | Required keys |
| --- | --- | --- |
| `hybrid` (default) | Catalog, passages and web | OpenRouter and Tavily |
| `local` | Passages only. Only released notes can be cited. | OpenRouter |
| `web` | Web | OpenRouter and Tavily |

With the local encoder, retrieval runs on the host. The text of released notes and
opened web pages is part of the model requests. Text from other local documents
never is.

Both passage modes search the bundled notes in `backend/data/rag-sample.jsonl`.
`ABUNDANCE_RAG_CORPUS` adds a second JSONL file, whose optional vectors are always
local. A larger local corpus is never picked
up automatically. In a container, mount the file and set the path inside the
container. A successful `GET /ready` reports `retrieval_mode`. For `local` and
`hybrid` it adds `corpus_kind` with the value `sample` or `configured`, as well as
`rag_embeddings`. These fields describe settings, not the result of a search.
The response omits file paths.

The [corpus guide](rag-corpus.md) describes the file format and its origin.
This corpus is separate from the bibliographic catalog, which has no
abstracts. A `license` value is metadata from the source. It does not grant
rights to the text.

## From question to citation

1. **Validate.** The [adapter](../backend/src/abundance_research/adapters/local_corpus.py)
   checks every line, field, link and ID. One invalid line rejects the file.
   The log names the line number without quoting the document. A text that only
   repeats its title is skipped. Only documents with the license `original-note`
   may be quoted. This allowlist has no setting.
2. **Split.** Sentences are grouped into passages of up to 1,500 characters.
   Neighboring passages share a closing sentence of up to 300 characters where
   it fits. A lower `ABUNDANCE_MAX_EVIDENCE_EXCERPT_CHARS` also lowers this
   limit. The split is deterministic, and every passage equals
   `text[start:end]` in the source document.
3. **Index.** The first search builds an in-memory
   [SQLite FTS5](https://www.sqlite.org/fts5.html) index of word stems. Later
   searches in the process reuse it. No index file can become stale.
4. **Match.** Questions and passages pass through the same small set of German
   and English ending rules, based on the idea of
   [CISTEM](https://github.com/LeonieWeissweiler/CISTEM). Word order does not matter. A
   question word also matches inside a longer compound, such as *Temperatur* in
   *Raumtemperatur*, with less weight than an exact form. Function words and
   phrases such as *Einfluss* or *effect* are ignored. Rare terms weigh more.
   A hit needs two distinct question terms, or the only term of a one-word
   question, and at least 25 percent of the question's term weight. Terms found
   in the title, authors, year or field are left out of that ratio. They never
   count as support.
5. **Add vectors if present.** With a
   [separately built vector file](rag-vectors.md), a multilingual search over
   the same passages runs beside the lexical one. Each search applies its own
   minimum before the rankings are fused. Nothing is downloaded or encoded at
   startup. Without a valid file, model and optional packages, the search stays
   lexical. The default container image does not include those packages.
6. **Bridge the query language.** Each facet has a query for the
   passage corpus and an intent in the language of the inquiry. If the two
   differ, the agent searches for both and alternates the results. With
   [OpenRouter embeddings](embeddings.md), those queries can go to the
   embedding API for the notes. Additional corpora use local vectors only.
7. **Limit.** Each search receives at most one passage per work. DOI links
   are compared without regard to case.
8. **Combine.** The tracks search in parallel. Copies of one work are merged, and
   the works to read are taken in turn from each search. A document without a
   release becomes a lead with title, authors, year and links.
9. **Cite.** Released passages reach the model as JSON data in the user message, outside
   the system prompt. The report resolves each citation to the original link,
   the document ID and the character range. The passage text stays out of the
   public report.

The run manifest records the index version, passage size and a prefix of the
corpus SHA-256. Together with the document ID and range, this makes a citation
reproducible. At the end of a run, the manifest also states which matching was
in use. The entry `local-corpus-vectors` holds the vector version or
`lexical-only`. A damaged vector file therefore appears as `lexical-only`. The
entry is missing if the run stopped before a corpus was opened.
A second corpus uses the suffix `-2`.

If the corpus file changes between startup and indexing, local searches
fail until the server restarts.

## What stays local

The synchronous `retrieve()` method returns local passages and offsets for
offline evaluation. Keep those results private. The model-facing `search()`
method only returns text from records explicitly marked `original-note`.
Each such record is an editorial paraphrase. The report flags it, links to the
original and never uses it to corroborate a high-confidence claim. The
corpus provides a year only.

The [joint search agents](adr/0005-joint-multi-agent-deepsearch.md) can also
return bibliographic leads. From an abstract, a lead carries identifiers,
title, authors, year and public links. There is no field for the abstract.
The [catalog agent](../backend/src/abundance_research/adapters/catalog.py)
shares its index with the search API and returns only leads. It requires a
title match and at least half the query terms across the metadata, with a
minimum of two for longer queries. A DOI or work ID can match directly.

Labels come from the corpus builder. Only apply `original-note` to text you
have reviewed and released for this use. The [local agent tests](../backend/tests/test_local_agents.py)
use a marker in a private passage to check that it stays out of results and logs.

## Failures

A search track can fail without blocking the other tracks. An unavailable
additional corpus leaves the bundled notes in use. The passage agent logs the
failed position without a path or text. With no available corpus it reports
a track failure. Cancellation releases the run, although an index build in
a worker thread may finish for the next search.

## Measured results

The [24 example questions](../backend/evals/rag_questions.json) were written
before the matcher was tuned. They then served as development data, so these
figures are optimistic. They are not an independent benchmark.

Vectors were not used here.

| Matcher on the bundled sample | First hit correct | Correct in top 3 | Expected sources found, multi-source questions | Controls without hits |
| --- | ---: | ---: | ---: | ---: |
| English stemming with BM25 | 5 of 18 | 5 of 18 | 0 of 7 | 5 of 6 |
| German and English matcher | 13 of 18 | 17 of 18 | 4 of 7 | 5 of 6 |

The remaining false hit concerns a four-day week. It matches a study of two
home-office days per week through shared words.

Speed was measured separately in CPU time on one shared development machine
with Python 3.11 and SQLite 3.54. The texts were synthetic, each about 1,400
characters long and assembled from catalog titles. Each run used 100 title
queries.

| Documents | Passages | First build | Median query | 95th percentile | Added memory |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 1,076 | 0.3 s | 1.1 ms | 3.0 ms | 7 MB |
| 10,000 | 10,702 | 2.9 s | 8.2 ms | 20 ms | 40 MB |

## Limits

- Without vectors, matching is lexical. It misses synonyms and does not translate. A German
  question matches an English abstract only through shared names or terms. Searching with both
  the planned query and the original question helps only if one of them is in
  the language of the text.
- The ending rules sometimes merge unrelated words or miss irregular forms.
- The threshold was chosen on a small German sample. An unrelated question can
  still return passages that share enough words with it. The models downstream
  must judge whether a passage answers the question.
- If several questions in one run match the same work, only the first passage
  is kept.
- Marking corpus text as data reduces the risk of
  [prompt injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/).
  It cannot rule it out. Review a corpus before configuring it.
- An abstract can omit limitations that matter. Open the linked source before
  relying on a claim.

## Run the tests

The tests use local fixtures and scripted model replies. They make no network
calls. The end-to-end test runs the real retriever, graph and model adapter and
checks that released passages resolve in the report and that a marked text from an
unreleased document appears in no request or event.

```sh
cd backend
python -m pytest -q tests/test_local_corpus.py tests/test_local_agents.py tests/test_engine.py
```
