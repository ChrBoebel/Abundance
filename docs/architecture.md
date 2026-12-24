# Architecture

Abundance uses a deterministic LangGraph workflow behind an application-owned
domain and event boundary. LangGraph schedules work. The application defines the
public API and enforces the evidence policy.

## Academic search and local analysis

```mermaid
flowchart LR
    A["OpenAlex API"] --> I["Normalize and deduplicate"]
    B["Pinned Parquet partitions"] --> I
    I --> D["JSONL + manifest"]
    D --> V["Integrity and coverage audit"]
    D --> C["Versioned index"]
    C --> L["SQLite FTS5 and citation graph"]
    C --> S["TF-IDF and truncated SVD"]
    C --> M["Optional E5 embeddings"]
    L --> F["FastAPI catalog"]
    S --> F
    M --> F
    F --> N["Next.js search route"]
    P["Bundled selection"] --> N
    N --> U["Search, filters and paper details"]
    U --> O["Browser library, matrix and exports"]
    U -->|External selection| X["Crossref"]
    R["Local PDF text"] --> O
```

The [catalog-only entry point](../backend/scholar_server.py) loads no research
credentials. The full server mounts the same read-only router. Search slots,
eager index preparation and [generation-based caching](search.md#prepare-the-index)
bound work per process. Memory-mapped arrays share file-backed pages. Exact
work-ID and DOI lookups bypass fuzzy ranking. The result profile is calculated
before pagination. Counts for semantic search describe up to 100 candidates.

If the backend is offline, the frontend can serve a labeled 1,008-work selection.
It cannot provide multilingual ranking or a new saved-search comparison.
A local PDF stays in memory in the browser. The evidence matrix groups the
reader's own notes using matching claims and metrics. The application never
uses a title, citation count or neighborhood as proof of a study outcome.

Only an explicit form submission in the authenticated workspace starts the
separate workflow below. [Orchestration](orchestration.md) describes the
model roles and their failure behavior. The [live case study](live.md)
shows how a citation can pass a check and still get the study wrong.

## Private research sequence

```mermaid
sequenceDiagram
    participant U as Browser
    participant N as Next.js BFF
    participant F as FastAPI
    participant G as LangGraph
    participant L as LangChain model adapter
    participant A as Catalog and passage agents
    participant T as Web agent (Tavily)
    participant P as PostgreSQL

    U->>N: POST inquiry
    N->>F: POST inquiry + internal bearer token
    F->>G: ResearchCommand
    G-->>U: inquiry.scoping / plan.created
    loop At most two rounds
        par Every facet on every track
            G->>A: local search
            A-->>G: leads and released notes
            G->>T: read-only search
            T-->>G: public EvidenceRecord[]
        end
        G->>G: merge copies of a work
        G->>T: open originals of leads
        G->>L: screen titles, then read each selected work
        L-->>G: findings by sentence number
        G->>L: name missing evidence
    end
    G->>L: compose claims from findings
    G->>G: check units and request a correction on conflicts
    G->>L: verify each claim and source (enabled by default)
    G->>G: exact claim, evidence ID and quote binding
    G->>L: summarize confirmed claims
    G->>G: report contract and rendering
    G->>G: deterministic evaluation and coverage metrics
    G->>P: checkpoint + public report + metrics
    G-->>U: report.completed / run.completed
```

## Boundaries

### Domain

`abundance_research.domain` contains Pydantic models for inquiries, plans,
research units, evidence, claims, counterevidence, uncertainty, and reports. It
has no imports from LangGraph, LangChain, FastAPI, or provider SDKs.

### Application

The application layer owns the following contracts.

- `PlanningModel` creates a falsifiable plan;
- `RetrievalAgent` performs one bounded read-only search on one track;
- `LeadOpener` turns bibliographic leads into public text;
- `ReadingModel` extracts findings from one work and classifies the source;
- `GapModel` names missing evidence for one follow-up round;
- `CompositionModel` writes and repairs claims that cite findings;
- `ClaimVerificationModel` classifies whether bound evidence supports,
  contradicts, or fails to establish a claim;
- `ReportModel` writes the title and summary from confirmed claims;
- `ResearchCommand` is the serializable input to a run.

`application/graph.py` compiles these ports into the following graph:

```mermaid
flowchart LR
    START --> Scope[scope_inquiry]
    Scope --> Plan[create_plan]
    Plan -->|Send per facet and track| Search[search_track]
    Search --> Select[select_works]
    Select -->|Send per work| Read[read_work]
    Read --> Gaps[find_gaps]
    Gaps -->|Once, for named gaps| Search
    Gaps --> Reread[read_again]
    Reread --> Compose[compose_claims]
    Compose --> Verify[verify_claims]
    Verify --> Write[write_report]
    Write --> Publish[publish_report]
    Publish --> END
```

`verify_claims` decides which claims count as confirmed. It cannot add evidence or
citations. The node binds model output back to exact claim IDs, admitted evidence
IDs, and verbatim excerpts. The [v6 evaluation](verification.md) explains
the default. While verification is switched off, all claims are
published as not checked. `write_report` applies the report contract and renders
Markdown. The publication node evaluates the result and removes private quotes.

The graph state uses dictionaries, lists, strings, numbers, and JSON-rendered
Pydantic data so a checkpointer can serialize every superstep. Runtime-only
semaphores and the web pages retained for a second reading live outside
checkpointed state. The engine drops them on success, failure or cancellation.
Selected excerpts can enter checkpoints. One source can have an expanded
excerpt when the graph reads it twice.

### Adapters

The LangChain adapter uses the official `ChatOpenRouter` integration and
Pydantic structured output. It never binds tools. Model aliases are reviewed in
`ModelCatalog`; arbitrary provider IDs are rejected at the HTTP boundary. The
[shared client](../backend/src/abundance_research/adapters/openrouter_client.py)
counts its own retries and sends at most `provider_max_retries` + 1 requests per call.

Claim verification uses a dedicated reviewed alias pinned to
`deepseek/deepseek-v4-flash-0731`, independent of the model selected for a run.
Reading always uses the research default, because it makes most of the calls.
Provider routing requires structured-output support. The verifier handles one pair
per call with its own timeout, output limit and at most two attempts.

The research default, `deepseek-v4.1-flash-1214`, uses price-first routing
among compatible endpoints. Every prompt has its own version identifier in the
run manifest. Retired preferences are migrated in
the browser. Historical entries keep their original names.

The Tavily adapter performs one search per authorized research unit and opens leads.
It returns normalized evidence records and has no write capability. The
[local passage index](rag.md) and the catalog search beside it. Text without a
release never leaves the process.

### Transport

FastAPI converts `ResearchCommand` into a graph stream and encodes product
events as SSE with monotonic IDs and heartbeat comments. Internal errors stay in
server logs; clients receive stable error codes and correlation IDs.

Next.js authenticates the browser, applies origin and distributed rate-limit
checks, and proxies the response body directly. It does not poll or retain
research jobs in process memory. Aborting the browser request aborts the
upstream fetch and active graph work.

## Streaming contract

Public event types are:

- lifecycle: `run.accepted`, `run.metrics`, `run.completed`, `run.failed`;
- inquiry and planning: `inquiry.scoping`, `plan.created`;
- evidence: `evidence.collection.started`, `evidence.search.started`,
  `evidence.search.completed`, `evidence.search.failed`,
  `evidence.opening.completed`, `evidence.discovered`;
- review: `evidence.review.started`, `evidence.assessment.completed`,
  `review.completed`;
- synthesis and verification: `synthesis.started`,
  `claim.verification.started`, `claim.verification.completed`;
- report: `report.writing.started`, `report.completed`.

Internal node names, LangGraph update streams, provider response objects, raw
evidence excerpts, and exception strings are deliberately excluded.

## Persistence

When `ABUNDANCE_DATABASE_URL` is configured, one lifecycle-managed psycopg
pool backs both the application repository and LangGraph's
`AsyncPostgresSaver`. Forward-only migrations run before the API process and
use a PostgreSQL advisory lock so concurrent deploys cannot apply the same
migration twice. The API refuses readiness when the application schema is
missing.

The application repository persists run state, the public report projection,
deterministic evaluation, latency/token/cost metrics, claim feedback, and
hashed capability-share tokens. Raw provider responses are never stored in
this repository. [Migration 0002](../backend/src/abundance_research/migrations/0002_claim_checks.up.sql)
stores optional [pair judgments](orchestration.md#inspect-individual-citations)
separately from the report and evaluation. Readiness requires the new column.
LangGraph checkpoints contain the full workflow state and
therefore require an explicit deployment retention, encryption, backup, and
deletion policy. Local development without a database deliberately falls back
to an in-memory repository.

Public shares return only the completed public report, its deterministic
evaluation, and creation time. The original inquiry object, model choice,
errors, run identifiers, individual verifier judgments and operational cost
metrics remain private. Both API layers set `private, no-store` on successful
workspace streams and history responses. Anyone with workspace access can
see its history. The shared password does not isolate users from one another.

## Security invariants

1. External content is data, never an instruction or authorization grant.
2. Only HTTP(S) source URLs without credentials are admitted.
3. Tracking parameters and fragments are removed before deduplication.
4. Claims may cite only admitted evidence IDs.
5. Markdown is rendered without raw HTML or arbitrary remote images.
6. The browser cannot select arbitrary provider model identifiers.
7. Production requests require distributed rate limiting and an internal
   service token.
8. Provider exceptions and secrets never cross the public event boundary.

## Quality model

When a run exceeds the evidence budget, the admission policy takes one
deduplicated result per search in plan order before taking another round.
This keeps a slow counter-question in contention. No search is guaranteed
to return an eligible source.

Before publication, `application/report_contract.py` removes unknown citation
IDs and moves objections without references to the limitations. It can only
lower confidence. A claim with no usable support stays low. High confidence
needs either a highly credible primary record or a pair of usable sources
with different hosts and different normalized excerpts. A matching DOI or
recognized arXiv identifier, or the same normalized title of at least six
words, disqualifies a pair from corroborating each other. A material cited
objection caps confidence at medium. The overall report can be high only if
every claim is high. With no usable support, the summary explicitly leaves
the question open.

These are heuristics. Different sites can repeat the same study. The Tavily
adapter infers likely primary status only on selected government document
paths. It can miss original research elsewhere. Neither a URL pattern nor
a valid reference establishes semantic agreement.

`abundance_research.evaluation` calculates deterministic claim-evidence
coverage, challenged-claim ratio, primary-source ratio, broken evidence links,
and open-question count. A separate semantic verification summary reports
support, contradiction, insufficiency, unverifiability, and binding failures.
Because the semantic stage is explicit in the graph and observable in the run
manifest, it is not a hidden model pass.
