# Does a local collection help a web research agent?

The app combines a catalog, local passages and web search in one DeepSearch
run. The [measurement CLI](../backend/evals/live_comparison.py) also supports
a web-only control. This protocol fixes three questions and the points to
check before running the comparison. It complements the
[repeated development trials](joint-eval.md).

## What to check in the answers

The two modes get the same German question. Review each answer for the
requested comparison, direction, unit, scope and a link to the original.
An unsupported or unmentioned detail stays visible as a gap. A model's
agreement with an excerpt does not establish that the answer is complete.

| Question | Reference points for review |
| --- | --- |
| Coding assistants | [Peng et al.](https://arxiv.org/pdf/2302.06590#page=5) measured completion time on a JavaScript HTTP server task. Successful participants using Copilot took **55.8% less time** on average. [METR](https://metr.org/blog/2025-07-10-early-2025-ai-experienced-os-dev-study/) reported **19% more time** across 246 issues from 16 experienced developers working in familiar repositories. The two settings differ in task and population. |
| Hybrid work | [Bloom et al.](https://pmc.ncbi.nlm.nih.gov/articles/PMC11208135/#Fig2) compared **7.2% control** with **4.8% hybrid**, a difference of 2.4 percentage points. Check for both rates, the equivalence margin on performance reviews, and limits of applying one company's optional two-day arrangement elsewhere. See the [subgroup audit](joint-eval.md) for the two commute thresholds. |
| Class size | [Krueger](https://doi.org/10.1162/003355399556052) studied randomized class sizes in Tennessee. His estimate for standardized tests was **four percentile points** in the first year in a small class. [Hanushek](https://hanushek.stanford.edu/publications/some-findings-independent-investigation-tennessee-star-experiment-and-other) questioned implementation, possible bias and generalization to smaller reductions. [Angrist et al.](https://www.nber.org/papers/w23486) used enrollment thresholds in Israel and found no detectable gain in the later sample. This is a separate setting and design. |

The notes shipped with Abundance cover the studies in the first two
questions. The education question has no corresponding note. Report it
separately. The development work repeatedly used the hybrid-work question.

## Matched conditions

Run the cases on one checkout, in fresh processes, with the same model,
verification enabled and no transport retries. Run web first for coding
and class size, hybrid first for hybrid work. Keep both results even if a
quality check fails. For each hybrid run, use the same local catalog, the
same optional abstract corpus and the same embeddings. The additional
lookup of originals from local leads can use more web credits and time.
The [budget](adr/0005-joint-multi-agent-deepsearch.md#limits) may then
leave less room for follow-up searches.

These are paid calls. After [preparing the embeddings](embeddings.md)
and the [research environment](live.md), run from `backend/`. This example
uses the extended collection. Change `topic` and order as described above.

```bash
export SCHOLAR_DATASET=extended
topic=class-size
model=deepseek-v4.1-flash-1214
python -m evals.live_comparison --live --case "$topic" --verify-claims \
  --models "$model" --retrieval-mode web --no-retries
python -m evals.live_comparison --live --case "$topic" --verify-claims \
  --models "$model" --retrieval-mode hybrid --embeddings openrouter \
  --corpus data/rag/abstracts.jsonl
```

Use the paths reported by the commands. Pass the web file first in every pair,
regardless of which ran first.

```bash
python -m evals.paired_runs web.json hybrid.json
```

The [offline comparison](../backend/evals/paired_runs.py) rejects reused
runs and conflicting recorded configurations. It cannot detect every
environment difference, such as a changed timeout. It reports source
overlap by work identity, model judgments, failures, spend and web credits.
It excludes queries, report text, source titles and URLs. Keep the two
input files private.

One pair per question can expose a failure and suggest a follow-up test.
It cannot establish which system usually performs better. Search plans,
website availability and model outputs vary between runs.
