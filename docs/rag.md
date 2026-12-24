# Retrieval over a local evidence corpus

The private research graph can retrieve passages from a local corpus, from
the web or from both. Retrieved passages enter the existing
[LangGraph workflow](orchestration.md) as ordinary evidence records. The same
admission rules, synthesis model, citation binding and verifier apply. There
is no second answer generator. This is a form of
[retrieval-augmented generation](https://arxiv.org/abs/2005.11401) with a
lexical retriever. Learned embeddings are optional.

For a first look, [try the local demonstration](rag-demo.md).
It includes four recorded answers and a replay command that needs no API key.

## Server configuration

| `ABUNDANCE_RETRIEVAL_MODE` | Search calls | Required keys |
| --- | --- | --- |
| `web` (default) | One Tavily search per research question | OpenRouter and Tavily |
| `local` | The local passage index | OpenRouter |
| `hybrid` | The local index and one Tavily search per question | OpenRouter and Tavily |

With the local encoder, retrieval runs on the host. Planning, assessment and
synthesis use the selected model through OpenRouter. The claim verifier uses
its own pinned model. Only passages marked `original-note` can enter model
requests. Other local texts stay in the local retrieval process.
With [OpenRouter embeddings](embeddings.md), the original question and
planned searches can also go to the embedding endpoint. This is separate
from the model requests that receive the retrieved text.

`ABUNDANCE_RAG_CORPUS` selects a JSONL file. Without it, the server reads the
bundled `backend/data/rag-sample.jsonl`. A larger local corpus is never picked
up automatically. In a container, mount the file and set the path inside the
container. A successful `GET /ready` reports `retrieval_mode`. For `local` and
`hybrid` it adds `corpus_kind` with the value `sample` or `configured`, and
the configured `rag_embeddings` provider. It never reports a path.

The [corpus guide](rag-corpus.md) describes the file format and its origin.
This corpus is separate from the bibliographic catalog, which has no
abstracts. A `license` value is metadata from the source. It does not grant
rights to the text.

## From question to citation

1. **Validate.** The [adapter](../backend/src/abundance_research/adapters/local_corpus.py)
   checks every line, field, link and ID. One invalid line rejects the file.
   The log names the line number without quoting the document. A text that only
   repeats its title is skipped.
2. **Split.** Sentences are grouped into passages of up to 1,500 characters.
   Neighboring passages share a closing sentence of up to 300 characters where
   it fits. A lower `ABUNDANCE_MAX_EVIDENCE_EXCERPT_CHARS` also lowers this
   limit. The split is deterministic, and every passage equals
   `text[start:end]` in the source document.
3. **Index.** The first search builds a
   [SQLite FTS5](https://www.sqlite.org/fts5.html) index of word stems. Later
   searches in the process reuse it. By default it stays in memory. Configure
   [`RAG_INDEX_DIR`](rag-index.md) to reuse a verified index across restarts.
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
6. **Bridge the query language.** The planner writes search queries in the
   language of the expected publication, often English. The corpus may contain
   German notes. The local index is therefore also searched with the original
   question, and the two result lists alternate. With a local encoder this
   adds no API cost. This step never sends the original question to Tavily.
   Counter-searches use only their planned query.
7. **Limit.** Each search receives at most one passage per work. DOI links
   are compared without regard to case.
8. **Combine.** Hybrid mode alternates between local and web hits within the
   existing budget per question. With three places, the order is local, web,
   local. Unused places go to the other source.
9. **Cite.** Passages reach the model as JSON data in the user message, outside
   the system prompt. The report resolves each citation to the original link,
   the document ID and the character range. The passage text stays out of the
   public report.

The run manifest records the index version, passage size and a prefix of the
corpus SHA-256. Together with the document ID and range, this makes a citation
reproducible. At the end of a run, the manifest also states which matching was
in use. The entry `local-corpus-vectors` holds the vector version or
`lexical-only`. A damaged vector file therefore appears as `lexical-only`. The
entry is missing if the run stopped before the index was loaded.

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

In `local` mode, a run without any hit ends before synthesis. The planning call
has already been made. The failure is marked as not retryable because the same
corpus returns the same result. In `hybrid` mode, the run continues with web
results if the local corpus is invalid. A missing file stops the server at
startup in both modes. Cancelling a run releases it at once. An index build
already in progress may finish in its worker thread for the next search.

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
checks that the passages reach the synthesis request and resolve in the report.

```sh
cd backend
python -m pytest -q tests/test_local_corpus.py tests/test_local_agents.py tests/test_engine.py
```
