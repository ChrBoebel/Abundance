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

## First paired results

On 24 December 2026 we ran the [predefined comparison](https://github.com/ChrBoebel/Abundance/blob/088a07a/docs/paired-eval.md)
on graph v15. Five of six runs produced a report. **None passed every
automatic check.** Together they used $0.02215 in OpenRouter calls,
including embeddings, plus 68 Tavily credits. The
[machine-readable results](quality/paired-v15.json) include the failed run.

| Question | Retrieval | Seconds | Model USD | Web credits | Sources cited in supported claims / selected | Checks that failed |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Coding | Web | 47.9 | 0.003115 | 10 | 3/7 | Source use |
| Coding | Hybrid | 76.0 | 0.004284 | 12 | 3/7 | Source use |
| Hybrid work | Hybrid | 78.9 | 0.004999 | 13 | No report | Invalid model output |
| Hybrid work | Web | 53.2 | 0.003453 | 10 | 3/7 | Counterevidence, source use |
| Class size | Web | 71.4 | 0.002849 | 11 | 3/7 | Counterevidence, source use |
| Class size | Hybrid | 69.4 | 0.003446 | 12 | 4/7 | Counterevidence |

Both modes used DeepSeek V4.1 Flash (1214) in quick mode with v6 verification.
Hybrid searched 603,095 catalog records, 45,756 abstracts with local E5
and 16 notes with OpenRouter embeddings. In both complete pairs, only two
of the seven selected works matched by identity across modes. Multiple
versions of the same study can still count separately. A source may be
cited several times yet count just once. The verifier judged individual
claims, leaving the following problems in the answers.

- **Coding.** Hybrid reached both originals and gave the time saving for
  successful participants in Peng's task. It described the slowdown at
  METR, but left out the 19% estimate and treated predictions as counterevidence.
  Web included the estimate but used a secondary account of Peng and wrote
  the claims in English despite the German question.
- **Hybrid work.** The web answer included both quit rates and the
  performance margin. It called the absolute change 2.4% even though the
  difference was **2.4 percentage points**. The verifier accepted the
  claim. The hybrid run reached the 12,000-token completion limit while
  constructing claims. Its failed response yielded no final report.
- **Class size.** Both answers included the four-percentile-point
  estimate and an implementation concern. Hybrid relied on a repost
  for Krueger and a secondary account for Hoxby. It described a cut from
  30 to 15 pupils. [Hoxby's working paper](https://www.nber.org/papers/w6869)
  describes the range of starting class sizes. Neither answer established
  the separate result from the Israeli enrollment thresholds above.

The review compared model outputs with the cited references. It was
AI-assisted and has no independent human rating. Future comparisons
should test whether the named studies, measured outcomes and correct
units survive all the way from retrieval to the final answer.

## Replay after changing the composer

The [next six calls](quality/paired-v17.json) ran on graph v17 with the
same questions, scope, order, model selection and retry policy. Graph v16
had added the [publication notice register](notices.md). Graph v17
separated forecasts from observed results and limited how much text
the composer could generate. These are development cases. Both the
software and the retrieved pages can change between batches.

| Question | Retrieval | Seconds | Model USD | Web credits | Sources cited in supported claims / selected | Checks that failed |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Coding | Web | 67.0 | 0.003144 | 10 | 3/7 | Source use |
| Coding | Hybrid | 170.7 | 0.002362 | 12 | 3/7 | Counterevidence, topic focus, source use |
| Hybrid work | Hybrid | 18.2 | 0.000312 | No web step | No report | Invalid model output |
| Hybrid work | Web | 57.3 | 0.001912 | 10 | 1/4 | Counterevidence, supporting works, source use |
| Class size | Web | 68.9 | 0.003266 | 11 | 3/8 | Source use |
| Class size | Hybrid | 143.0 | 0.001951 | 11 | 3/7 | Counterevidence, source use |

Five reports completed. None passed every automatic check. OpenRouter
reported $0.01295 across the six attempts, including the failed call.
The five attempts reaching Tavily accounted for 54 credits. The machine
was also building embeddings and running tests. Latencies include local
work under contention. They do not isolate model or provider performance.

The composer returned all five responses within 537–1,721 output tokens
against a 5,000-token limit. The earlier failure resurfaced at a different
stage. The hybrid-work planner exhausted its 3,000-token limit before
retrieval. Per-call diagnostics recorded the response type, completion
token count, limit and stop reason. The public file keeps run totals only.

- **Coding.** Both answers used German and included the 19% slowdown.
  The web answer described the 55.8% result as faster completion. The
  quantity in [Peng's Results section](https://arxiv.org/pdf/2302.06590#page=5)
  is a reduction in mean time among completers. Hybrid put the two times,
  percentage, interval and a participant count into one claim. Its
  verifier marked the claim insufficiently supported.
- **Hybrid work.** The web report gave the correct 7.2% and 4.8% rates
  and their difference in percentage points. The verifier still marked
  the compound sentence insufficiently supported. The performance
  margin survived verification. There was no hybrid report to compare.
- **Class size.** Both reports covered the key estimate and the design
  critique. Both selected multiple pages about Hanushek's paper. The
  hybrid answer also called all 11,600 pupils kindergarteners. Its
  verifier accepted that statement, but [Krueger's account of enrollment](https://hceconomics.uchicago.edu/sites/default/files/events/Krueger_1999_QJE_v114_n2.pdf#page=6)
  explicitly describes later entrants in grades one through three.

The last error is a concrete reason to inspect original methods and
participant definitions even when the verification badge is positive.

## Third comparison with shorter claims

The [six v18 runs](quality/paired-v18.json) used the same conditions
and question order. [Graph v18](adr/0005-joint-multi-agent-deepsearch.md#short-claims-and-duplicate-copies-in-graph-v18)
changed planning, composition and the handling of copies. All six
reports completed. Each still failed at least one check. The planner
used 779–895 output tokens out of 3,000. The composer used 537–1,275
out of 5,000. The measurements include local work on a shared machine.

| Question | Retrieval | Seconds | Model USD | Reported web credits | Sources cited in supported claims / selected | Checks that failed |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Coding | Web | 57.5 | 0.002709 | 10 | 3/6 | Counterevidence |
| Coding | Hybrid | 133.8 | 0.002978 | 11 | 4/7 | Counterevidence |
| Hybrid work | Hybrid | 122.0 | 0.002637 | 12 | 2/7 | Counterevidence, supporting works, source use |
| Hybrid work | Web | 49.2 | 0.001779 | 10 | 3/6 | Counterevidence |
| Class size | Web | 59.9 | 0.002892 | 11 | 2/8 | Supporting works, source use |
| Class size | Hybrid | 118.4 | 0.002438 | 12 | 3/8 | Source use |

Model charges sum to $0.01543. The individual Tavily responses reported
66 credits. Two [key usage readings](https://docs.tavily.com/documentation/api-reference/endpoint/usage)
bracketing the experiment differed by 88 credits. The readings cover
the whole key over a longer interval. The extra 22 credits cannot be
assigned to these runs from the available data.

- **Coding.** Both answers gave the 19% slowdown and the 55.8% reduction.
  The web answer used secondary accounts of METR. Hybrid linked both
  original papers and specified the condition for the Copilot comparison
  (participants who finished). It omitted the wide 21–89% confidence
  interval in [Peng et al., page 5](https://arxiv.org/pdf/2302.06590#page=5).
  Its note on the age and size of the repositories matches
  [METR, page 19](https://arxiv.org/pdf/2507.09089#page=19).
- **Hybrid work.** Both retrieved [the original](https://pmc.ncbi.nlm.nih.gov/articles/PMC11208135/)
  and gave the two quit rates, 7.20% and 4.80%. Both described the
  performance finding in stronger terms than the equivalence margin
  warrants. Neither included a counterargument. The hybrid report cited
  [a study of remote work in India](https://doi.org/10.1086/721803) and
  identified the difference in working arrangements in an uncertainty note.
- **Class size.** Both recovered Krueger's main estimate and used
  Hanushek's critique. Each selected three pages for the same critique.
  The hybrid report cited two of them as different sources. The table
  retains the counts at the time of each run, including these duplicates.

In the coding and hybrid-work cases the hybrid answer cited one work
each that only the local searches had found in that run. Local discovery
can lead to an independently retrieved original. The reading sample
already includes notes on the two topics. These are small development
comparisons, and no preference between methods follows from them.

## Checking for copies without another paid run

The two v18 class-size runs each selected the [author's PDF](https://hanushek.stanford.edu/sites/default/files/publications/hanushek%201999%20EEPA%2021%282%29.pdf),
the [author's publication page](https://hanushek.stanford.edu/publications/some-findings-independent-investigation-tennessee-star-experiment-and-other)
and the [ERIC record](https://eric.ed.gov/?id=EJ592470) for one paper.
The author's name and the catalog's record number and publication details
changed the title key. Graph v19 removes those additions when their form
and the host agree. A subtitle or a commentary still has its own title.

An offline check compared v18 and v19 on 222 selected source rows in 31
completed reports. They comprised [five three-run series](joint-eval.md)
and the 16 completed reports from these three paired comparisons. The
check grouped rows within each report by publication identifier, then
by normalized title when the identifier was missing, then by URL if both
were missing. It used the title and URL only. Full runs have additional
evidence from the text.

The keys of ten rows changed. All ten referred to this one paper. Six
reports lost nine duplicate entries between them. The v18 class-size
reports each went from eight to six distinct keys. In the hybrid one,
three source links behind supported claims represented **two distinct
works**. These figures describe a replay of saved metadata. A live run can
spend the free reading slots on other sources and produce different claims.

As a separate check, we passed every stored title and URL in the
[6,808,154-work Atlas](atlas.md) through `bare_title` in
[`d5aeaaf`](https://github.com/ChrBoebel/Abundance/blob/d5aeaaf/backend/src/abundance_research/application/works.py)
and [`1c708d9`](https://github.com/ChrBoebel/Abundance/blob/1c708d9/backend/src/abundance_research/application/works.py).
The result was identical for every record. The scan reproduced the
catalog digest. This checks for unintended changes to stored titles.
The same papers can appear under different headings in web search.

## Checking the interpretation of a null result

The [v20 reporting rule](adr/0005-joint-multi-agent-deepsearch.md#interpreting-equivalence-tests-in-graph-v20)
adds a visible caveat when an equivalence result reads as an exact zero.
We replayed the 148 statement strings from the same 31 completed reports
without sending any new requests. The check used a placeholder source
and no private quotations. Fourteen statements triggered the caveat,
including the performance claim in both v18 hybrid-work reports.
All 148 statements remained unchanged. This tests the reporting rule on
the statements alone. It does not recheck their evidence or measure
how often a future reader will interpret a claim correctly.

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
