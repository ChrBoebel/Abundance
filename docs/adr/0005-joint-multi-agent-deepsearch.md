# ADR 0005: Joint multi-agent DeepSearch

- Status: proposed (contracts fixed for implementation, no live measurement yet)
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
| `evidence` | `search_track` per facet and track, `open_leads` | Three agents search in parallel, then originals are opened |
| `review` | `read_work` per work, `find_gaps` | Extract findings with bound quotes, then name missing evidence |
| `evidence`, `review` | same nodes, `round: 2` | At most one follow-up round, only for named gaps |
| `synthesis` | `compose_claims` | Atomic claims from findings only |
| `verification` | `verify_claims`, `repair_claims` | Check each pair. Narrow or drop unsupported claims once, then recheck |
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
    async def open(self, leads: Sequence[Lead]) -> Mapping[str, EvidenceRecord]: ...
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
- `evidence.discovered`: existing source fields and `origins`
- `review.completed`: `round, gap_count, follow_up_count`
- `claim.verification.started`, `claim.verification.completed`: as today
- `report.completed`: existing fields and `report.tracks`

`report.tracks` has one row per origin: `origin, status, query_count, hit_count,
opened_count, used_count`. Status is `ok`, `empty` or `unavailable`.

`report.evidence[]` gains `origins` and `used`. `report.claims[]` gains
`verdict` and never contains `quotes`. Private `claim_checks` keep their four
keys. Clients must accept records without the new fields.

Operation names: `plan.create`, `evidence.search`, `evidence.open`,
`evidence.read`, `evidence.gaps`, `claims.compose`, `claim.verify`,
`claims.repair`, `report.write`. Older runs contain `evidence.assess` and
`report.synthesize`.

### Limits

| Limit per run | quick | balanced | thorough |
| --- | ---: | ---: | ---: |
| Facets in round 1, three tracks each | 3 | 4 | 6 |
| Gaps followed up in round 2, three tracks each | 2 | 4 | 6 |
| Web searches in both rounds | 5 | 8 | 12 |
| Leads opened | 4 | 8 | 14 |
| Works read | 8 | 14 | 24 |
| Claims | 5 | 8 | 12 |
| Verified pairs, including rechecks | 8 | 16 | 26 |
| Logical model calls at most | 29 | 51 | 81 |
| Soft stop on measured cost (USD) | 0.05 | 0.15 | 0.40 |
| Soft stop on elapsed time (s) | 150 | 240 | 420 |

Call and token limits are hard. After a soft stop the run skips the follow-up
round and the repair, but still verifies and publishes. A run whose provider
omits prices relies on the hard limits. Transport retries are additional calls
and stay limited by `provider_max_retries`.

Separate gates bound local searches (2), web requests (4) and model calls (6),
so a slow provider cannot block the local tracks. Reading always uses the default
flash model. The chosen model plans, finds gaps, composes, repairs and writes.

### Claim verification

- One pair per call. A failed pair never stops another.
- The verifier sees the claim, the bound quote and its neighboring sentences, at
  most 12 sentences or 1,800 characters.
- The output has only `first_sentence, last_sentence, verdict, gap`. `gap` is an
  enum. Marker, confidence and free text are removed.
- First attempt without reasoning and 700 output tokens. A truncated, unparsable
  or unbound answer gets one second attempt with low reasoning and 4,000 tokens.
- Timeouts and server errors also get at most one second attempt. After a rate
  limit or an authentication error no new pairs start.

This order is a hypothesis. A live comparison decides it before release.

Counterevidence is verified like a claim and dropped if its source does not
support it. `not_checked_claim_count` reports how many claims in
`unverifiable_claim_count` received no answer.

Only `supports` with an exact quote makes a claim a confirmed finding. Other
claims stay visible with their verdict in a separate section and may not support
the summary. A technical failure gives `not_checked`, never `unverifiable`. If
no claim is confirmed, the report says so.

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
- Graph version, node names and several operation names change. Checkpoints from
  graph v13 are not resumed.
