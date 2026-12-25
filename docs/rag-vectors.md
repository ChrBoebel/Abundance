# Multilingual passage vectors

The local search can add semantic matches from
[multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small).
It is meant for German questions about English abstracts, where both texts
share few words. The [component](../backend/src/abundance_research/adapters/passage_vectors.py)
encodes the passages stored in the search index. Titles are not encoded and
never replace a passage as evidence.

## Build

The [search guide](search.md) explains how to install the optional packages and
download the pinned model. The build command uses these local files and fails if
they are missing. Run it from `backend`.

```bash
python -m abundance_research.adapters.passage_vectors data/rag/abstracts.jsonl --workers 4
```

An interrupted build continues with the next passage when the command is
repeated. On our 8-core test machine, four workers encoded about 33 passages
per second under other load. Each passage needs 1,540 bytes on disk.

Files are stored in `~/.cache/abundance/rag-vectors` or in the directory named
by `RAG_VECTOR_DIR`. Each file name depends on the corpus, the lexical index
version, the passage text and the model configuration. A changed corpus
therefore needs a new build. Old files can be deleted by hand.

Without a matching file, the search stays lexical. It starts no download and
encodes no passages. The same applies if the packages or the model are missing
or a vector file is damaged.

### Extend a finished corpus

When new documents are appended to a corpus, the finished vectors of the first
part can be reused. The longer file must start with all bytes of the shorter
one.

```bash
python -m abundance_research.adapters.passage_vectors data/rag/atlas-en-de.jsonl \
  --reuse-prefix data/rag/atlas.jsonl --workers 4
```

The command copies vectors only after these checks succeed.

- The shorter corpus is an exact prefix that ends with a complete line.
- Its vector file belongs to the same model configuration, index version and
  passage length. The digest in its name must match the first passages of the
  new index in text and order.
- All rows are finite unit vectors, and each stored average fits its vector.
- The local model reproduces 64 evenly spaced passages bit for bit.

Any mismatch ends the command with an error. It neither falls back to a full
build nor changes the existing files. The old vectors are opened for reading
only and remain usable. The new file needs its full size on disk.

The builder computes averages in chunks of 256 passages. It copies complete
chunks and encodes the shorter last one again. Tests with a deterministic
encoder show that the result then equals a complete new build byte for byte.
The same check passed with the local multilingual E5 model on 826 German
abstracts. A separate build started from the first 320 documents and
copied 256 complete passage vectors. The finished file matched the
independently built file for all 1,144 passages byte for byte.

Repeat the same command after an interruption. It checks the copied part
again and continues with the next passage. Reuse is not available for vectors
from OpenRouter.

The vector files carry no checksum of their own. The sample would not reveal
two exchanged rows elsewhere in an altered file.

### Checks on the full Atlas

The English build resumed at 383,744 passages. Those rows still matched
the saved partial file byte for byte after the build finished. Extending
the [English index](atlas.md) to [four languages](rag-languages.md) copied
744,960 complete rows and recomputed the last 57 English passages along
with 28,291 new ones. The first 745,017 embeddings matched their English
counterparts exactly. All stored reference averages passed a fresh
calculation against the 24 reference questions.

| Abstract corpus | Passage rows | Rows re-encoded in a separate check | SHA-256 of the entire local `.f32` file |
| --- | ---: | ---: | --- |
| English | 745,017 | 385/385 identical | `ef272276e8cc8d8fa9d4e43e457d69333a7c12f53c66123df79871e484da298b` |
| Four languages | 773,308 | 578/578 identical | `4fe1a61877d239f0118deb0e591b5ce871dbc710e6b07622d25b6ddcbe00349e` |

