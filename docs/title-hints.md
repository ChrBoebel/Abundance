# Finding a paper from three title words

Hybrid search ranked the target first in **684 of 780** lookups on the
[extended OpenAlex collection](dataset.md#frozen-snapshot-supplement).
The [recorded CSV](../backend/evals/title_hints.csv) includes each target ID,
title, query, field, publication period and each method's first result ID.
Ranks start at one. A blank rank means the target missed the top ten.

| Method | First | Top five | MRR@10 |
| --- | ---: | ---: | ---: |
| Lexical (BM25) | 634 | 744 | 0.8735 |
| Hybrid without vector neighbors | 682 | 759 | 0.9192 |
| Hybrid | 684 | 756 | 0.9186 |

| Hybrid compared with | Wins | Ties | Losses | MRR@10 difference | Paired 95% confidence interval |
| --- | ---: | ---: | ---: | ---: | ---: |
| BM25 | 87 | 679 | 14 | +0.0452 | [+0.0336, +0.0565] |
| Hybrid without neighbors | 8 | 758 | 14 | −0.0006 | [−0.0057, +0.0042] |

The control preserves title reranking and the lexical fallback for queries
without a vector. It retains the gain over BM25. Adding neighbors moved
`phage therapy drug` from second to first and `term chronic hepatitis` from
second to ninth. The control interval spans zero, so the incremental benefit
of neighbors remains uncertain. These hints come directly from titles.
The results describe known-item lookup and say little about exploratory search.

## Replay the arithmetic offline

From the repository root with the [backend environment](../backend/README.md#local-catalog)
active, run the following. This reads only the recorded ranks as evaluation
data. It performs no searches and needs no corpus, model download or API keys.

```bash
cd backend
python -m evals.title_hints
```

MRR@10 averages `1 / rank`, with zero for a miss. Two misses tie.
The [original evaluator](../backend/src/abundance_research/scholar_eval_full.py)
computes both comparisons. It resamples paired differences within each of
the 26 fields and three periods, retaining ten queries per group. The bounds
are the 2.5th and 97.5th percentiles of 2,000 resamples with NumPy seed 42.

## Rerun the ranked searches

Stay in `backend/`. Exact reproduction requires the [same corpus bytes](dataset.md#coverage-measured-on-23-december-2026)
in `data/extended.jsonl`, SHA-256 `042d94da4b23a7c3dc450c6f60d3149e2c412273e572181de86af10dca006d9b`.
Refreshing the API base can change the targets and rankings. The
[title-hints-v1 protocol](search.md#finding-a-known-work-from-three-title-words)
selects the test cases from 485,540 eligible works. Each search receives
only the three query words and searches all 603,095 works.

```bash
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false
python -m abundance_research.scholar_eval_full --split test --corpus data/extended.jsonl --baseline lexical --details > /tmp/ab-extended-evaluation.json
python -m abundance_research.scholar_eval_full --split test --corpus data/extended.jsonl --baseline no_neighbors --details > /tmp/ab-extended-control.json
python -m evals.title_hints --export /tmp/ab-extended-evaluation.json /tmp/ab-extended-control.json > /tmp/title_hints.csv
cmp evals/title_hints.csv /tmp/title_hints.csv
```

The [exporter](../backend/evals/title_hints.py) checks the corpus fingerprints,
ordered cases, shared hybrid results, overall scores and intervals.
A silent `cmp` with exit code zero confirms a byte-for-byte match.
