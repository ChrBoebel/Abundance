# <img src="frontend/public/abundance-mark.svg" width="38" alt="" /> Abundance

**Academic literature search and evidence review.** Start with a question in German,
find papers across languages, follow their citations and compare what the studies
actually measured.

[Try it locally](#run-the-public-demo) · [Retrieval results](docs/search.md) · [Data card](docs/dataset.md) · [Local CI](#quality-gates) · [Live model tests](docs/live.md) · [Produktvision auf Deutsch](docs/produktvision.md)

![Abundance academic search with illustrated disciplines and local OpenAlex coverage](assets/abundance-scholar.jpg)

## Run the public demo

With Node.js 22.13+ (24 recommended), start from the repository root.

```bash
cd frontend
npm ci
npm run dev
```

Open [localhost:4290](http://localhost:4290/). The standalone frontend includes the full
1,008-work sample, the recorded search comparison and three editorial reports.
No login, API keys or paid model calls are required.

For **indexed search** over [26,000 works and 203,944 citation links](docs/dataset.md#compact-offline-catalog) with BM25 and hybrid ranking,
run `docker compose -f compose.demo.yml up --build` from the repository root
instead. The [Python catalog](backend/README.md#local-catalog) also runs without
Docker alongside the frontend. The screenshot shows the optional local
[603,095-work build](docs/dataset.md#frozen-snapshot-supplement) with
[multilingual E5](docs/search.md#multilingual-title-search) enabled.
Large datasets, trained indexes and model weights stay outside Git.

### A 90-second tour

1. Choose **Deep Learning** and open the Nature paper by LeCun, Bengio and
   Hinton. Follow a numbered citation, go back and export the paper as RIS.
2. Save two papers. Open **Bibliothek → Evidenzmatrix** to compare study
   designs, outcomes and limitations. Add opposing judgments for the same
   claim and measure to flag a comparison for review.
3. Open **Suchvergleich** in the footer. Inspect the first five results of
   three search methods for each German question, including queries on which
   all three struggled. These recorded results work on a fresh checkout.
4. In the [coding-assistant example](http://localhost:4290/analyse), open the
   first claim and follow its counterevidence. **Methodik** compares four
   separate live model runs with the original study.
   [Download the two-page report](assets/abundance-report.pdf).

## Engineering evidence

**Inspect four live model answers against the papers.** The
[annotated review in German](docs/live-audit.md) reproduces the model's
wording, the original measurements and where the interpretation needs
care. The [live runs](docs/live.md) record costs, coverage and failed checks.

**Reproduce a search benchmark on a fresh checkout.** With the [Python
dependencies installed](backend/README.md#local-catalog), run the following
without credentials or a separate dataset download.

```bash
cd backend
python -m evals.catalog_retrieval --check
```

Both rankers search the bundled 26,000 works using three words from each
target title. In this [balanced lookup test](docs/title-hints.md#run-the-search-on-a-fresh-checkout),
hybrid search ranked 717 of 780 targets first and BM25 ranked 680 first.
The larger collection below uses a different set of targets. For
open-ended questions, the citation and relevance tests are more informative.

| Question | Implementation and result |
| --- | --- |
| Can a reader find a paper from three title words? | [Weighted BM25, latent semantic analysis, rank fusion and title reranking](docs/search.md#extended-corpus) placed **684 of 780** targets first, versus **634** for BM25 alone. The [no-neighbors control](docs/title-hints.md) found 682. Most of the gain came from reranking. |
| Does multilingual retrieval help? | [Local ONNX inference](backend/src/abundance_research/scholar_multilingual.py) recovered a preselected work in the first five results for **9 of 26** German questions in the large collection. A separate [blind, model-graded title comparison](docs/search.md#pooled-title-relevance) found at least one directly related title for **20 of 26**. The judgments are provisional. |
| How well does search transfer to another dataset? | On [BEIR SCIDOCS](docs/scidocs.md), E5 found a labeled citation in the top ten for **487 of 1,000** paper titles. BM25 found one for 431 and hybrid search for 401. The benchmark uses citation labels, and some papers may overlap with model training. |
| What does the index cover? | A [resumable API import and verified Parquet supplement](docs/dataset.md) cover **26 fields** with **3,488,259 local citation links**. The [offline audit](backend/scripts/audit_corpus.py) reconciles every export against its manifest. |
| Which decisions belong in code? | [Four model roles in a bounded LangGraph workflow](docs/orchestration.md) share explicit budgets. Application code admits evidence, binds citations, limits confidence, handles cancellation and records partial checks. |
| Can a valid citation still be wrong? | [Yes.](docs/live.md#diagnosing-a-supported-but-inaccurate-sentence) A verifier accepted a secondary source that confused percent with percentage points. The report now flags specific measurement risks. [Regression tests](backend/tests/test_measurements.py) cover English and German wording. |
| How can the system be inspected? | [FastAPI and Next.js](docs/architecture.md) stream typed events, record usage and timing, and persist research runs and checkpoints in PostgreSQL. [Browser tests](frontend/e2e/) exercise desktop and mobile layouts and selected accessibility rules. |

These measurements cover specific tasks on a dated collection. They do not
establish factual accuracy, comprehensive field coverage or fitness for a
systematic review. See the [product and design decisions](docs/design.md).

![Filtered search results and the field and publication-year breakdown](assets/abundance-results.jpg)

## Two research workflows

**Public search** reads local metadata. A user can explicitly query Crossref
from the browser. The library, study notes and saved searches stay in browser
storage. Saved searches compare the first twelve results when opened. The PDF
reader finds passages with page numbers in a user-selected text PDF. It runs
on the device and has no OCR or generative answer step.

**Private research** uses a [separate workspace](http://localhost:4290/workspace)
with a shared password, web retrieval, model synthesis, cited objections and
run comparison. A search can prefill a question for review. Only submitting
it starts a paid research run. The public [example reports](frontend/lib/examples.ts)
are editorial and use the same reader as [shared reports](frontend/components/Report.tsx).

## Why this architecture

- **Orchestration.** LangGraph schedules bounded tasks. Application code
  authorizes access to external services and sets concurrency limits.
- **Evidence.** Retrieved text and model outputs pass through URL admission,
  deduplication, citation binding and deterministic rendering.
- **Streaming.** Clients receive Abundance events. Internal graph events and
  provider errors stay behind the API. Disconnects cancel work through
  Next.js, FastAPI, LangGraph and the active provider calls.
- **Models.** LangChain's `ChatOpenRouter` adapter uses structured outputs.
  A separate, pinned verifier scores claim support in shadow mode. Its
  judgments stay out of the report pending a reproducible promotion test.
- **Persistence.** PostgreSQL stores run status, reports, evaluation metrics,
  feedback, read-only shares and graph checkpoints.

## Research flow

```mermaid
flowchart LR
    Q["Inquiry"] --> P["Plan and falsification questions"]
    P --> F["Parallel evidence units"]
    F --> A["Admission and deduplication"]
    A --> R["Shadow evidence assessment"]
    R --> S["Structured synthesis"]
    S --> C["Citation binding and confidence rules"]
    C --> V["Shadow claim verification"]
    V --> E["Deterministic report and evaluation"]
```

Each research mode has a fixed budget.

| Mode | Evidence units | Results per unit | Search concurrency | Total evidence |
| --- | ---: | ---: | ---: | ---: |
| Quick | 3 | 3 | 1 | 9 |
| Balanced | 6 | 5 | 3 | 30 |
| Thorough | 10 | 8 | 5 | 60 |

### Model selection

The [reviewed catalog](backend/src/abundance_research/adapters/models.py)
defaults to DeepSeek V4.1 Flash 1214 for planning and synthesis. It prefers
lower-priced compatible endpoints. Pricing and availability can change, and the
cost labels in the workspace are estimates. The separately evaluated claim
verifier stays pinned to DeepSeek V4 Flash 0731. [Evaluation instructions](backend/README.md#evaluation-baseline-gate)
explain how to compare candidates before promoting changes.

## Private workspace architecture

```mermaid
flowchart TB
    Browser["Next.js research workspace"]
    BFF["Authenticated stream proxy"]
    API["FastAPI research API"]
    Graph["Abundance LangGraph workflow"]
    Policy["Capability and evidence policy"]
    Model["LangChain + OpenRouter"]
    Search["Read-only Tavily adapter"]
    DB[("PostgreSQL runs + checkpoints")]

    Browser -->|"POST + SSE"| BFF
    BFF -->|"Internal bearer token"| API
    API --> Graph
    Graph --> Policy
    Graph --> Model
    Graph --> Search
    API --> DB
    Graph --> DB
    Graph -->|"Abundance events"| API
```

### Key modules

| Path | Responsibility |
| --- | --- |
| `backend/src/abundance_research/domain.py` | Inquiry, evidence, claim, and report models |
| `backend/src/abundance_research/application/graph.py` | Typed LangGraph topology and nodes |
| `backend/src/abundance_research/application/policy.py` | Code-enforced budgets and source admission |
| `backend/src/abundance_research/application/evidence_assessment.py` | Quote binding, content fingerprints, and shadow quality summaries |
| `backend/src/abundance_research/application/claim_verification.py` | Deterministic claim/quote binding and verification summaries |
| `backend/src/abundance_research/adapters/` | LangChain/OpenRouter and Tavily integrations |
| `backend/src/abundance_research/events.py` | Stable streaming event contract |
| `backend/src/abundance_research/persistence.py` | Run, feedback, and capability-share persistence |
| `backend/src/abundance_research/eval_harness.py` | Reference-dataset and live quality evaluation |
| `backend/src/abundance_research/claim_verification_eval_harness.py` | Multi-trial semantic verification promotion gate |
| `frontend/app/api/research-runs/stream/` | Authenticated, cancellation-aware BFF proxy |
| `frontend/lib/research-records.ts` | Runtime-safe persisted-report adapters |
| `frontend/lib/sse.ts` | Chunk-safe browser SSE decoder |

See [Architecture](docs/architecture.md), the
[architecture decisions](docs/adr/), and the
[AI engineering roadmap](docs/ai-engineering-roadmap.md) for the detailed
contracts and planned quality work.

## Quick start

The remaining setup enables the private workspace. For the public catalog, follow the [shorter demo setup](#run-the-public-demo).

### 1. Backend

```bash
cd backend
[ -f .env ] || cp .env.example .env
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
# Configure the OpenRouter and Tavily keys in backend/.env first.
python backend_server.py
```

Set at least `OPENROUTER_API_KEY` and `TAVILY_API_KEY`. The API listens on
`http://127.0.0.1:8000`. A blank `ABUNDANCE_DATABASE_URL` selects in-memory
storage for local development.

- `GET /health` — process liveness
- `GET /ready` — provider configuration readiness
- `POST /api/v1/research-runs/stream` — the SSE research contract
- `GET /api/v1/research-runs` — persisted research history
- `POST /api/v1/research-runs/{id}/feedback` — report or claim feedback
- `POST /api/v1/research-runs/{id}/shares` — unguessable read-only shares.

### 2. Frontend

```bash
cd frontend
[ -f .env ] || cp .env.example .env
# Set SESSION_SECRET and APP_PASSWORD in frontend/.env first.
npm ci
npm run dev
```

For local development, set a session secret of at least 32 characters and an
application password of at least 12 characters. The workspace listens on
`http://localhost:4290/workspace`.

Generate secrets locally and keep them out of Git.

```bash
openssl rand -hex 32
```

Use the same random service token for `RESEARCH_BACKEND_TOKEN` in the frontend
and `ABUNDANCE_INTERNAL_API_TOKEN` in the backend.

## Production requirements

Configure the following before a production deployment.

- HTTPS in front of Next.js and an exact public `APP_ORIGIN` behind a proxy
- matching frontend/backend service token
- an independent `RATE_LIMIT_KEY_SECRET` for rate-limit identities
- Upstash Redis REST credentials for distributed login and research limits
- explicit `ABUNDANCE_CORS_ORIGINS`
- provider quotas and network isolation for the FastAPI service
- PostgreSQL migrations completed before the API starts
- `ABUNDANCE_DEPLOYMENT_ENVIRONMENT=production` so missing internal
  authentication fails at startup
- an explicit retention, backup, and encryption policy for research data.

The password protects one shared workspace. All authenticated users can see
the same persisted research library. Add explicit
user/tenant ownership before operating Abundance as a multi-tenant service.

Both `backend/Dockerfile` and `frontend/Dockerfile` run as non-root users. The
backend Compose file binds to loopback by default.

## Quality gates

Run the [local CI script](scripts/ci.py) from the repository root with
Python 3.11, Node.js 24, Chrome, PostgreSQL server tools and Git on a Unix
host. Use a regular user account. PostgreSQL's `initdb` refuses to run as
root. Set `PG_BINDIR` to the directory containing `initdb` and `pg_ctl` if
they are outside `PATH`.

```bash
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -e "./backend[dev,snapshot]"
backend/.venv/bin/python scripts/ci.py
```

The default checks a clean export of **HEAD**. Pass `--staged` to check the
exact Git index before a commit, or `--suite frontend` or `--suite backend`
for a narrower check. Unstaged edits, local datasets and environment files
stay out of the export. Dependency installation, fonts and audits need
network access. No research credentials or paid searches are involved.

The full run creates a temporary PostgreSQL cluster on a private Unix socket,
executes 1,560 ranked searches on the bundled catalog, rebuilds the browser
fixtures, checks the production site in Chrome at desktop
and phone widths and exercises login and streaming with a local fixture.
It then starts the installed Python package and standalone Next.js build as
two processes. It also checks the Compose configuration when Docker is
available. Direct pushes use local checks. The [GitHub workflow](.github/workflows/ci.yml)
is available for pull requests and manual runs.

The test suite covers graph topology, evidence-assessment golden fixtures,
shadow-stage failure isolation, real PostgreSQL state checkpointing,
concurrency budgets, cancellation, provider-error redaction, evidence admission,
citation integrity, SSE chunk boundaries, origin checks, rate limiting, public
share minimization, persisted feedback, and research-record parsing.

## Security model

Abundance treats model output and retrieved content as untrusted. It does not
render arbitrary HTML, expose raw provider errors, accept arbitrary model IDs,
or grant write-capable tools. Review [SECURITY.md](SECURITY.md) before deployment.

## Open-source foundation

The original backend was based on
[`langchain-ai/open_deep_research`](https://github.com/langchain-ai/open_deep_research)
under the MIT License. Abundance preserves that provenance and repository
history while maintaining its own domain model, controlled LangGraph topology,
product event protocol, evidence policy, security boundary, and web workspace.

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the source baseline and
copyright notice.

## Feedback

Tried a research run? Share the workflow, your version and what worked or got
in the way using the [feedback form](https://github.com/ChrBoebel/Abundance/issues/new?template=feedback.yml).
A short note is enough. Feedback is public. Omit private inquiries,
provider credentials and confidential report contents.

## License

MIT. See [LICENSE](LICENSE).
