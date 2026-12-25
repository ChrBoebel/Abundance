# Can a supported answer still miss the question?

**Yes.** Three live runs of the same German question produced 15 claims.
The verifier accepted all 15. Two runs omitted both requested attrition
rates. The remaining one gave the numbers without percent signs.
A check of the cited passage measures a different thing from coverage
of the user's question.

The [later Atlas run](#one-live-run-on-the-full-atlas) gave both rates.
Its summary moved from one experiment to another without telling the reader.

## What a reader should be able to check

[Bloom, Han and Liang](https://www.nature.com/articles/s41586-024-07500-2)
randomized 1,612 Trip.com employees in China in 2021–22. For six months
the treatment group could work from home on Wednesdays and Fridays.
The comparison group worked in the office five days a week.

- **Quits.** The rate went from 7.2% in the office group to 4.8% in the
  hybrid group. The absolute difference was 2.4 percentage points, or one
  third of the control rate in relative terms. The authors report
  *p* = 0.043. [Figure 2 and accompanying results](https://pmc.ncbi.nlm.nih.gov/articles/PMC11208135/#Fig2)
- **Performance.** The authors tested whether differences in performance
  reviews over two years lay within a margin of half a grade in either
  direction. The results support equivalence within that margin.
  Smaller differences remain possible. [Equivalence tests in the Methods](https://www.nature.com/articles/s41586-024-07500-2)
- **Scope.** The experiment tested an option to work from home on two
  specified days at one technology company. Fully remote work, different
  jobs and onboarding new staff require separate evidence.

## Pilot on 24 December 2026

[Graph v14 at 4ac6b97](https://github.com/ChrBoebel/Abundance/commit/4ac6b97)
ran in quick mode with DeepSeek V4.1 Flash 1214 for research and
[DeepSeek V4 Flash 0731 with verifier v6](verification.md) for individual
checks. Each run searched the same 603,095 publications, 45,756 abstracts,
16 editorial notes and the live web. Each had two rounds. The next run
used a fresh process. Model outputs and web results can vary.

| Run | Leads opened | Assessed / selected | Cited | Used for support | Checked pairs | Seconds | Model USD | Tavily credits |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 | 8/8 | 2 | 2 | 5/5 | 127.734 | 0.003232 | 14 |
| 2 | 4 | 6/8 | 3 | 3 | 5/5 | 147.347 | 0.004417 | 12 |
| 3 | 3 | 8/8 | 5 | 4 | 5/5 | 130.878 | 0.005044 | 13 |

Two reading calls failed in run 2. They count against the budget and
remain in the denominator of eight selected documents. The
[aggregate results](quality/hybrid-work-v14.json) separate successful
assessments, citations and support.

A citation can also occur in an unchecked objection. A source contributes
to support only when it is used for a confirmed finding. A commentary and
the paper it discusses are separate documents. Counting both would
overstate the number of independent studies.

The median was **130.878 s**. Total reported model cost was **USD 0.012693**,
including OpenRouter embeddings. Tavily reported **39 credits** separately.
The totals cover these three runs only. [Acceptance criteria](adr/0005-joint-multi-agent-deepsearch.md#acceptance)
were set before this series. The first run fell short of both the number
of supporting works and the fraction used. The second fell short of the
fraction. The third met the automated checks for a single report.
**The series failed acceptance.**

All three commands also returned a failing exit status for an independent
retrieval diagnostic. Both embedding indexes were active, yet no cited
source was an editorial note. The extra `--require-vectors` assertion asks
for a citation to one. Local abstract matches supplied leads to originals.
A citation to an original can therefore coexist with a failed note check.

## Reading the sources behind each run

This is a source comparison by an AI assistant. Independent review by
a person remains outstanding. The public exports omit private text windows,
so these checks use the linked publications and the generated statements.

### Run 1 · A subgroup needs its cutoff

The first run correctly reported the relative reduction. It repeated the
broad inference about long commutes from the
[abstract](https://pubmed.ncbi.nlm.nih.gov/38867040/).
The [full results](https://www.nature.com/articles/s41586-024-07500-2)
distinguish two definitions. For round trips over **90 minutes**,
*p* = 0.062. For trips over **two hours**, *p* = 0.021. Only the latter
passes a 5% threshold. A claim of significance needs the cutoff.

The run also used a [commercial summary](https://www.nextiva.com/blog/what-is-the-hybrid-work-model.html)
for two other experiments. The result of one office day a month is
7.6% more calls per hour in the [Hoover version](https://www.hoover.org/research/value-one-office-day-month)
and 7.8% in the [NBER abstract](https://www.nber.org/papers/w35331).
Both refer to a trial with 248 customer service workers. The other
[experiment](https://www.kcl.ac.uk/news/new-study-finds-working-from-home-can-damage-mens-careers-more-than-womens)
elicited ratings of hypothetical job candidates. Neither measures the
Trip.com quit rate.

### Run 2 · Two correct numbers without their unit

This was the only run to return both levels. It reported 7.20 and 4.80
alongside a relative decrease of 33%. The original numbers are percentages.
It also used a [Stanford news story](https://news.stanford.edu/stories/2024/06/hybrid-work-is-a-win-win-win-for-companies-workers)
about participation in the same trial and a [qualitative synthesis](https://zenodo.org/records/21615051)
for broader limits. They provide context. Neither replicates the experiment.

### Run 3 · Why the source count can mislead

A [Nature commentary](https://www.nature.com/articles/d41586-024-01713-1),
the [paper's abstract](https://pubmed.ncbi.nlm.nih.gov/38867040/) and
a [secondary account](https://www.future-proof.app/research-remote-hybrid-work/)
all describe the same experiment. The research question asks for both
rates. The five statements only give the relative change. A separate
[study at an Indian technology firm](https://doi.org/10.1086/721803)
reported an 8–19% decline in productivity during the pandemic shift to
working from home. Its comparison is before versus during the shift.
It cannot isolate the effect of offering two days at home.

## Repeating the test after each change

The follow-up pilots used the same question, models, index sizes and budgets
for selecting sources. Each one started with a fresh process. The prompts
and reading policy changed between pilots, and live web results can vary.
These are development observations on one question. The figures include
every run, even those that did poorly.

| Three runs per pilot | Assessed / selected | Failed reads | Median time | Model USD, total | Tavily credits |
| --- | ---: | ---: | ---: | ---: | ---: |
| [First pilot](quality/hybrid-work-v14.json) | 22/24 | 2 | 130.878 s | 0.012693 | 39 |
| [B. Title screening and fuller originals](quality/hybrid-work-screening.json) | 10/18 | 8 | 129.346 s | 0.012573 | 28 |
| [C. Shorter reading outputs and unit checks](quality/hybrid-work-reader.json) | 24/24 | 0 | 98.448 s | 0.009034 | 33 |
| [D. Findings by question](quality/hybrid-work-coverage.json) | 23/23 | 0 | 89.186 s | 0.009563 | 34 |
| [E. Prefer the original over a matching headline](quality/hybrid-work-originals.json) | 23/23 | 0 | 69.950 s | 0.008103 | 33 |

### B. A better source can still yield a worse answer

The first change kept searching for the full article after finding an
abstract. It also screened titles before reading them. The third run
recorded three truncated reading responses at the 4,000-token output
limit. Earlier runs recorded failures without the provider finish reason.
The [source](https://pmc.ncbi.nlm.nih.gov/articles/PMC11208135/#Fig2)
itself describes the drop as 2.4% alongside the two rates. One report
repeated this wording. Subtracting the rates gives **2.4 percentage
points**. Dividing that difference by the starting rate gives **33.3%**.

### C. Complete reading still leaves gaps

The next change requested no reasoning for reading, title screening and
gap review. It also introduced a check for unit conflicts. All 24 reads
returned an assessment. The verifier accepted 15 of 15 statements. In
this series, too, no answer gave both requested rates with their units.

1. The first run used 8.59% and 5.33%. The figures are accurate for
   [non-managers](https://www.nature.com/articles/s41586-024-07500-2).
   They do not answer the question about the whole sample.
2. The second run described what was missing in a secondary report, even
   though the search had also retrieved the original.
3. The third run gave 7.20 and 4.80 without units. A relative drop of
   one third later in the same sentence did not supply the missing units.

None of the six reports from B and C included an explicit objection. Several
mentioned the [Indian IT study](https://doi.org/10.1086/721803) as a
separate observation. An experiment with optional hybrid work and a
pandemic switch to full-time remote work address different questions.
The difference matters when applying the results elsewhere.
Both pilots failed acceptance.

### D. Source identity changes the interpretation

The reader now assigned findings to subquestions, distinguishing overall
results from subgroups. The editor could use two of those findings to fill
missing answers. The verifier supported 14 of 15 statements. Two reports
included both requested rates. A closer check still found problems.

1. The first run passed the automated report checks. It treated the working
   paper and journal version of a call-center experiment as separate works.
   The treatment also got described as entirely remote. Participants worked
   at home **four days a week** and spent the fifth in the office, as the
   [NBER account](https://www.nber.org/digest/sep13/evidence-chinese-experiment-working-home)
   and [published paper](https://doi.org/10.1093/qje/qju032) explain.
2. The second run selected a page with the title of the main study and
   missed the original article. It left out both rates.
3. The third run gave both rates in a statement with extra details. The
   verifier marked the support insufficient. A change in output per hour
   at another company also appeared as an objection to a result on formal
   performance reviews. These outcomes can move independently.

These are development failures. Counting matched citations alone would
have missed the first one.

### E. An original article still leaves room for mistakes

The next version kept the original lookup open when a second website used
the same headline. It tightened duplicate and objection checks. All three
runs read the Nature article itself, once at the publisher and twice at
PubMed Central. Each cited just two sources for supported claims. None
identified a qualifying objection. All three missed the acceptance target.

- The first report gave only a relative drop, in a statement the verifier
  did not check. The second gave **4.80% versus 7.20%** with the correct
  group labels. The last gave 7.20 and 4.80 and stated that no unit was
  available. [Figure 2](https://pmc.ncbi.nlm.nih.gov/articles/PMC11208135/#Fig2)
  supplies that context.
- Two reports repeated the broad claim about long commutes. The
  [two cutoffs discussed above](#run-1--a-subgroup-needs-its-cutoff)
  matter when interpreting it.
- The verifier supported 14 statements out of 15, with one unchecked.
  Correctly identifying the article did not establish that the answer
  covered the comparison, units and scope the reader requested.

The next test needs to distinguish an omission during reading from an
omission when drafting the answer. This is also why a different subject
is necessary before drawing any conclusion about general performance.

## One live run on the full Atlas

On 25 December 2026, [graph v20](https://github.com/ChrBoebel/Abundance/tree/04092b1/backend)
answered the same German question with **7.2% in the office group and
4.8% in the hybrid group**. Both match [Figure 2 of the original study](https://pmc.ncbi.nlm.nih.gov/articles/PMC11208135/#Fig2).
The performance claim carried the equivalence warning. It omitted the
study's actual margin of half a grade in either direction.

The [single-run counts](quality/atlas-hybrid-work-v20.json) cover one
private request in quick mode. The test used the [prepared indexes](atlas-private.md)
for 6,808,154 papers, 521,736 abstracts and 16 notes. It called the live
providers through the FastAPI application using the [comparison harness](../backend/evals/live_comparison.py)
with verification enabled and transport retries disabled. The run took
**53.683 s** after warm-up, excluding browser and proxy time. OpenRouter usage
totaled **USD 0.003542**, including ten embedding calls. Tavily reported
**11 credits** for five searches and one extraction.

| Search path | Queries | Hits | Documents read | Used for support |
| --- | ---: | ---: | ---: | ---: |
| Catalog | 5 | 17 | 1 | 1 |
| Passages | 5 | 20 | 2 | 1 |
| Web | 5 | 19 | 6 | 3 |

The same document can appear in several rows. All three paths found the
main paper. One lookup from a local lead opened an original. Both passage
encoders were active. The separate `--require-vectors` check failed because
the report cited no editorial note.

**The run failed two quality checks.** The verifier judged all five pairs,
supporting four and finding insufficient evidence for one. The report
included no qualifying counterevidence. Only three of seven documents read
supported a claim, below the required half. One run cannot establish the
three-run median or replace independent human review.

The source comparison exposed a second problem. Immediately after the
Trip.com result, the summary described a change in weekly call volume
after employees chose where to work. That finding comes from an
[earlier call-center experiment, page 15](https://www.nber.org/system/files/working_papers/w18871/w18871.pdf#page=15).
The fallback summary placed the two supported claims side by side,
leaving the switch of experiments implicit. Also, the
[working paper](https://www.nber.org/papers/w30292) and the
[journal article](https://pmc.ncbi.nlm.nih.gov/articles/PMC11208135/)
describe the same 1,612-person hybrid trial. The three cited documents
therefore cover two experiments.

### Replaying the summary without new model calls

[Graph v21](adr/0005-joint-multi-agent-deepsearch.md#source-changes-in-the-fallback-summary-in-graph-v21)
now names the sources in each paragraph when a fallback summary switches
between works. In the Atlas example the four paragraphs point to the
journal article, the call-center study, the journal article again and
the working paper. The warning about interpreting the equivalence test
still appears once.

We forced an empty summary for the [31 earlier completed reports](paired-eval.md#checking-for-copies-without-another-paid-run)
and this one. The replay used saved titles, URLs, claims and verdicts,
with placeholders for private passages. It left all 148 supported
statements in order. Across 29 reports with changing sources it labeled
138 paragraphs. The other three summaries matched the previous fallback
exactly. All 14 warnings identifiable from the statements remained.

These are forced fallback tests. Only three of the 32 stored summaries
matched the earlier fallback exactly. The replay cannot measure how often
the text generator will supply a usable summary or distinguish experiments
in its own prose.

### What the privacy test covers

The series exports omit the source text and prompts. They cannot establish
whether a private text ever left the system. The separate
[canary test](../backend/tests/test_joint_canary.py) puts unique markers in
an unreleased document and checks model and search requests, events and
logs on the normal path and six failure paths. The test replaces the
provider transports. It makes no claim about external provider behavior.

## What this comparison establishes

This comparison tests one question through successive changes. It exposed omitted
units, gaps in question coverage and multiple accounts of one study.
The [paired comparison](paired-eval.md#first-paired-results) adds a web-only
control, two more questions and the cost of each attempt.
