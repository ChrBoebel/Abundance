# ADR 0005: Joint multi-agent DeepSearch

- Accepted for implementation. The [v6 verifier passed its component tests](../verification.md).
  Full workflow acceptance is separate. Verification uses the selected v6 setting.
- Date: 2026-12-24

## Context

The product has one free entry, Suche, and one paid entry, DeepSearch.
DeepSearch must use the catalog, the passage corpus and the web in every run
without asking the user to choose sources.

Graph v13 makes one fixed pass. In the latest hybrid run on the Trip.com
question it admitted nine records, used few of them and bound 0 of 5 verdicts.
Copies of one study took several places. The evidence assessment and the claim
verification cost money but could not change the report. Earlier quick runs took
55 to 119 seconds and cost USD 0.0035 to 0.034 without Tavily.

The 45,756 abstracts are not released for external use. The 16 editorial notes
are. Catalog metadata is CC0 and contains no abstracts.

## Decision

### Flow

| Stage event | Graph nodes | Work |
| --- | --- | --- |
| `inquiry` | `scope_inquiry` | Validate the command |
| `planning` | `create_plan` | Facets, each with one query per track, including counterevidence |
| `evidence` | `search_track` per facet and track, `select_works` | Three agents search in parallel, then copies are merged and originals opened |
| `review` | `read_work` per work, `find_gaps` | Extract findings with bound quotes, then name missing evidence |
| `evidence`, `review` | same nodes, `round: 2` | At most one follow-up round, only for named gaps |
| `review` | `read_again` | When needed, focus a second reading of one original on the remaining questions |
| `synthesis` | `compose_claims` | Atomic claims from findings only |
| `verification` | `verify_claims` | Check each pair. Narrow or drop unsupported claims once, then recheck |
| `report` | `write_report`, `publish_report` | Summary from supported claims only |

The gap review triggers further searches. Claim verification never does.

### Tracks

- **Catalog** returns leads only.
- **Passages** returns text from released notes and leads from every other document.
- **Web** returns public text and opens leads from the two local tracks.

A lead has no field for text. Unreleased passages therefore cannot reach a
model, Tavily or an event through the type system. The release rule is an
allowlist on the document license (`original-note`), and unknown licenses stay
local. No setting can relax it. Titles, authors, years, DOIs and URLs may leave
the machine.

Every run dispatches all three tracks. A missing index or a failed provider
gives that track the status `unavailable`. The run continues with the others and
the report names the missing track.

An editorial note is a paraphrase. The graph therefore also asks the web agent to
open the linked original. If that works, the original replaces the note.

The [first three trials](../joint-eval.md) exposed two gaps. Some passages came
from an abstract even when there was a full article. Other results repeated a
study through a news story. An abstract or short excerpt now keeps the lead
eligible for a full-text lookup. The web agent prefers a longer original for
the same work and looks across the questions of the current run when selecting
passages. Partial text carries a warning. URL patterns and length are heuristics.

Before reading, the low-cost model screens titles for relevance, dividing them
into studies and accounts of research. A title can be omitted from both lists.
Where studies are available, reports receive at most a third of the reading
slots, rounded down with a minimum of one. If screening fails or would leave
the first round empty, the search ranking is used. A report alone can support
only a low-confidence finding. Multiple accounts of a study do not establish
independence.

### Contracts

```python
class Origin(str, Enum):            # domain.py
    CATALOG = "catalog"; PASSAGES = "passages"; WEB = "web"

class ResearchUnit(BaseModel):      # existing fields stay
    origin: Origin                  # track that executes this unit
    facet_id: str
    round: int                      # 1 or 2
    intent: str                     # facet in the language of the inquiry

class Lead(BaseModel):              # extra="forbid", deliberately no text
    key: str                        # "doi:…", "arxiv:…" or "openalex:W…"
    title: str
    authors: list[str]              # at most 8
    year: int | None
    doi: str | None
    urls: list[str]                 # at most 3, best open version first
    origins: list[Origin]           # first finder first
    unit_id: str
    question: str                   # facet used to select text after opening

class TrackResult(BaseModel):
    evidence: list[EvidenceRecord] = []
    leads: list[Lead] = []

class EvidenceRecord(BaseModel):    # existing fields stay
    origins: list[Origin]           # first finder first, never empty
    work_key: str                   # same key for all copies of one work

class ClaimVerdict(str, Enum):
    # supports, contradicts, insufficient, unverifiable, not_checked

class Claim(BaseModel):             # existing fields stay
    quotes: dict[str, str]          # evidence_id -> verbatim quote, private
    verdict: ClaimVerdict | None    # None only in reports before this ADR

class Finding(BaseModel):           # id, evidence_id, statement, quote, relation
class WorkReading(BaseModel):       # assessment: EvidenceAssessment, findings
```

