# Follow an answer back to the text

The [recorded examples](../frontend/lib/recorded-answers.json) come from four
real local requests on 24 December 2026. A question about a four-day workweek
retrieved a study of hybrid work. The generator declined to answer. In the
other three cases it selected six passages from the
[16 German study notes](rag-sample.md). Each passage is a slice of a note,
which paraphrases a paper. Follow the link for the original wording.

## Try retrieval without a key

With the [backend installed](../backend/README.md#run), run from `backend/`.
The first command prints the passages and their original links. The other
two check the ranks against fixed document IDs. None makes an API request.

```bash
python -m evals.rag_demo --question "Senken zwei Tage Homeoffice pro Woche die Fluktuation?"
python -m evals.rag_demo --evaluate
python -m evals.rag_demo --evaluate transfer
```

By default this uses FTS5 with German and English word matching. To repeat
the recorded search, add the pinned
[multilingual E5 encoder](search.md#multilingual-title-search) and build vectors
for the notes. The explicit download needs about 130 MiB. The vector
builder runs on Linux and macOS. Our run used an x86 Linux CPU.

```bash
python -m pip install -e ".[multilingual]"
python -m abundance_research.scholar_multilingual --sample --download
python -m abundance_research.adapters.passage_vectors data/rag-sample.jsonl --workers 2
python -m evals.rag_demo --evaluate
python -m evals.rag_demo --evaluate transfer
```

To compare the two paths after building, set `RAG_VECTOR_DIR` to an empty
directory for the lexical run only. [Rank fusion and cutoffs](rag-vectors.md)
explain how the two signals interact.

| Question set | Search | First result | Within three | Empty controls |
| --- | --- | ---: | ---: | ---: |
| [Development](../backend/evals/rag_questions.json) | FTS5 | 13/18 | 17/18 | 5/6 |
| Development | FTS5 + E5 | 16/18 | 16/18 | 5/6 |
| [Second set](../backend/evals/rag_transfer.json) | FTS5 | 5/10 | 7/10 | 4/6 |
| Second set | FTS5 + E5 | 7/10 | 7/10 | 4/6 |

E5 improved the first hit on both sets. One development question lost its
expected result within three. Both methods recovered four of the seven
expected sources on the three multi-source questions. Those queries count
as a hit above when any of their sources appears.

The second set includes two English questions. Its author knew the
documents and the initial weaknesses of lexical retrieval. It was frozen
before comparing the revised methods. Both sets are small, source-derived
checks. They cannot establish accuracy on new researchers' questions.

## Generate an answer locally

We used [llama.cpp b13678](https://github.com/ggml-org/llama.cpp/releases/tag/b13678)
and [Qwen3 1.7B Q8_0](https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/tree/90862c4b9d2787eaed51d12237eafdfe7c5f6077).
Download the file separately and check its digest before starting the server.
Keep this server on loopback. The alias in the exporter cannot attest to the
loaded weights.

```bash
echo "061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a  Qwen3-1.7B-Q8_0.gguf" | sha256sum -c -
llama-server --model Qwen3-1.7B-Q8_0.gguf --alias qwen3-local \
  --host 127.0.0.1 --port 8946 --no-webui --ctx-size 8192 --batch-size 512 \
  --parallel 1 --threads 3 --threads-batch 3 --reasoning off --no-warmup
```

In another terminal, with the same vector cache, run from `backend/`.

```bash
python -m evals.rag_demo --question "Senken zwei Tage Homeoffice pro Woche die Fluktuation?" --generate
python -m evals.recorded_answers > /tmp/abundance-answers.json
python -m pytest -q tests/test_rag_demo.py tests/test_recorded_answers.py
```

The [generator](../backend/evals/rag_demo.py) splits each retrieved passage
into sentences with stable labels and asks the model to judge topic and
outcome separately for each source. It sends at most three such requests
and one synthesis request. If no source passes, it skips synthesis. The
model selects labels from a schema. Code copies the wording, link and
zero-based half-open character offsets from the note. For example,
`note-bloom-2024:416-493` refers to `text[416:493]`.

An earlier version let the model copy passages and lost citations to small
wording changes. It also accepted a completion time as minutes saved.
The current check rejects some unsupported numbers, changes and units. It
cannot establish that a statement answers the question. During development
one response about GitHub issues passed the format checks and missed the
question entirely.

The recording keeps the original German model sentences, including awkward
grammar. Three separately labeled editorial notes add scope and caveats.
The fourth note reports the abstention automatically. The tests resolve every
published citation to the exact source slice, title and URL. Model output may
vary across machines. Three of the four examples informed prompt development.

## What ran in the research graph

The short demonstration above shares the retriever with the
[private research workflow](rag.md) and uses a separate local generator.
We also tested the complete graph in isolation via the FastAPI stream with
network access limited to a loopback llama.cpp endpoint. We used the same
Qwen weights for all four roles, local lexical retrieval and the Trip.com
question. Planning, three searches, assessment, synthesis, verification and
the authenticated history read succeeded in 310 seconds under shared CPU load.
The model gave 7.2% and 4.8% and a 2.4 percentage point difference. Both
claim checks resolved to the **same paraphrase**, so the second check adds
no independent replication. This was an adapter test with a local override.
The normal workspace calls OpenRouter and can use Tavily.
