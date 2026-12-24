# DeepSearch orchestration

DeepSearch runs a fixed LangGraph workflow. Every run searches the catalog, the
passage corpus and the web in parallel. Users do not choose sources.
[ADR 0005](adr/0005-joint-multi-agent-deepsearch.md) records the decisions, limits
and acceptance criteria.

```mermaid
flowchart TD
    A[scope_inquiry] --> B[create_plan]
    B --> C1[search_track: catalog]
    B --> C2[search_track: passages]
    B --> C3[search_track: web]
    C1 --> D["select_works (merge copies, open originals, screen titles)"]
    C2 --> D
    C3 --> D
    D -->|One task per work| E[read_work]
    D -->|No citable text| X[run.failed]
    E --> F[find_gaps]
    F -->|Named gaps, once| C1
    F --> R["read_again (optional)"]
    R --> G[compose_claims]
    G --> H["verify_claims (check, repair once, recheck)"]
    H --> I[write_report]
    I --> J[publish_report]
```

A follow-up round searches all three tracks again, only for the named gaps.
The separate `read_again` step revisits one original already in memory.
It can look for a missing group value, unit, threshold or limitation.
It uses an available reading slot and makes no web request. If the second
reading fails, the first findings remain available.

## Roles

| Role | Model | Task |
| --- | --- | --- |
| Planner | selected | Split the inquiry into facets, each with one query per track |
| Catalog agent | none | Find works by title and keywords, return leads |
| Passage agent | optional embeddings | Search abstracts and notes by words and meaning |
| Web agent | none | Search the web and open the originals of leads |
| Title screening | fixed low-cost model | Prioritize relevant studies before reading the text |
| Reader | fixed low-cost model | Extract findings from one work by sentence number |
| Critic | selected | Name decisive missing evidence |
| Editor | selected | Write atomic claims from findings, narrow unsupported ones |
| Verifier | separate fixed model | Check one claim against one source |
| Writer | selected | Summarize confirmed claims |

Code decides which queries run, which sources are admitted, what each model sees and
what the report may state.

## What the code decides

1. **Bound the search.** [`ResearchCapabilityPolicy`](../backend/src/abundance_research/application/policy.py)
   deduplicates facets, applies the budget of the mode and keeps one counter-search if
   the plan contains any. A counter-search expresses intent. It can still return
   supporting evidence or nothing.
2. **Keep private text local.** The catalog returns leads only. The
   [passage agent](../backend/src/abundance_research/adapters/local_corpus.py) returns
   text only from documents with the license `original-note` and a lead for everything
   else. A `Lead` has no field for text and rejects unknown fields.
3. **Count each work once.** [`works.py`](../backend/src/abundance_research/application/works.py)
   recognizes copies by DOI, arXiv ID, known publisher paths and long identical titles.
   Preprint and journal versions with different titles and no shared identifier can
   still count twice.
4. **Prefer the original.** The web agent opens the best leads. An opened original
   replaces the editorial note about it. The agent can try another link when
   the first page appears to be an abstract. A title screen ranks original
   studies and secondary accounts separately. A failed screen falls back to
   the search order. An article about a paper cannot close the search for
   that paper by sharing its title. Leads without readable text cannot become citations.
5. **Bind findings.** The reader answers with sentence numbers. Code copies the quote
   from the stored text and drops invalid ranges and ranges across omitted text.
   The report distinguishes selected sources (`opened_count`) from those with
   an assessment (`read_count`). A failed read leaves the source visible with
   `read: false`. Older reports may lack these fields. The reader tags findings
   by subquestion, result type and scope. Predictions are marked separately
   so they cannot fill a gap in measured results. A second reading can target
   a missing result in a public original. The [coverage checks](../backend/src/abundance_research/application/coverage.py)
   let up to two reader findings fill gaps in a nonempty draft. These findings
   face the same verification as the rest of the draft.
