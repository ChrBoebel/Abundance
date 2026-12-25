# Run DeepSearch privately with the full Atlas

Follow this guide for a private server with the [Atlas](atlas.md) installed.
The [quick start](../README.md#quick-start) works with the bundled data.
In both cases the reader submits one question to search the catalog, passages
and web together.

After the preparation below, run this from `backend/` to check and open the
indexes, then start the private API.

```bash
python -m scripts.check_atlas --titles 6808154 --abstracts 521736 --serve
```

| Part of a run | Prepared data | Without it, the plain server |
| --- | --- | --- |
| Catalog | 6,808,154 titles with SVD and local E5 vectors | builds a missing index on the first request, or searches without E5 |
| Passages | 521,736 abstracts with a stored word index and local E5 vectors, [six damaged texts excluded](rag-languages.md#damaged-text) | builds the word index in the first run, or searches words only |
| Notes | 16 editorial notes with hosted E5-large vectors | searches words only |
| Web and claim checks | Nothing local. They need the provider keys. | does not start |

`GET /ready` reports settings and cannot see these gaps. That is why the check exists.

## 1. Settings

Run everything from `backend/` in one shell. These values are not secret.

```bash
export ABUNDANCE_RETRIEVAL_MODE=hybrid
export ABUNDANCE_CLAIM_VERIFICATION_MODE=on
export ABUNDANCE_RAG_EMBEDDINGS=openrouter
export ABUNDANCE_RAG_CORPUS="$PWD/data/rag/atlas-en-de-pt-es.jsonl"
export SCHOLAR_DATASET=atlas
export RAG_INDEX_DIR="$HOME/.cache/abundance/rag-index"
export RAG_VECTOR_DIR="$HOME/.cache/abundance/rag-vectors"
```

The provider keys stay where the quick start puts them. Exported values take
precedence over `backend/.env`. If that file sets `SCHOLAR_CACHE_DIR`,
`SCHOLAR_E5_DIR` or `ABUNDANCE_MAX_EVIDENCE_EXCERPT_CHARS`, export the same
values before building or checking.

## 2. Prepare once

Skip what already exists. Each command keeps a finished result. Build the
[catalog and abstracts](atlas.md#steps) and the
[language supplement](rag-languages.md#measure-and-build) first and install the
[local E5 model](search.md#multilingual-title-search).

```bash
# Title index with SVD, then E5 title vectors
python -m abundance_research.scholar_multilingual --workers 6 --threads 1 --no-block-cache
# Word index and local vectors of the abstracts. Finished English vectors are reused.
python -m abundance_research.adapters.passage_vectors "$ABUNDANCE_RAG_CORPUS" \
  --reuse-prefix data/rag/atlas.jsonl --workers 4
# Word index of the notes, free and local
python -c 'from pathlib import Path; from abundance_research.adapters import LocalCorpusEvidenceSource; LocalCorpusEvidenceSource(Path("data/rag-sample.jsonl")).retrieve("index")'
```

The first two can run for hours. The passage command assumes you have already
built the [English passage vectors](atlas.md#steps). Omit
`--reuse-prefix data/rag/atlas.jsonl` for a fresh build of the combined file.
The [hosted note embeddings](embeddings.md#repeat-the-comparison) are the
only paid preparation. The example uses a USD 0.001 budget. Run that command
separately before checking the indexes.

## 3. Check without starting

```bash
python -m scripts.check_atlas --titles 6808154 --abstracts 521736
```

The [command](../backend/scripts/check_atlas.py) reads the exported settings
and opens the files with the server's own code. It prints one line for each
part and ends with status 0 only if all of them are ready, otherwise with 1.
It reads no `.env` file, needs no key and prints no path or setting value. An
invalid setting is reported by its name only.

The checks cover the following items.

- both counts, and that the abstract file is one that was scanned for
  damaged texts, with its [exclusions](../backend/src/abundance_research/adapters/text_exclusions.py) in place
- the checksum of the stored word indexes
- that passage vectors belong to these exact texts and this model, and that
  every row is valid
- that the title database opens and its last paper and word-index row IDs agree
  with the size of the filters
- the number of rows and dimensions of the title vectors, and the checksum of
  the local model.

It cannot tell whether a provider key is valid, whether credit is left or how
good the results are. The values inside the title vectors are not verified.

The check never rebuilds, repairs or downloads indexes. It cannot detect every
form of corruption. If a title index from an older version
lacks its filter file, `python -m abundance_research.scholar` adds it.

## 4. Start and warm up

Opening these files takes a while. In one measurement, the first opening of
the 745,017 English passages from a stored but uncached word index took
97.2 seconds, without vectors. Inside a first run that would count against
its time limit.

`--serve` avoids this. It opens the same files once, waits until the title
search has loaded its memory and hands these open indexes to the normal server.
The port opens only then, so `/health` does not answer earlier. If a part or a
provider key is missing, the command ends with status 1 and no port was opened.
A separate check beforehand is optional and opens the same files twice.

- Warming up sends no question and contacts no provider. The first paid
  request is the first DeepSearch that a user starts.
- Plan memory for the [title search](atlas.md#operating-a-large-index) and run
  one process. Another worker would load everything again.
- A server started this way never builds an index. It keeps the opened ones
  even if a corpus file is replaced. Prepare the new file, then restart.
- A warm process can still slow down if the system drops cached files under
  memory pressure.

The plain server start is unchanged and still builds what is missing.

Then start the [frontend](../README.md#2-frontend) as usual and sign in.

After the first run, its manifest should list vector versions for both
`local-corpus-vectors` and `local-corpus-vectors-2`. `lexical-only` means that
the vectors were not in use.

## Startup checks on real data

On 25 December 2026 the full check opened 6,808,154 works with SVD and
local E5, 521,736 abstracts with local E5-small and 16 notes with hosted
E5-large vectors. It applied the [damaged text exclusions](rag-languages.md#damaged-text)
and reported graph v20 and verifier v6.

| Separate runs on the same host | Observed time |
| --- | ---: |
| Offline command from process start to successful exit | 58.6 s |
| `--serve` from process start to the first healthy response | 165.1 s |
| First hybrid search for “deep learning” after startup | 1.00 s |
| First semantic search for the same query | 1.30 s |

The serving process opened the indexes again, then waited for the
in-memory search structures. Both searches returned five papers. The
test used temporary dummy keys, blocked outgoing connections and saw
no connection attempts to other hosts. Index sizes and modification
times stayed unchanged. These are single measurements with a local
HTTP client. Neither the duration nor the quality of a paid run can be
inferred from them.

In a [separate live request](joint-eval.md#one-live-run-on-the-full-atlas),
all three search paths returned results. The report completed in 53.7 s
after warm-up and fell short on counterevidence and source use.

A loopback test on the 603,095-work catalog used the 45,756-abstract
reference set and both prepared vector files. With dummy credentials and
outbound connections blocked, the server opened its port after 68 seconds.
The first hybrid and semantic catalog queries returned five results each.
The probe made no paid request and changed no index file size or timestamp.

An earlier Atlas check ran while both local E5 builds were incomplete. It
accepted the prepared note vectors, rejected the two incomplete files
and exited with status 1. In this case the [vector loader](../backend/src/abundance_research/adapters/passage_vectors.py)
can use the model and corpus key to rule out a match without reading each
passage. If a candidate file exists, it still computes the passage digest
and checks the vectors. A [regression test](../backend/tests/test_passage_vectors.py)
covers a file with the right key but the wrong text.

## Keep it private

- The API listens on loopback. Leave `ABUNDANCE_BIND_HOST` unset, do not share
  the port through a tunnel and keep `ABUNDANCE_INTERNAL_API_TOKEN` set.
- Public previews run `scholar_server.py`, which has no DeepSearch and loads
  no keys. Do not use this command for them.
- Abstracts, indexes and vectors stay on this machine. For the abstracts, only
  bibliographic details leave the passage search. Questions for the notes go
  to the hosted encoder during a run.

The [tests](../backend/tests/test_check_atlas.py) use small synthetic indexes
and fail if a connection is opened.
