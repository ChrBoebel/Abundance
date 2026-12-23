# Finding cited papers from a title

Given the title of a paper, how often does Abundance find a paper it cites? On the **1,000 English test queries** in [BEIR SCIDOCS](https://arxiv.org/html/2104.08663v4#A4.SS8), local E5 retrieved at least one labeled citation in the first ten results for **487 queries**. BM25 did so for 431 and hybrid search for 401.

| Method | nDCG@10 | Recall@10 | Hit@10 |
| --- | ---: | ---: | ---: |
| SQLite BM25 | 0.1295 | 0.1343 | 0.431 |
| Hybrid | 0.1058 | 0.1197 | 0.401 |
| Multilingual E5 small | 0.1530 | 0.1587 | 0.487 |

Hybrid improved [known-paper lookup from three title words](search.md#extended-corpus) over BM25 but lost ground here. A cited paper can use different words from the paper citing it. Even E5 missed every labeled citation on 513 queries. These results argue for testing the two search tasks separately.

| Change in nDCG@10 | Mean | Paired 95% interval | Wins | Ties | Losses |
| --- | ---: | ---: | ---: | ---: | ---: |
| Hybrid minus BM25 | −0.0236 | [−0.0301, −0.0177] | 118 | 602 | 280 |
| E5 minus BM25 | +0.0236 | [+0.0156, +0.0317] | 306 | 495 | 199 |
| E5 minus hybrid | +0.0472 | [+0.0383, +0.0558] | 358 | 483 | 159 |

## What was measured

The [evaluator](../backend/evals/scidocs.py) uses the test split and the existing [production rankers](search.md#ranking). We fixed the protocol and metrics before comparing results and made no ranking changes based on these labels.

1. **Index titles only.** Read `_id` and `title` from `scidocs/corpus.jsonl`. Sort by ID for a stable row order. Leave other searchable fields and references empty and set every year and citation count to zero. This removes graph information, including the citation links being predicted. LSA trains on the 25,657 candidate titles. E5 uses the [same pinned local encoder](search.md#multilingual-title-search) as the app.
2. **Search the whole collection.** Pass each full `text` title from `scidocs/queries.jsonl` to `Scholar.search` without filters. The Python call bypasses HTTP validation. Ten titles exceeded the lexical and hybrid route's 16-term limit. All fit within 256 characters. Request eleven hits, [exclude the query ID](https://github.com/beir-cellar/beir/blob/main/beir/retrieval/evaluation.py#L63-L78) and keep the first ten. The two ID sets were disjoint.
3. **Score against external citations.** In `scidocs/qrels/test.tsv`, 4,928 pairs have score 1 and 25,000 sampled pairs have score 0. Each query has two to five positives. Only those positive IDs earn credit. Explicit zeros and unjudged papers keep their ranks. Misses, including empty lists, score zero without retries. All three methods returned results for every query.
4. **Give each query equal weight.** Binary nDCG@10 discounts each hit at one-based rank `r` by `1 / log2(r + 1)` and divides the sum by the ideal score for that query. Recall@10 is the fraction of labeled citations found. Hit@10 records whether any appeared. We independently checked the recorded rankings against scikit-learn's `ndcg_score` and recomputed recall and hits from the TSV.
5. **Compare within queries.** Sort queries by ID and resample the 1,000 paired nDCG differences with replacement 2,000 times using NumPy seed 42. The intervals show the 2.5th and 97.5th percentiles of the resampled means. They capture query variation on this corpus. They do not account for missing labels, shared papers or multiple comparisons.

The labels represent sampled direct citations. A useful related title may receive zero credit. This title-only adaptation omits abstracts, so the numbers are unsuitable for BEIR leaderboard comparisons. [E5 pretraining](https://arxiv.org/html/2402.05672v1#A1) included S2ORC citation pairs and SPECTER data. Overlap with these test papers is unknown.

## Reproduce

From the repository root, activate the [backend Python environment](../backend/README.md). The full run uses an x86 CPU. The first run downloads the public [BEIR archive](https://github.com/beir-cellar/beir) and, if absent, about 130 MiB of E5 files. No provider credentials are needed.

```bash
cd backend
python -m pip install -e ".[dev,multilingual]"
python -m pytest -q tests/test_scidocs.py
work=$(mktemp -d)
curl --fail --show-error --location --output "$work/scidocs.zip" \
  https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/scidocs.zip
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false
python -m evals.scidocs "$work/scidocs.zip" --download-model
```

For an offline rerun, omit `--download-model` and reuse the archive. Add `--details` to include ordered document IDs per query in the JSON report. Indexing progress goes to standard error. Each run builds and removes a private temporary index, leaving the application cache untouched. The fixture tests require neither the archive nor E5.

The 142,471,588-byte ZIP matched BEIR's published MD5 `38121350fc3a4d2f48850f6aff52e4a9`. The evaluator checks SHA-256 `96640201687767c9b1fcc5af7a80b90fb325b37fa25329c2586c25edcfa17ef1` before streaming the three members. The run used Python 3.11.18, SQLite 3.54.1, NumPy 2.4.6, scikit-learn 1.9.1, ONNX Runtime 1.32.0 and tokenizers 0.23.3. Different numerical libraries and CPU instructions can affect close rankings.

## Data provenance

[Cohan et al. (2020)](https://aclanthology.org/2020.acl-main.207/) introduced SciDocs. [Thakur et al. (2021)](https://arxiv.org/html/2104.08663v4#A4.SS8) adapted the direct-citation task for BEIR. License notices differ. The [AllenAI repository](https://github.com/allenai/scidocs/blob/master/LICENSE) lists CC BY 4.0, [BEIR Appendix E](https://arxiv.org/html/2104.08663v4#A5) lists GPLv3 and the current BEIR [corpus](https://huggingface.co/datasets/BeIR/scidocs) and [judgments](https://huggingface.co/datasets/BeIR/scidocs-qrels) cards list CC BY-SA 4.0. Abundance includes the evaluator, synthetic tests and aggregate results. The source data stay outside the repository.
