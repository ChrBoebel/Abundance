# Live research comparison

The [comparison script](../backend/evals/live_comparison.py) runs the German
coding-assistant question through the FastAPI research stream. It asks for a
comparison of the Peng et al. Copilot experiment and the 2025 METR study,
including the outcomes measured and their relevance to an existing project.
The [source audit in German](live-audit.md) compares four statements from
two live reports with the original papers, including an outcome that changed
between a working paper and the final publication.

The [verification experiment](verification.md) compares 26 development pairs
and 48 independently written controls. Version 5 failed the release test.
Version 6 passed with 129 of 144 correct control judgments. These are isolated
checks of claim–source pairs. The saved observations support offline scoring.

## Run locally

Install the [backend development dependencies](../backend/README.md#run) and
configure `OPENROUTER_API_KEY` and `TAVILY_API_KEY` in `backend/.env` or the
process environment. From the repository root, run the following command.
Each selected model incurs real model and search usage.

```bash
cd backend
.venv/bin/python -m evals.live_comparison --live --models deepseek-v4.1-flash-1214 gemini-3.8-flash
```

The script uses an in-process test client and in-memory storage. It defaults
to `--retrieval-mode web`, while the app itself defaults to `hybrid`. Quick
mode allows three web searches in the first round and up to two for the gaps
found. It selects at most eight works for reading. A failed read still uses a
slot. The models may receive different evidence.

The selected model plans, looks for gaps and writes the report. The reading
agent stays pinned to `deepseek-v4.1-flash-1214`. Pass `--verify-claims` to
have `deepseek-v4-flash` check the claims against their sources. Without it,
every claim is reported as not checked. See the [run budgets](adr/0005-joint-multi-agent-deepsearch.md)
for the model and tool limits.

The second fixed question asks about the randomized hybrid work trial at
Trip.com. Use `--case hybrid-work --models deepseek-v4.1-flash-1214` with
`--live` to run it separately. The same thresholds apply. The test asks
for the two attrition rates, the performance assessments and limitations.
The [original study, Figure 2](https://pmc.ncbi.nlm.nih.gov/articles/PMC11208135/#Fig2)
reports 7.2% for the control group and 4.8% for the hybrid group. The
absolute difference is 2.4 percentage points, about one third in relative
terms. Other outcomes require their own evidence.

The third case, `--case class-size`, asks about Tennessee's STAR experiment.
It has no corresponding editorial note. The [paired protocol](paired-eval.md)
compares each question separately with a web-only control. In web mode
`--no-retries` sets the same transport retry count as hybrid mode.

The results go to `backend/evals/results/`. In web mode, the default question
writes `live-<alias>.json` and the other questions write
`live-<case>-<alias>.json`. The other modes write
`live-<mode>-<embeddings>-<case>-<alias>.json`. The script never overwrites a
result. Further runs end in `-2`, `-3` and so on. Keep these
ignored files local. They contain report text, source links and metrics.
The script exits unsuccessfully on search or stream failures and on failed
[deterministic checks](../backend/src/abundance_research/eval_harness.py).

### Combining web evidence and study notes

Hybrid mode searches the paper catalog, the bundled study notes and the web in
one run. Local mode leaves out the web. Both take exactly one model and disable
automatic transport retries. The notes use the local encoder unless you pass
`--embeddings openrouter`. An optional `--corpus` adds paper abstracts with
local vectors, which only give leads to originals. After preparing the
[OpenRouter vectors](embeddings.md) and the [catalog](search.md), run from
`backend/`.

```bash
python -m evals.live_comparison --live --case hybrid-work \
  --retrieval-mode hybrid --embeddings openrouter --require-vectors \
  --verify-claims --models deepseek-v4.1-flash-1214
```

The command refuses to start a paid run if the selected vector file or the
catalog is missing. It checks the exact encoder version, requires a cited
passage from a note and verifies each note's ID, title, URL, text basis and character bounds. The
run manifest can show that vectors were active. The ranking also uses lexical
matches, so the manifest cannot attribute one citation to the encoder alone.
A report that cites only originals therefore fails `--require-vectors`, even if
all vectors were active. With `--verify-claims`, a hybrid run is also checked
against the [acceptance criteria](adr/0005-joint-multi-agent-deepsearch.md#acceptance).

Run the command three times, then compare the saved files offline.

```bash
python -m evals.joint_series \
  evals/results/live-hybrid-openrouter-hybrid-work-deepseek-v4.1-flash-1214.json \
  evals/results/live-hybrid-openrouter-hybrid-work-deepseek-v4.1-flash-1214-2.json \
  evals/results/live-hybrid-openrouter-hybrid-work-deepseek-v4.1-flash-1214-3.json
```

The [series script](../backend/evals/joint_series.py) prints counts, states,
the median duration and the cost. It leaves out report text, titles, links, paths
and queries. It refuses repeated runs and runs with different settings. An
unknown price stays unknown. The summary does not approve a release, because
a person must still compare the quotes with the originals. The
[first v14 series](quality/hybrid-work-v14.json) and its
[source review](joint-eval.md) show how accepted individual claims can
leave part of the question unanswered.

Read the round counts alongside their status. A successful gap review can
report zero gaps. A failed review sets `gapReviewFailed` and omits the count.
A skipped review omits both fields. Older records can lack a status. The
exporter checks the operation log before retaining an older zero. It also
distinguishes selected sources from completed readings. The private file can
include per-question counts under `trace.synthesis`. These counts stay out
of the [public replay](../frontend/lib/recorded-run.json).

On 24 December 2026, we ran the same Trip.com question three times with
DeepSeek V4.1 Flash 1214, the separate DeepSeek V4 Flash 0731 verifier,
OpenRouter E5-large and Tavily. All three [recorded runs](quality/hybrid-work-v13.json)
admitted three notes and six web sources, assessed all nine and produced
five cited claims. Each used three Tavily advanced searches. The USD
figures include the embedding charges. [Tavily credits](https://docs.tavily.com/documentation/api-reference/endpoint/search)
are separate.

| Graph / verifier | Output limit per batch | Cited notes + web | Checked pairs | Seconds | USD |
| --- | ---: | ---: | ---: | ---: | ---: |
| v12 / v3 | 1,200 | 2 + 2 | 0/5 | 74.4 | 0.004678 |
| v13 / v3 | 2,400 | 1 + 1 | 0/5 | 111.5 | 0.004170 |
| v13 / v4 | 2,400 | 2 + 1 | 0/5 | 82.1 | 0.004401 |

The first run passed the old structural gate. With the new coverage check
all three fall short. Each reported `model_output_invalid` during verification.
These are separate model runs with varying evidence. They cannot isolate
the effect of a prompt change.

The v4 verifier selects numbered sentences and lets code bind the exact
source text. On the [12 short fixtures](../backend/evals/claim-verification-cases.json)
it bound all expected passages and agreed on 11 verdicts in a single trial.
The instruction-injection case received `unverifiable` instead of
`insufficient`. In a follow-up with two longer German claims and their
notes from the third run, the combined response hit the 2,400-token limit.
When checked separately, one response finished and one hit the same limit.
This reproduces a failure mode. We did not retain the raw model output
from the three full runs and cannot infer that every failure had this cause.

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
node --experimental-strip-types scripts/trace.mjs hybrid-work > /tmp/abundance-hybrid.json
```

## Hybrid work

On 24 December 2026 an isolated Chrome session opened DeepSearch with the
hybrid-work question in a fragment, entered the private workspace through
the real login page, and selected Quick and DeepSeek V4.1 Flash 1214.
A dry run verified that login and prefill made no submissions. The live
session allowed one matching submission to the loopback server and blocked
external browser requests. The server used OpenRouter and Tavily. Chrome
received 25 events ending in `run.completed` and displayed the report and
its operation timeline. The test used the graph v8 backend and in-memory
storage. The [aggregate trace](../frontend/lib/hybrid-trace.json) and
[two selected statements](live-audit.md) are public. The raw report,
session and provider events remain outside Git.

| Measurement | Observed |
| --- | ---: |
| End-to-end research operation | 87.715 s |
| Successful searches / admitted records | 3 / 9 |
| Sources assessed | 9 of 9 |
| Claims with a resolved citation | 5 of 5 |
| Pairs with a bound verdict | 2 of 5 |
| Supported among checked pairs | 2 of 2 |
| Sources cited by claims or objections | 2 of 9 (22.2%) |
| Input / output tokens | 33,586 / 17,191 |
| Model charges excluding Tavily | USD 0.006401 |

**The report failed the 25% source-use check.** It relied on two versions
of one experiment. Citing additional copies to cross the threshold would
add little evidence. The verifier returned partial coverage without an
error code. The archived metrics cannot tell which three claims lacked a
bound verdict or why. All seven operation spans completed. A successful
span alone does not establish that the verifier covered every claim.

An offline [five-pair regression](../backend/tests/test_engine.py) reproduced
the same coverage with a simulated timeout. Graph v9 now preserves a known
batch failure code alongside retained results. This is a possible cause of
partial coverage. It does not diagnose the earlier live run retroactively.

The report gave the correct sample size (1,612 participants),
attrition rates (7.2% and 4.8%) and interpretation of the difference
(2.4 percentage points, about one third). Its description of performance
reviews matched the two-year equivalence tests in the
[peer-reviewed paper](https://pmc.ncbi.nlm.nih.gov/articles/PMC11208135/).
It also identified the constraint of one company and two divisions.
The [earlier NBER working paper, p. 5](https://www.nber.org/system/files/working_papers/w30292/revisions/w30292.rev0.pdf#page=5)
reported roughly 8% more lines of code among IT engineers. The published
analysis found no material effect using its equivalence test. Lines of
code are a separate outcome from performance reviews, and the two versions
are not independent replications. The report could have specified that
the code measure covered engineers.

The admission heuristic labeled none of the records as primary, even
though the Nature article was present. A journal domain alone cannot
establish study design or whether the document reports original results.
One PDF also arrived with an unrelated document title. Follow the
[paper record](https://www.nber.org/papers/w30292) and check the version
before relying on a title returned by a search service.

## Interpret the results

Check `evaluation.evidence_assessment` and `evaluation.claim_verification`
separately. A completed report can pass the deterministic checks even if
either stage is unavailable. Citation integrity measures whether references
resolve to admitted sources. To review factual accuracy, compare each finding
with its cited excerpt, including the direction of change, units, sample and
scope. Check whether each study measured the same outcome before drawing
conclusions about other projects.

The costs in these historical traces sum reported OpenRouter amounts.
They exclude Tavily and lack per-call price coverage. Starting with run
metrics v1.1, the adapter counts model invocations and calls with prices.
A missing price makes the run cost unknown. Use the
[evaluation baseline gate](../backend/README.md#evaluation-baseline-gate)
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

The hybrid-work audit also surfaced publisher links. In graph v10 the
checker recognizes [the Nature article](https://www.nature.com/articles/s41586-024-07500-2)
and its PDF as the same work as [its DOI](https://doi.org/10.1038/s41586-024-07500-2).
The [NBER working paper](https://www.nber.org/papers/w30292), its numbered
PDF revisions and [its DOI](https://doi.org/10.3386/w30292) form another
group. Identifying that both groups describe the same experiment still
requires reading the papers.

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
