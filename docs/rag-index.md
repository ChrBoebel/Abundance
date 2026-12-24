# Reuse the lexical index

The [local evidence search](rag.md) builds its SQLite FTS5 index in memory on
the first search of each process. For a large corpus, this delays the first
answer. Set `RAG_INDEX_DIR` to keep the finished index on disk.

```sh
export RAG_INDEX_DIR="$HOME/.cache/abundance/rag-index"
```

Without this variable nothing is written. The first process that needs the
index builds it. Later processes reuse it, including the
[vector build command](rag-vectors.md). To prepare the index before users
arrive, run one search from the `backend` directory with the same settings.

```sh
python -c 'from pathlib import Path; from abundance_research.adapters import LocalCorpusEvidenceSource; LocalCorpusEvidenceSource(Path("data/rag/abstracts.jsonl")).retrieve("index")'
```

## What a stored index belongs to

The file name covers the SHA-256 of the exact corpus, the index version, the
passage size, the table layout and Python's Unicode version. Any change leads
to a new file. Passage IDs, texts, hits and scores are the same as with the
in-memory index.

The name also contains a checksum of the index file. It is verified before
each use. A damaged file is rebuilt. New files are written in a temporary
directory and appear under their final name only when complete. If the corpus
is replaced between startup and indexing, no index is published for it.

If the directory cannot be used, the search logs a warning without the path
and falls back to memory.

## First request on the abstract corpus

On the [45,756 abstracts](rag-corpus.md), with the local E5 vectors already
built, the first retrieval of “What are the effects of feedback on student
achievement?” took 29.97 seconds with an empty index directory. In a new
process reusing the 136 MiB SQLite index, the same request took 2.73 seconds.
Timing starts immediately before `retrieve` and includes loading the encoder.
Both runs then processed nine more queries. In each run all 44 returned
passages matched the recorded titles and character ranges in the source.
This checks offsets only. One deliberately meaningless query even returned
four passages. These are single runs on a shared host with a warm file cache.

## Ranking on the four-language index

On 24 December 2026 we compared the previous dictionary implementation
([9477ebd](https://github.com/ChrBoebel/Abundance/commit/9477ebd)) with the
[array implementation](../backend/src/abundance_research/adapters/local_corpus.py)
on the [same 773,308 passages](rag-languages.md). SQLite returns groups of
matching passage numbers. The ranker accumulates scores in passage order
and uses a stable sort. Long lists of related words run in groups of 16.
No word is dropped.

| Inputs | Queries | Previous CPU seconds | New CPU seconds |
| --- | ---: | ---: | ---: |
| Broad, narrow and empty queries chosen for this check | 24 | 28.98 | 6.36 |
| [Fixed German questions](../backend/evals/rag_questions_de.json) | 26 | 4.01 | 3.11 |
| Titles from the English file | 22 | 41.90 | 12.11 |
| Titles from the German supplement | 6 | 2.49 | 1.55 |
| Titles from the Portuguese and Spanish supplement | 10 | 5.86 | 2.15 |
| **All** | **88** | **83.23** | **25.28** |

We sampled titles at the midpoints of equal-sized intervals in each input.
All 651,109 ranked passage IDs, their order, scores and the first five
resolved hits per query agreed exactly. Both runs applied the exclusions
for damaged text. The [regression tests](../backend/tests/test_passage_ranking.py)
keep the earlier scoring calculation for comparison.

This was one pass per version, timed after opening the index, with E5
disabled. The widest query took 10.31 and 1.84 CPU seconds respectively.
Some short searches became slower. The median for the 26 German questions
rose from 91 to 104 ms even as their total fell. CPU time does not include
waiting for disk or other requests on the shared machine.

## Privacy and maintenance

- The index contains the full passage texts. Keep the directory outside the
  repository and any folder served over HTTP. Files are readable only by their
  owner. A directory writable by other users is refused.
- The checksum detects accidental damage. It does not protect against someone
  who can write as the same user.
- Older indexes are not deleted automatically. Remove the directory when it is
  no longer needed. A process killed during a build can leave a `.build-`
  folder, which can be removed once no build is running.
- Processes that start together may each build the index once. The result is
  still correct.
- The whole index file is read for verification in every new process. Startup
  therefore still grows with the corpus, although far more slowly than a build.