```python
class RetrievalAgent(Protocol):     # application/contracts.py
    name: str
    origin: Origin
    async def search(self, unit: ResearchUnit, *, max_results: int) -> TrackResult: ...

class LeadOpener(Protocol):
    async def open(
        self, leads: Sequence[Lead], *, max_fallbacks: int = 0
    ) -> Mapping[str, EvidenceRecord]: ...
    # max_fallbacks bounds the paid title searches for leads without usable text.
    # Key is Lead.key. Omit leads that could not be opened or whose title
    # does not match. Raise ResearchFailure only if the whole call failed.
```

`ClaimVerificationModel.verify_claims` keeps its signature and
`PartialClaimVerifications`. `application/works.py` provides
`work_key(*, doi, url, title, year) -> str`, `normalize_doi`, `title_key` for
title comparison and `WorkIndex` for merging copies.

The shared model client keeps the parameters of today's `_complete`:

```python
class OpenRouterClient:             # adapters/openrouter_client.py
    async def complete(self, output_type, *, model_alias, max_tokens, system,
                       payload, usage_key, reasoning=None): ...
    def peek_usage(self, usage_key: str) -> ModelUsage: ...
    def drain_usage(self, usage_key: str) -> ModelUsage: ...
```

### Events and public report

- `evidence.search.started`: `unit_id, origin, round, query, relation`
- `evidence.search.completed`: `unit_id, origin, round, hit_count, lead_count`
- `evidence.search.failed`: `unit_id, origin, round` and the public error fields
- `evidence.opening.completed`: `round, lead_count, opened_count`
- `evidence.discovered`: existing source fields, `origins` and an optional `notice`
- `evidence.excluded`: `round` and `works`. A previously announced work
  carries `evidence_id` so clients can remove it from the live source list.
- `review.completed` always contains `round` and `follow_up_count`. A successful
  review adds `gap_review_failed: false` and `gap_count`, including a real zero.
  A failed one adds only `gap_review_failed: true`. A skipped review has neither
  field. Older recordings can have a count without a status.
- `synthesis.started` counts findings by subquestion and type in `coverage`.
  The internal measurement also retains counts of dropped, withheld, weakened
  and unassigned findings. When `evidence.reread` runs, `second_reading`
  counts open points, additions, replacements and failure. On a failed call
  there are no addition or replacement counts. The public recording omits
  this diagnostic data.
- `claim.verification.started`, `claim.verification.completed`: as before. Both are
  absent while verification is off
- `report.writing.started`: `confirmed_claim_count`
- `report.completed`: existing fields and `report.tracks`

`report.tracks` contains one row per origin. Each row gives the status
(`ok`, `empty` or `unavailable`), query and hit counts, and four counts of works.
A single work can contribute to multiple tracks.

- `opened_count` counts the works from this track selected for reading.
- `read_count` counts those for which the reader returned an assessment.
  A failed read consumes a slot and contributes only to `opened_count`.
- `cited_count` includes every work linked to a published claim or objection.
- `used_count` counts works in confirmed claims and their confirmed objections.
  Without verification this count is zero even when several works are cited.

`report.evidence[]` carries `origins`, `read`, `cited` and `used`. The reader can identify
a secondary account of an existing study with `secondary`. Such an account
does not add an independent primary source. `report.claims[]` gains
`verdict` and never contains `quotes`. Private `claim_checks` keep their four
keys. Clients must accept records without the new fields.

Operation names include `plan.create`, `evidence.search`, `evidence.open`, `works.screen`,
`evidence.read`, `evidence.gaps`, `claims.compose`, `claims.units`, `claim.verify`,
`claims.repair`, `report.write`. Older runs contain `evidence.assess` and
`report.synthesize`.

Run metrics gain `web_usage` with search and extract calls, title searches, failed
calls and the credits Tavily reported. `unreported_calls` above zero means that the
credit sum is incomplete. Web cost never appears as model cost.

