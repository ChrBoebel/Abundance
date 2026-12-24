# Deep Research orchestration

The private research engine runs a fixed LangGraph workflow. Four model roles
share one [OpenRouter adapter](../backend/src/abundance_research/bootstrap.py).
Planning, evidence assessment and synthesis use the selected model. Claim
verification has its own model alias. Application code schedules every call,
including parallel searches and up to two concurrent verification batches.

```mermaid
flowchart TD
    A[scope_inquiry] --> B[create_plan]
    B -->|Research questions| C[collect_evidence]
    B -->|Distinct counter-questions if available| D[collect_evidence]
    C --> E[review_evidence]
    D --> E
    E -->|No admissible sources| X[run.failed]
    E -->|Admitted sources| F["assess_evidence (shadow)"]
    F --> G["synthesize_report (bind citations and render)"]
    G --> H["verify_claims (shadow)"]
    H --> I["publish_report (evaluate)"]
    I -->|Graph finishes successfully| J[Report, metrics, run.completed]
```

## What the code decides

1. **Allocate the search budget.** In Quick mode, three ordinary questions
   and one distinct counter-question become two ordinary searches and one
   counter-search. [`authorize_plan`](../backend/src/abundance_research/application/policy.py)
   normalizes and deduplicates questions first. A counter-search expresses
   intent. It can return supporting evidence or nothing at all.
   The planner writes study queries in the publication language when known.
   The [Tavily adapter](../backend/src/abundance_research/adapters/tavily.py)
   gives a [soft preference](https://docs.tavily.com/documentation/api-reference/endpoint/search)
   to scholarly repositories and journals on ordinary searches. Other sites
   remain eligible. The counter-search runs without that preference. Academic
   hosting alone establishes neither primary status nor peer review.
2. **Admit evidence.** [`_dispatch_evidence_units`](../backend/src/abundance_research/application/graph.py)
   sends one task per question. A run-local semaphore limits active searches.
   Adapters share each question's admission budget. Since `research-graph-v12`
   their hits alternate, so [local passages](rag.md) and web results both get
   places. A local source is also searched with the original question. If too many hits qualify,
   [`admit_evidence`](../backend/src/abundance_research/application/policy.py)
   takes one eligible hit per question in dispatch order before the next rank.
   This gives slow searches a turn at the cost of waiting for all tasks.
3. **Bind the draft.** The [synthesis prompt](../backend/src/abundance_research/adapters/models.py)
   asks for one outcome per claim and comparisons in the summary. The
   [report contract](../backend/src/abundance_research/application/report_contract.py)
   drops unknown citation IDs, moves uncited objections to limitations and
   caps confidence using source quality and diversity. Markdown comes from
   those bound fields. A valid citation can still misrepresent its source.
   In the absence of a high-credibility primary record, high confidence
   needs a pair of usable citations with different hosts and excerpts.
   Versions of the same recognized arXiv work, matching DOI links and
   normalized identical titles of six words or more cannot form that pair.
   The checker also recognizes modern Nature article and PDF paths and
   NBER working paper pages, PDFs and numbered revisions as aliases of their
   respective DOIs. All links remain inspectable. A working paper and the
   journal article on the same experiment may still have different identifiers
   and titles. Counting distinct publications cannot establish independent
   replications.
4. **Measure semantic support.** The [assessor](../backend/src/abundance_research/application/evidence_assessment.py)
   examines admitted excerpts. The [verifier](../backend/src/abundance_research/application/claim_verification.py)
   checks existing claim–citation pairs. Both bind results to IDs and text
   fingerprints. For a long source, the verifier receives one contiguous
   passage ranked by shared terms and measurements. This can miss relevant
   context elsewhere. Support and contradiction require a verbatim quote
   from the passage shown for that pair.
   The v4 verification prompt sends pair markers and numbered evidence
   sentences. Code resolves each returned span to at most three consecutive
   sentences of the same pair. Unknown and duplicate markers are rejected.
   Graph v13 allows 2,400 output tokens for two pairs by default. See the
   [live results](live.md#combining-web-evidence-and-study-notes) for the
   remaining limits of that budget.
   These optional stages add latency and cost. The verdicts appear in
   diagnostics and leave the synthesized report unchanged. A complete pass
   can still find contradictions.

The [measurement checks](../backend/src/abundance_research/application/measurements.py)
flag a switch between percent and percentage points for the same number,
the same relative change applied to duration and speed, or a claim of zero
effect paired with a report of statistical non-significance. The time check
requires an unambiguous single percentage in each text. It leaves mixed
measures, negations and uncertainty ranges alone. The report asks readers to
check original units when no usable source is marked primary. Any measurement
warning caps claim confidence at medium, even on a primary document. The verifier applies
these checks to its bound quote and changes `supports` to `insufficient`
when it finds a discrepancy.
These English and German wording checks can miss paraphrases, conflate
different outcomes or overlook an error repeated by a secondary source.

## Inspect individual citations

Open **Rechercheprotokoll → Prüfung je Quelle** in an authenticated workspace.
For each claim, follow the link to the original source and check what the
study measured. A verdict describes the excerpt provided to the verifier.
An exact match establishes that the quoted text occurs in that excerpt.
It cannot establish that the surrounding context supports the conclusion.

Starting with `research-graph-v11`, the private `claim_checks` array reuses
the bound verification results. No additional model call is made.

| Private result | Meaning |
| --- | --- |
| `supports` or `contradicts` | The verifier identified a matching passage. Both verdicts require an exact quote. |
| `insufficient` | The excerpt offers too little support for the claim as stated. |
| `unverifiable` | The verifier explicitly judged this pair impossible to assess. This counts as checked. |
| A direct citation with no row in the array | No valid judgment was retained for that pair. The reader shows **Ungeprüft**. |
| No `claim_checks` field | The run is older, access or verification is disabled, the check was unavailable or the records disagree. No pair judgments are reconstructed from totals. |

Each row contains only `claim_id`, `evidence_id`, `verdict` and
`has_exact_quote`. The reader compares the unique direct citation pairs
with the report and checks the summary counts. Sources cited only in a
separate objection are outside this denominator. An empty array records
zero valid pair judgments. When sources disagree, a contradiction takes
precedence over support in the claim summary. Both rows remain visible.

## Failure and cancellation

The [streaming engine](../backend/src/abundance_research/application/engine.py)
continues after individual search failures if any evidence survives. Failed
shadow checks report `unavailable`, or `partial` when earlier batches survived.
The source assessor may split one invalid batch per run into two smaller
requests. This adds at most two model calls. It keeps earlier results and
does not split on transport failures. The separate claim verifier retries
invalid batches within its configured schema retry budget and can return
successful verdicts from a concurrent batch even if its sibling failed.
Graph v9 retains the first confirmed batch failure code in report order
for partial results. A sampling limit, a missing ID or an unverifiable
claim alone does not establish a provider failure. The operation itself
can complete with partial coverage. Inspect the summary separately.

When whitespace differs in a proposed quote, the verifier accepts a
single unambiguous span with the same case, words and punctuation in
the passage it received. It saves the verbatim source span and checks
it against the admitted record. It does not repair digits or units.

Planning and synthesis failures stop the run. The engine holds back the report
and success event until the graph finishes pending checkpoint writes. Closing
the stream cancels active graph work and releases the run's concurrency gate.

Run the [offline regression tests](../backend/tests/test_engine.py) from the
repository root with a configured backend virtual environment.

```sh
cd backend
python -m pytest -q tests/test_engine.py tests/test_policy.py tests/test_report_contract.py \
  tests/test_claim_verification.py tests/test_model_adapter.py tests/test_measurements.py
```
