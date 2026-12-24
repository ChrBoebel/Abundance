# Local and hosted passage embeddings

The [passage search](rag.md) pairs FTS5 with either a local 384-dimensional
multilingual E5-small encoder or 1,024-dimensional
[multilingual E5-large](https://huggingface.co/intfloat/multilingual-e5-large)
through the [OpenRouter embeddings API](https://openrouter.ai/docs/api/reference/embeddings).
Each model has its own vector file, even for the same passages.
Both methods rank text from a local index. Tavily contributes web results
in a separate step.

## What goes where

| Action | Network input |
| --- | --- |
| Build and query local passage vectors | None after the [pinned model download](search.md#multilingual-title-search) |
| Build hosted vectors | Explicitly selected editorial passages and 24 reference questions |
| Query hosted vectors | Original and planned search questions |
| Run the 40-question comparison with the live flag | Only the two committed question sets |

This table covers the embedding step. The private research graph also calls
language models with the question and admitted evidence. The public catalog
never needs an embedding API key.

## Repeat the comparison

From `backend/`, install the [optional local encoder](search.md#multilingual-title-search).
Builds require Linux or macOS. Run the first two commands for a free comparison.

```bash
python -m abundance_research.adapters.passage_vectors data/rag-sample.jsonl --workers 2
python -m evals.embedding_comparison
```

For the hosted column, supply `OPENROUTER_API_KEY` through the process
environment. These commands do not read a dotenv file. Both calls below
allow spending and use separate limits in USD.

```bash
python -m abundance_research.adapters.passage_vectors data/rag-sample.jsonl \
  --provider openrouter --max-cost-usd 0.001
python -m evals.embedding_comparison --live-openrouter --max-cost-usd 0.001
```

Use a limit of zero to see the estimate and exit before contacting OpenRouter.
The [builder](../backend/src/abundance_research/adapters/passage_vectors.py)
refuses any corpus containing a license other than `original-note`. Only
mark material you have reviewed and cleared for external processing.
The [comparison](../backend/evals/embedding_comparison.py) verifies the
exact three input files and the selected vector versions before any paid
requests. It fails if the encoder falls back to word search.

## Measurements, 24 December 2026

All rows use the same [16 German study notes](rag-sample.md). Each question
counts once when any expected source occurs in the first one or three places.
The last column counts questions with no expected evidence that returned
no result. Higher is better in every column.

| Set | Method | Hit@1 | Hit@3 | Multi-source coverage@3 | Empty controls |
| --- | --- | ---: | ---: | ---: | ---: |
| Development | FTS5 | 13/18 | 17/18 | 4/7 | 5/6 |
| Development | FTS5 + local E5-small | 16/18 | 16/18 | 4/7 | 5/6 |
| Development | FTS5 + hosted E5-large | 18/18 | 18/18 | 7/7 | 5/6 |
| Second set | FTS5 | 5/10 | 7/10 | — | 4/6 |
| Second set | FTS5 + local E5-small | 7/10 | 7/10 | — | 4/6 |
| Second set | FTS5 + hosted E5-large | 8/10 | 8/10 | — | 4/6 |

The hosted encoder recovered all seven expected sources across the three
multi-source questions. It still returned results for two of six negative
controls on the second set. Neither model resolved these false positives.
The [minimum similarity](rag-vectors.md#minimum-similarity) of 0.10 was
chosen on the development questions with E5-small. We carried it over to
E5-large without tuning. The second set is small and uses the same documents.
These results measure known-source retrieval. The [English abstract test](rag-vectors.md#measurements-on-45756-abstracts)
uses local E5-small and a different task.

OpenRouter reported 4,273 tokens and USD 0.00004273 for the initial build,
then 860 tokens and USD 0.00000860 per comparison. Each step used five
requests of eight texts. A second comparison reproduced all counts. A cache
hit on the completed index required zero build requests.

## Runtime and limits

- Set `ABUNDANCE_RAG_EMBEDDINGS=openrouter` to opt in on a server with
  matching hosted vectors. The default `local` uses E5-small if installed.
  `RAG_VECTOR_DIR` overrides `~/.cache/abundance/rag-vectors`.
  For containers, mount that directory read-only at a path the service user
  can read and set `RAG_VECTOR_DIR` to the in-container path. Mount the
  optional [text index](rag-index.md) separately, with write access for
  its owner if it must be built.
- `GET /ready` reports configuration. Check `local-corpus-vectors` in the
  run manifest for actual use. A missing file, failed request or incompatible
  response leaves word search available. Restart the process after fixing
  the cause. The two vector spaces are never mixed.
- The [encoder](../backend/src/abundance_research/adapters/openrouter_embeddings.py)
  normalizes questions with NFKC, limits them to 500 characters and keeps
  up to 256 recent question digests and vectors in memory. A digest of a
  predictable question can be guessed. The lexical search sees the full query.
  For passages the 512-token check estimates the longest input from the
  reported batch total. The local tokenizer counted at most 264 tokens
  per note, including the E5 prefix.
- The estimate uses the observed input price of USD 0.01 per million tokens.
  A client-side limit cannot cap a provider price change during a request.
  The adapter refuses redirects and does not retry failed embedding calls.
  A request already running at cancellation can finish after metrics close.
- `metrics.usage` includes `metrics.embedding_usage`. Adding them together
  double-counts embeddings. Tavily credits are separate. Missing provider
  prices remain unknown.
