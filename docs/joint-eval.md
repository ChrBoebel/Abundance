# Can a supported answer still miss the question?

**Yes.** Three live runs of the same German question produced 15 claims.
The verifier accepted all 15. Two runs omitted both requested attrition
rates. The remaining one gave the numbers without percent signs.
A check of the cited passage measures a different thing from coverage
of the user's question.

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

## What this comparison establishes

This series tests one question under one configuration. It exposed omitted
units, gaps in question coverage and multiple accounts of one study.
It supplies no estimate of the advantage over web search alone. That needs
a paired evaluation on additional questions.