6. **Bind claims.** If composition returns invalid structured output, the
   graph uses bound reader statements and discloses the failure. Those
   statements still require verification. Claims cite findings by label. Unknown labels are removed, and a
   claim without a known finding is dropped. The
   [report contract](../backend/src/abundance_research/application/report_contract.py)
   caps confidence by source quality and independence. Before verification,
   [unit checks](../backend/src/abundance_research/application/quantities.py)
   flag missing units and changes that agree with the absolute difference
   between two rates but are described as relative. The editor can rephrase
   these claims once and remove extraneous figures. An unresolved unit
   conflict prevents confirmation. [Wording rules](../backend/src/abundance_research/application/wording.py)
   also flag some overstatements about equivalence tests.
7. **Let verdicts count.** Only `supports` with an exact quote confirms a claim. An
   unsupported claim gets one narrower wording, which must pass the check as well.
   Everything else is shown separately with its verdict.
8. **Bind the summary.** Each sentence names the confirmed claims behind it. Code drops
   sentences without one and sentences with a number that the claims do not contain.

The [measurement checks](../backend/src/abundance_research/application/measurements.py)
flag a switch between percent and percentage points for the same number, the same
relative change applied to duration and speed, and a claim of zero effect paired with
statistical non-significance. A match changes `supports` to `insufficient`. These
German and English wording checks can miss paraphrases.

An exact quote proves that the text occurs in the source. It cannot prove that the
study is sound or that the wider context agrees.

## Verification settings

[Version 6 passed the component gate](verification.md). The full workflow
has separate [acceptance criteria](adr/0005-joint-multi-agent-deepsearch.md#acceptance).
The private application uses `ABUNDANCE_CLAIM_VERIFICATION_MODE=on` by
default. Each pair can incur additional model calls. Set it to `off` to
skip them. The system then publishes claims as `not_checked` with low
confidence and omits the model summary. The former value `shadow` counts as
`off`. The [live comparison CLI](live.md) opts in separately.

## Inspect individual citations

Open **Rechercheprotokoll → Prüfung je Quelle** in an authenticated workspace. For
each claim, follow the link to the original source and check what the study measured.

The private `claim_checks` array exists since `research-graph-v11`. It reuses the bound
verdicts without another model call.

| Private result | Meaning |
| --- | --- |
| `supports` or `contradicts` | The verifier identified a matching passage. Both verdicts require an exact quote. |
| `insufficient` | The excerpt offers too little support for the claim as stated. |
| `unverifiable` | The verifier explicitly judged this pair impossible to assess. This counts as checked. |
| A direct citation with no row in the array | No valid judgment was retained for that pair. The reader shows **Ohne Prüfergebnis**. |
| No `claim_checks` field | The run is older, access or verification is disabled, the check was unavailable or the records disagree. No pair judgments are reconstructed from totals. |

Each row contains only `claim_id`, `evidence_id`, `verdict` and `has_exact_quote`. The
reader compares the unique direct citation pairs with the report and checks the summary
counts. Sources cited only in a separate objection are outside this denominator. When
sources disagree, a contradiction takes precedence over support. Both rows remain
visible.

## Limits, failure and cancellation

Counts of searches, works, claims, pairs and tokens are hard limits. Elapsed time and
measured cost are soft. Once either is exceeded, the run skips the follow-up round and
the repair, but still verifies and publishes. Local searches, web requests and model
calls have separate gates, so a slow provider cannot block the local tracks.

| Failure | Result |
| --- | --- |
| One search track | The run continues. `report.tracks` marks the track `unavailable` if no search succeeded. |
| One lead or one work | It is skipped and counted. |
| Gap review | No follow-up round. The stream reports `gap_review_failed` so clients can distinguish failure from zero gaps. |
| One pair | The claim is `not_checked` unless another pair decides it. |
| Whole verification | All claims are `not_checked`. |
| Repair or summary | The checked claims are published without it. |
| Planning, composition or no citable text at all | The run fails. |

The [streaming engine](../backend/src/abundance_research/application/engine.py) holds
back the report and the success event until the graph has written its last checkpoint.
Closing the stream cancels active work.

Run the offline tests from a configured backend virtual environment.

```sh
cd backend
python -m pytest -q tests/test_engine.py tests/test_policy.py tests/test_report_contract.py \
  tests/test_verification_agent.py tests/test_model_adapter.py tests/test_measurements.py
```
