# Live research comparison

The [comparison script](../backend/evals/live_comparison.py) runs the German
coding-assistant question through the FastAPI research stream. It asks for a
comparison of the Peng et al. Copilot experiment and the 2025 METR study,
including the outcomes measured and their relevance to an existing project.

## Run locally

Install the [backend development dependencies](../backend/README.md#run) and
configure `OPENROUTER_API_KEY` and `TAVILY_API_KEY` in `backend/.env` or the
process environment. From the repository root, run the following command.
Each selected model incurs real model and search usage.

```bash
cd backend
.venv/bin/python -m evals.live_comparison --live --models deepseek-v4.1-flash-1214 gemini-3.8-flash
```

The script uses an in-process test client and in-memory storage. Each model
plans its own searches in quick mode, with up to three searches and nine
admitted sources. The models may receive different evidence. The separate
claim verifier stays pinned to `deepseek-v4-flash` for both runs.

The second fixed question asks about the randomized hybrid work trial at
Trip.com. Use `--case hybrid-work --models deepseek-v4.1-flash-1214` with
`--live` to run it separately. The same thresholds apply. The test asks
for the two attrition rates, the performance assessments and limitations.
The [original study, Figure 2](https://pmc.ncbi.nlm.nih.gov/articles/PMC11208135/#Fig2)
reports 7.2% for the control group and 4.8% for the hybrid group. The
absolute difference is 2.4 percentage points, about one third in relative
terms. Other outcomes require their own evidence.

The default question overwrites `backend/evals/results/live-<alias>.json`.
The hybrid case uses `live-hybrid-work-<alias>.json`. Keep these
ignored files local. They contain report text, source links and metrics.
The script exits unsuccessfully on search or stream failures and on failed
[deterministic checks](../backend/src/abundance_research/eval_harness.py).

### Inspect the recorded run

The [public recording](../frontend/lib/example-trace.json) contains aggregate
counts, usage and relative operation times from the last row in the table
below. It has no question, response text, URLs, absolute timestamps or run
identifiers. The reader uses the same [validated data](../frontend/lib/research-records.ts)
and [timeline](../frontend/lib/run-diagnostics.ts) as the private workspace.
Overlapping spans within a role count only once toward elapsed time. The
stacked breakdown is omitted if different roles overlap.

After running the live comparison, inspect a local export without making
further requests. The example in Git remains pinned to the original run.

```bash
cd frontend
node --experimental-strip-types scripts/trace.mjs > /tmp/abundance-comparison.json
```

## Interpret the results

Check `evaluation.evidence_assessment` and `evaluation.claim_verification`
separately. A completed report can pass the deterministic checks even if
either stage is unavailable. Citation integrity measures whether references
resolve to admitted sources. To review factual accuracy, compare each finding
with its cited excerpt, including the direction of change, units, sample and
scope. Check whether each study measured the same outcome before drawing
conclusions about other projects.

The `metrics.usage.cost_usd` field includes model charges reported by
OpenRouter. Tavily usage is separate. A missing charge means the price is
unknown. Use the [evaluation baseline gate](../backend/README.md#evaluation-baseline-gate)
for comparisons across a broader set of questions.

## Observations on 23 December 2026

Early runs failed during synthesis for DeepSeek (`model_output_invalid`)
and with a provider error for Gemini (`provider_unavailable`). The following
runs used progressively revised prompts and schema handling. Each completed
run made three successful searches. The times include the verification stage.

| Model and revision | Time | Model cost (USD) | Claims | Sources | Deterministic checks | Claim verification |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| Gemini 3.8 Flash, initial successful run | 54.86 s | 0.034074 | 5 | 9 | Passed | Unavailable |
| DeepSeek V4.1 Flash 1214, up to four pairs per batch | 97.31 s | 0.005224 | 10 | 9 | Passed | Unavailable |
| DeepSeek V4.1 Flash 1214, shorter quick report and two pairs per batch | 63.61 s | 0.003485 | 5 | 9 | Passed | Unavailable |
| DeepSeek V4.1 Flash 1214, split retries | 119.12 s | 0.005604 | 5 | 8 | Passed | 7 of 10 pairs checked |
| DeepSeek V4.1 Flash 1214, synthesis v4 | 88.44 s | 0.005779 | 5 | 9 | Passed | 5 of 5 pairs checked |
| DeepSeek V4.1 Flash 1214, synthesis v5 | 75.59 s | 0.004103 | 5 | 9 | Failed on source use | 2 of 5 pairs checked |
| DeepSeek V4.1 Flash 1214, synthesis v6 and assessor v2 | 98.47 s | 0.005666 | 5 | 9 | Passed | 2 of 5 pairs checked |
| DeepSeek V4.1 Flash 1214, same synthesis, planner v5 and scholarly domain preference | 74.94 s | 0.004908 | 4 | 9 | Failed on source use | 4 of 4 pairs checked |

The first successful DeepSeek run omitted the unrelated Scholar router
while it was under development. The last run included it. The first three
reports described a reduction in completion time for the isolated
Copilot task and an increase for the experienced developers working in
familiar repositories. Every claim had a citation and all references
resolved. One sentence in the third report included internal source labels
in the prose and the German translation of “greenfield” was awkward.

### Diagnosing a supported but inaccurate sentence

1. **Truncation.** The third run hit the verifier's 1,200-token output limit
   twice on its second batch. The adapter now splits a failed batch on a
   schema retry and keeps earlier bound results. This recovered seven of ten
   pairs in the fourth run. Four claims had insufficient support and one
   remained unverifiable. Complex claims combined several outcomes.
2. **Smaller claims.** Synthesis v4 requested one outcome per claim. The
   verifier received focused passages and could run two batches concurrently.
   It returned five supported claims with verbatim quotes. All source IDs
   resolved, and five of nine admitted sources were used.
3. **Checking the original.** One claim repeated a secondary article's
   figure of 7% for an increase in task success. [Peng et al., pp. 5–6](https://arxiv.org/pdf/2302.06590#page=5)
   report an estimated difference of **seven percentage points** without
   statistical significance. The time result was a different outcome.
   Participants who finished the isolated task with Copilot took 55.8% less
   time on average. [METR's initial 2025 experiment](https://metr.org/blog/2025-07-10-early-2025-ai-experienced-os-dev-study/)
   measured a 19% increase in time on real issues in familiar repositories.
   The two setups cannot predict the effect in an arbitrary team.
4. **Follow-up.** Synthesis v5 asked for precise units, significance and
   scope. All five claims cited admitted evidence. Only two of nine sources
   were used, which failed the existing `insufficient_evidence_utilization`
   check. The assessor produced invalid structured output. Verification
   covered two claims with support, leaving three unverified. A statement
   of no effect on success also went beyond the original result. A failure
   to establish an effect leaves open whether an effect exists.
5. **Who finished?** With synthesis v6, the assessor reviewed nine of nine
   sources. All were secondary accounts. The verifier checked two of five
   pairs and found support for one. The report treated all 95 randomized
   participants as finishers and described time as the only outcome.
   [Peng et al., p. 5](https://arxiv.org/pdf/2302.06590#page=5) condition the
   time comparison on task completion and separately report the success rate.
   The report passed deterministic checks, including use of three sources.
6. **Changing retrieval.** Short bibliographic queries and a scholarly
   domain preference brought the [METR paper](https://arxiv.org/pdf/2507.09089)
   into the citations. The report no longer said that all 95 completed the
   task. For Peng it used a bibliographic summary and described a time
   reduction as a speed increase, leaving the denominator ambiguous. The
   assessor covered all nine sources. The verifier checked four claims,
   marking one supported and three insufficient. Two of nine sources were
   cited (22.2%), below the 25% threshold. This failed run is retained here.

The last search also surfaced several copies of the METR paper. Two URLs
may resolve to versions of the same study. The [report contract](../backend/src/abundance_research/application/report_contract.py)
now checks for matching arXiv identifiers, DOI resolver paths and substantial
matching titles before treating two citations as corroboration. Both links
remain available to the reader. These [offline checks](../backend/tests/test_report_contract.py)
postdate the final live row. They do not change its source count or score.

The [measurement checks](../backend/tests/test_measurements.py) added after
v5 flag explicit percentage versus percentage-point conflicts and some
unsupported statements of no effect. If a number comes from a source whose
primary status is unknown, the report prompts the reader to check the original.
These rules have offline regression coverage and were active from synthesis
v6 onward. They cannot detect an error repeated consistently across sources
or determine whether a number refers to enrollment or completion.

Graph v8 adds a check on duration versus speed. A quoted time reduction
of 55.8% cannot directly support a claim of a 55.8% increase in speed.
A measurement warning also caps a draft claim's confidence at medium.
The [measurement tests](../backend/tests/test_measurements.py) include
ambiguous and negated counterexamples. These changes postdate this table.

These are individual development observations on one question. They include
different source sets, model endpoints and prompt revisions. Failed or
interrupted attempts without a completed report are outside the table. The
numbers cannot rank providers or establish a production success rate.
The [public example](../frontend/lib/example-report.ts) was written separately.
Its methodology dialog lets readers inspect this failure alongside the original.