### Limits

| Limit per run | quick | balanced | thorough |
| --- | ---: | ---: | ---: |
| Facets in round 1, three tracks each | 3 | 4 | 6 |
| Gaps followed up in round 2, three tracks each | 2 | 4 | 6 |
| Web searches in both rounds | 5 | 8 | 12 |
| Leads opened | 4 | 8 | 14 |
| Title searches for leads without usable text, both rounds | 2 | 4 | 6 |
| Works selected for reading | 8 | 14 | 24 |
| Claims | 5 | 8 | 12 |
| Verified pairs, including rechecks | 8 | 16 | 26 |
| Logical model calls, including title screening and unit correction | 32 | 54 | 84 |
| Soft stop on measured cost (USD) | 0.05 | 0.15 | 0.40 |
| Soft stop on elapsed time (s) | 150 | 240 | 420 |

Call and token limits are hard. After a soft stop the run skips the follow-up
round and the repair, but still verifies and publishes. A run whose provider
omits prices relies on the hard limits.

Transport retries are additional calls. The shared client switches off the retries
of the provider SDK, which run for a period of time instead of a number of attempts,
and counts its own. One logical call sends at most `provider_max_retries` + 1
requests, and every request appears in the usage. Only refused requests are
repeated (429, 5xx, no connection). A timed-out request may still be charged, so it
is never repeated by the client.

Separate gates bound local searches (2), web requests (4) and model calls (6),
so a slow provider cannot block the local tracks. Reading always uses the default
flash model. The chosen model plans, finds gaps, composes, repairs and writes.

On DeepSeek V4 the client requests no reasoning for title screening, reading
and gap review, with output limits of 1,000, 2,000 and 1,800 tokens respectively.
The limits include any hidden reasoning. A truncated result counts as a failed
call. The change follows the [reading failures in the second pilot](../joint-eval.md).

### Answering the whole question

The reader tags first-hand results, subgroup results and study limitations by
subquestion. The editor gets the original finding in preference to a secondary
account of the same result. A secondary article with a matching title cannot
close the search for the original. Author suffixes on repository titles and
substantially overlapping texts provide extra evidence of duplicate works.
The same experiment reported in different words can still count twice.

If a draft misses an answer that the reader found, the graph can carry over
at most two of the reader's sentences, within the claim budget. Each sentence
still goes through verification. An empty draft remains empty. A limitation of
the main study can explain the scope of an answer even without a counterexample.
It does not count as a finding from another study.

One pre-verification pass can correct inconsistent units or remove numbers
from outside the cited passage. A shortened claim must retain its supported
figures. Unresolved unit conflicts block confirmation. A wording check can
remove unsupported qualifiers and flag claims of zero effect based on
equivalence tests. It uses a limited German and English vocabulary.
An independent [question-by-question audit](../joint-eval.md) is still useful.

### A second reading in graph v15

The [development trials](../joint-eval.md) found missing group values even
when the reader had received the original article. Graph v15 can focus
on a different set of passages after gathering findings. The reader can
return a more precise finding about the same group or answer a missing
question. Replacements still require verbatim evidence. A failed second
reading preserves the first.

This is one optional model call within the existing reading limit. When
a gap is visible at the end of the first round, one fewer new work may
enter the second round. The graph reuses a public web text held in memory
for this run only. Each selection is at most 12,000 characters, so the
combined excerpt retained for that work can reach roughly 24,000.
The step cannot recover a figure omitted from the downloaded text.

### Publication status in graph v16

Catalog, passage and web candidates share a [versioned notice register](../notices.md).
The graph checks work identities before spending a reading slot and again
after opening original sources. A confirmed withdrawal excludes all matched
copies. If the identifier appears only in round two, the graph also removes
findings from round one. The report keeps `excluded` separate from `evidence`.
Optional `notices` fields record availability and snapshot date. The run
manifest names the digest of the register. A missing file leaves search
available with an explicit warning. This keeps old reports and data indexes
readable across releases.

### Completing the answer in graph v17