These fingerprints describe the 25 December 2026 build on one machine.
The checks used 128 evenly spaced rows, rows around the resumption and
extension boundaries, and all nine [excluded passages](rag-languages.md#damaged-text).
Some English rows were tested in both files. The samples do not establish
that every vector belongs to the right passage.

## Minimum similarity

E5 gives almost every pair of texts a high cosine similarity. The
[model card](https://huggingface.co/intfloat/multilingual-e5-small#faq) puts
typical values between 0.7 and 1.0. The level can also differ between passages
and languages, so one fixed cosine threshold is hard to interpret.

The build therefore compares each passage with 24 unrelated reference questions
and stores the average. A passage counts as evidence if its similarity to the
actual question exceeds this average by at least 0.10. The reference questions
are part of the model configuration and contain none of the evaluation
questions.

[Reciprocal rank fusion](https://doi.org/10.1145/1571941.1572114) combines the
two result lists. Each list applies its own minimum first. Fusion cannot
promote a passage that both searches rejected.

## Development results

We chose the minimum with the [24 fixed questions](rag-sample.md#fixed-questions)
on 24 December 2026. These figures describe development data and are no
independent test. The corpus is the published sample of 16 German notes, and
the lexical index version was `fts5-de-en-v2`.

| Method | Hit@1 | Hit@3 | Empty negative controls |
| --- | ---: | ---: | ---: |
| Lexical | 13/18 | 17/18 | 5/6 |
| E5 | 12/18 | 12/18 | 6/6 |
| Combined | 16/18 | 16/18 | 5/6 |

The combination improved the first result and lost one match among the first
three. Running `python -m evals.rag_demo --evaluate` prints the lexical row
without vectors and the combined row after a build for `data/rag-sample.jsonl`.

| Minimum | E5 Hit@1 | E5 empty negative controls |
| ---: | ---: | ---: |
| 0.08 | 15/18 | 5/6 |
| 0.09 | 13/18 | 5/6 |
| **0.10** | 12/18 | 6/6 |
| 0.11 | 8/18 | 6/6 |

We use 0.10 because it was the lowest tested value that kept all negative
controls empty. It misses relevant passages. During development we also looked
at 16 short English texts that are not published. Their results are omitted
because readers cannot reproduce them.

## Title diagnostic for the full corpus

The [diagnostic](../backend/evals/rag_retrieval.py) uses titles as queries and
checks whether each one leads back to its own abstract. It takes the ten works
with the smallest SHA-256 of their ID in every field. This rule was fixed
before any run. The search ranks passage text only, and the ID is compared
after retrieval.

Build the vectors first, then run the comparison from `backend`.

```bash
python -m evals.rag_retrieval data/rag/abstracts.jsonl
```

The command prints JSON with counts for lexical and combined retrieval, per
field and overall. `other_only` means that the search returned results without
the work itself among the first five. `empty` means that it returned nothing.
Together with `hit@5` they add up to the number of queries. The output contains
no titles, texts, document IDs or paths. Missing or unusable vectors end the
command with an error and no report.

This is a title-to-abstract check and no measure of question answering.

- Authors often reuse title words in the abstract, which favors lexical search.
- The lexical search does not count a title word missing from the abstract as a
  gap for that work. The work itself therefore passes the lexical minimum more
  easily than it would for a free question.
- Another result can be relevant even though it counts as `other_only`.
- Titles and abstracts are mostly in the same language. The check says little
  about German questions.
- Every field has the same weight in the selection, regardless of its size.

### German questions

The same command accepts a fixed file with one German question per field. Each
question belongs to the first work of the selection above. Its author sees the
title, but neither the abstract nor any search result.

```bash
python -m evals.rag_retrieval data/rag/abstracts.jsonl --questions evals/rag_questions_de.json
```

The file is a list of objects with `field`, `id` and `question`. The command
stops before the first search if a question is missing, repeated or empty, or
if a field or ID differs from the selection. The report has its own `protocol`
value and records the SHA-256 of the question file under `versions`. Without
`--questions`, the command runs the title check.

One question per field gives a small sample. It shows whether a German question
finds one known abstract, and other relevant results still count as
`other_only`. The question follows the title, so it may be closer to the
abstract than a question from daily research.

### Measurements on 45,756 abstracts

The [English abstract corpus](rag-corpus.md) yielded 68,242 passages. The
questions and the minimum similarity were fixed before this comparison.
The [text quality check](rag-languages.md#damaged-text) later excluded
two passages of one damaged abstract. Testing each of them as a query
found that passage with both methods before exclusion and with neither
afterwards. None of the 286 target works was affected. Repeating the
benchmark reproduced every count, including the breakdown by field.

| Queries | Retrieval | Hit@1 | Hit@5 | Other works only | Empty |
| --- | --- | ---: | ---: | ---: | ---: |
| [26 German questions](quality/rag-german.json) | FTS5 | 0 | 0 | 0 | 26 |
| Same questions | FTS5 + local E5-small | 10 | 14 | 6 | 6 |
| [260 English titles](quality/rag-titles.json) | FTS5 | 242 | 253 | 7 | 0 |
| Same titles | FTS5 + local E5-small | 244 | 256 | 4 | 0 |

These are counts of known works recovered. With German questions the
combination recovered 14 targets in the first five results and missed 12.
On the much easier title task, adding E5 recovered three more targets.
The [question file](../backend/evals/rag_questions_de.json) and each
report's version identifiers make the two tasks distinguishable. Neither
task tests the faithfulness of a generated answer.

### Finding an abstract by title on Atlas

The [English Atlas index](atlas.md) contains 499,013 abstracts split into
745,017 passages. With the same sampling rule, the [title check](quality/rag-atlas-titles.json)
selected ten works per field. None was on the text exclusion list.

| Retrieval | Hit@1 | Hit@5 | Other works only | Empty |
| --- | ---: | ---: | ---: | ---: |
| FTS5 | 221/260 | 235/260 | 23 | 2 |
| FTS5 + local E5-small | 231/260 | 246/260 | 14 | 0 |

Adding E5 yielded 11 more top-five hits on this set. Fourteen titles
still led only to other works. The sample changes when the corpus grows,
so comparing these counts with the earlier title check mixes two effects.
The German question test below keeps the targets fixed.

```bash
python -m evals.rag_retrieval data/rag/atlas.jsonl
```

### Carry the same questions to a larger corpus

Changing the corpus changes which works have the smallest ID hashes.
Use `--transfer-from` to hold the original targets fixed while searching
the [Atlas abstract export](atlas.md). Only the target needs vectors.

```bash
python -m evals.rag_retrieval data/rag/atlas.jsonl \
  --questions evals/rag_questions_de.json \
  --transfer-from data/rag/abstracts.jsonl
```

The evaluator validates the questions against the original corpus first.
It then checks the target ID, field and exact text in the new corpus.
The `transfer` block reports how many works survived unchanged. Missing
or changed records count as misses even if an equivalent work ranks first.
Every question stays in the denominator. This distinguishes a loss of
coverage in the underlying dataset from a change in retrieval quality.

#### What changed on Atlas

On 25 December 2026 the [English Atlas run](quality/rag-atlas-transfer.json)
verified all 26 targets. None were missing, changed or excluded. Running
the transfer protocol back against the original collection reproduced
every count, including those for individual fields. These questions test
**passage retrieval**. The [title search](search.md#fixed-target-test)
uses its own questions and targets.

| Abstracts | Retrieval | Hit@1 | Hit@5 | Other works only | Empty |
| --- | --- | ---: | ---: | ---: | ---: |
| 45,756 | FTS5 | 0 | 0 | 0 | 26 |
| 45,756 | FTS5 + local E5-small | 10 | 14 | 6 | 6 |
| 499,013 | FTS5 | 0 | 0 | 1 | 25 |
| 499,013 | FTS5 + local E5-small | 5 | 10 | 12 | 4 |
| 521,736 | FTS5 | 0 | 0 | 21 | 5 |
| 521,736 | FTS5 + local E5-small | 1 | 9 | 16 | 1 |

With the same German questions and the larger English index, four
previous top-five matches fell below the cutoff and no new one entered.
To see how far they fell, we repeated the combined search with
`LocalCorpusEvidenceSource.retrieve(question, limit=50)` and compared
work IDs after ranking. The four appeared at ranks **6, 8, 13 and 14**.
This extra check leaves the five-result metric unchanged. A competing
paper may also be useful, but these labels give it no credit.

The [four-language run](quality/rag-atlas-multilingual-transfer.json)
kept the same 26 English targets. All 26 were verified, with zero missing,
changed or excluded. Adding German, Portuguese and Spanish dropped one
more target out of the first five and four out of first place. The number
of empty lists fell from four to one. No query gained a new top-five
match. To repeat the run, change only the target file in the
command above to `data/rag/atlas-en-de-pt-es.jsonl`.

### What if the passage query is in English?

All 26 targets have English abstracts. After seeing the transfer results
we ran an exploratory check with the [local Marian translator](search.md#local-german-query-translation).
It translated all 26 German questions. We used the four-language index
alone, without editorial notes, web search or a planning model.

| Input to the passage search | Hit@1 | Hit@5 | Other works only | Empty |
| --- | ---: | ---: | ---: | ---: |
| German, E5 alone | 5 | 10 | 12 | 4 |
| German, FTS5 + E5 | 1 | 9 | 16 | 1 |
| Local English translation, FTS5 + E5 | 11 | 16 | 10 | 0 |
| English and German in alternating order, FTS5 + E5 | 11 | 16 | 10 | 0 |

Both translated variants recovered the nine previous top-five hits and
seven additional targets. The English-first pair uses the passage
agent's normal alternation. In a real DeepSearch, the [planner](../backend/src/abundance_research/adapters/models.py)
writes an English query for each facet. It can choose different terms
from Marian, and the original facet remains available to the passage
agent. The table measures a local substitute for that input. It cannot
predict the outcome of a live search.

To reproduce the check on a prepared index, run from `backend/` with
the [index and vector directories](atlas-private.md#1-settings) set.
The code compares work IDs locally before the agent turns hits into
links. It prints only counts, in the order of the four rows above.

```bash
python - <<'PY'
import json
from pathlib import Path
from threading import Event
from abundance_research.adapters.local_corpus import LocalCorpusEvidenceSource, PassagesAgent
from abundance_research.domain import Origin, ResearchUnit
from abundance_research.scholar_translation import Translator, model_directory

source = LocalCorpusEvidenceSource(Path("data/rag/atlas-en-de-pt-es.jsonl"), prepared_only=True)
db = source._index()
agent = PassagesAgent([source])
translator = Translator(model_directory())
counts = [[0] * 4 for _ in range(4)]
for case in json.loads(Path("evals/rag_questions_de.json").read_text(encoding="utf-8")):
    de = case["question"]
    en = translator.translate(de)
    assert en and source._vectors
    semantic = source._vectors.search(de)
    assert semantic is not None
    lists = [source._hits(db, semantic, 5)]
    for query, intent in [(de, ""), (en, ""), (en, de)]:
        unit = ResearchUnit(question=query, intent=intent, purpose="diagnostic", origin=Origin.PASSAGES)
        lists.append([hit for _, _, hit in agent._collect(unit, 5, Event())])
        assert source._vectors
    for row, hits in zip(counts, lists, strict=True):
        ids = [hit.document_id for hit in hits]
        target = case["id"]
        row[0] += ids[:1] == [target]
        row[1] += target in ids
        row[2] += bool(ids) and target not in ids
        row[3] += not ids
print(counts)
PY
```

## Limits

- Six negative controls cannot establish a false positive rate.
- A larger corpus offers more chances for an accidental match. The minimum
  needs a separate check on the full corpus with questions not used here.
- A high similarity shows related content. It does not show that a passage
  answers the question or supports a claim.
- Texts beyond 512 tokens are cut. The longest note in the sample has 264.
- The quantized model file targets processors with AVX-512 VNNI. Other
  processors may produce slightly different scores.