The [first paired run](../paired-eval.md#first-paired-results) exposed four
different failures after retrieval. The workflow retains its existing call
budget and handles them at the following boundaries.

- Set the language of the inquiry once and pass it to the model roles.
  The language check recognizes German and English. Unclear inputs leave
  the choice with the model.
- The reader labels expectations separately from measurements. Predictions
  cannot satisfy a request for measured outcomes or act as counterevidence.
  A missing observed result can trigger the second reading.
- Compose in one request. For DeepSeek V4 the composer requests no
  reasoning and caps the response at 5,000 tokens. If structured output
  is invalid, retain already bound reader findings, flag the failure in
  open questions and send the resulting claims through the usual checks.
  Provider failures still fail the run.
- Compare group rates with reported absolute and relative changes. Reuse
  the single correction step for unit or language problems. If a number
  coincides with a difference by chance, this heuristic can reject a valid
  formulation. Predictions also depend on how the reader labels them.

The [verification gate](../verification.md) tests claim judgments.
It does not measure whether the composer covered the entire question.

### Short claims and duplicate copies in graph v18

The [next paired run](../paired-eval.md#replay-after-changing-the-composer)
lost one plan at the output limit. Another run counted several copies of
a critique. For this iteration the overall request budgets and the
verifier stay fixed.

- With DeepSeek V4 the planner requests no reasoning and retains the
  3,000-token cap. If the plan is invalid, stop before paid searches.
- The composer puts one effect in each claim. It can set aside background
  details. Conditions, subgroup definitions and missing statistical
  significance must stay with the result. Uncertainty intervals and
  imprecision belong in the claim or the visible uncertainty notes.
  The verifier checks the claim. It does not independently check the notes.
- Before verification, remove a redundant change only if the arithmetic
  follows from the reported group values and the extra wording passes
  the [narrow checks](../../backend/src/abundance_research/application/quantities.py).
  Intervals and qualifiers block the removal. These checks cannot restore
  a qualification already omitted by a model.
- A file that prints another candidate's specific title in its opening
  can be a copy. Prefer the original text to an index entry. Check work
  identity again when assigning evidence so copies cannot corroborate or
  contradict one another. Generic titles, scans and commentary can still
  be hard to distinguish.

### Catalog and author labels in graph v19

An author's publication list and a catalog record can add different
metadata around the same title. Normalize a matching site owner's byline
or a catalog-specific record label before grouping works. Require the site
name or the owner's name to match the host. Compare the entire remaining
title. The same identity rule applies to selection, evidence and exclusions.
The [metadata replay](../paired-eval.md#checking-for-copies-without-another-paid-run)
documents the effect on previously selected sources. Truncated titles
and ambiguous labels can still leave duplicates.

### Interpreting equivalence tests in graph v20

Both [hybrid-work answers in the third comparison](../paired-eval.md#third-comparison-with-shorter-claims)
described the performance effect as zero. The [study](https://pmc.ncbi.nlm.nih.gov/articles/PMC11208135/)
tested equivalence within a margin. A successful test still allows a
difference inside that range. [Equivalence and noninferiority](https://pmc.ncbi.nlm.nih.gov/articles/PMC9106130/)
answer different questions.

The report contract can attach `caveat: "equivalence_test"` to a claim
that denies an effect. The claim must name an equivalence test or cite
a single sentence attributing a null result to one. Other paragraphs in
the paper cannot trigger the note. The check skips qualified statements
that give a bound, statements about statistical significance and references
to noninferiority. A single sentence describing two outcomes can still
associate the test with the wrong result.

The marker is optional and comes from code. It gives neither a test outcome
nor a numerical bound. The report shows a short explanation with the claim
and keeps the longer version in `uncertainty_notes`. A summary using a
confirmed claim of this kind includes the explanation once. Neither the
verified statement nor its verdict changes. No extra model call is made.

### Source changes in the fallback summary in graph v21

The [Atlas run](../joint-eval.md#one-live-run-on-the-full-atlas) put a
finding from a call center immediately after a result from a different
experiment. Both claims had support, yet readers could easily take them
for results of the same experiment.

The writer receives confirmed claims without source titles. When it fails,
or all its proposed sentences fail validation, the graph now builds the
summary where the admitted sources are available. If the set of cited
works changes, each paragraph names its sources, including when a previous
source reappears. The fallback retains the checked statements in order and
adds the equivalence explanation once. An unclear title gets a placeholder.
Two sources can still describe the same experiment.

The [tests](../../backend/tests/test_report_contract.py) cover copies, repeated
titles and multi-source claims. A [graph test](../../backend/tests/test_engine.py)
exercises both paths. This change adds no model call. It leaves accepted
model prose and previously stored reports unchanged.

### Claim verification

- One pair per call. A failed pair never stops another.
- The verifier sees the claim, the bound quote and its neighboring sentences, at
  most 12 sentences or 1,800 characters.
- The model points to sentences by number. Quotes and IDs come from stored records.
- An unusable answer, a timeout or a server error gets at most one second attempt.
  After a rate limit or an authentication error no new pairs start.

The verifier checks an objection against its own source. A supported objection
retains `counter_evidence[].verdict = supports`. An unreviewed objection stays
visible as `not_checked` and cannot influence the summary. A check that finds
no support removes the objection. `not_checked_claim_count` reports how many claims in
`unverifiable_claim_count` received no answer.

Only `supports` with an exact quote makes a claim a confirmed finding. Other
claims stay visible with their verdict in a separate section and may not support
the summary. A technical failure gives `not_checked`, never `unverifiable`. If
no claim is confirmed, the report says so.

#### Release gate

The application defaults to `ABUNDANCE_CLAIM_VERIFICATION_MODE=on` following
the [v6 component gate](../verification.md). The live comparison CLI still
requires an explicit `--verify-claims` for these extra calls. The former value
`shadow` counts as `off`. While verification is off, every claim is published as
`not_checked` with low confidence, no model writes a summary, and the report
states that nothing was verified.

These thresholds were fixed before the first result of v5. Each applies to three
runs with the production configuration.

| Measure | Threshold |
| --- | ---: |
| Pairs confirmed although their label is not `supports` | 0 |
| Supported pairs recognized | at least 80% |
| Supported pairs recognized, long German claims | at least 75% |
| Pairs answered | at least 95%, no run or group below 90% |
| Answers bound to a quote before any downgrade | at least 90% |
| Exact verdicts, unanswered counts as wrong | at least 85% |
| Pairs with a second attempt | at most 25% |

Version 5 failed on 26 cases. Neither variant confirmed a wrong claim (0 of 48).

| Variant of v5 | Exact verdicts | Supported recognized | Answered | Bound |
| --- | ---: | ---: | ---: | ---: |
| No reasoning, then low | 52 of 78 | 28 of 30 | 76 of 78 | 66 of 83 |
| Low reasoning only | 54 of 78 | 26 of 30 | 74 of 78 | 61 of 62 |

Most errors had one cause. The model reported `contradicts` where the source merely
left the claim open (18 of 24 and 16 of 24 `insufficient` pairs).

Version 6 therefore no longer asks for a verdict. The model names the sentences, the
subject, the period, the kind of conflict and the open part. Code derives the verdict.
A contradiction needs a named incompatible fact about the same subject. Inconsistent
answers end as `insufficient`.

Version 6 reacts to errors in the 26 known cases. It also had to pass every
threshold on 48 new cases. Two separate AI sessions wrote and blindly relabeled
the cases. The author saw neither the prompt nor earlier results. The chosen
variant passed this one-time test with [129 of 144 exact verdicts](../verification.md).
Only 27 of 48 positive judgments selected the premarked text fragment. The full
workflow still requires inspection against the original sources.

## Acceptance

Measured on the Trip.com question, quick mode, default model, three runs:

1. At least 90% of the pairs have a verdict in every run.
2. Every confirmed claim has a verbatim quote. A person compares each with its original.
3. At least three confirmed claims come from at least three different works.
4. No work appears twice, and at least half of the works read are used.
5. All three tracks report a status. At least one original was opened from a lead.
6. Median time is at most 150 s and model cost at most USD 0.05 per run.
7. A canary text in an unreleased document appears in no outgoing request or event.

The wider claim that joint search beats web search alone needs a paired
comparison on the reference questions. Until then the product does not state it.

## Consequences

- Assessment and verification now change the result, so their failures are visible.
- The passage track usually supplies leads, because only 16 notes are released.
- Publisher pages may refuse access. Such leads are counted and never cited.
- With verification off, DeepSearch finds and links sources but confirms nothing.
- Turning verification off also hides stored pair details, as before. Stored reports
  stay readable. A record written before graph v14 is part of the test suite.
- Graph version, node names and several operation names change. Checkpoints from
  graph v13 are not resumed.
