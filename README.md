# <img src="frontend/public/abundance-mark.svg" width="38" alt="" /> Abundance

**Search academic literature in German, follow a citation to the original paper and inspect the evidence behind an AI answer.**

[Run locally](#run-the-public-demo) · [Example report · PDF](assets/abundance-report.pdf) · [Benchmarks](#what-the-tests-show) · [Architecture](docs/architecture.md) · [Produktvision auf Deutsch](docs/produktvision.md)

<a href="https://raw.githubusercontent.com/ChrBoebel/Abundance/main/assets/abundance-tour-603k.mp4">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/abundance-tour-603k.jpg" />
    <img src="assets/abundance-tour-603k.webp" width="960" alt="A search for deep learning untangles the red thread. Selecting a paper redraws its citation path. A recorded research run and an answer linked to its source passages follow." />
  </picture>
</a>

<sub>24 seconds in Abundance with the 603,095-paper catalog, recorded on 24 December 2026. Original speed with cuts between scenes. The research run and answer are replays. <a href="https://raw.githubusercontent.com/ChrBoebel/Abundance/main/assets/abundance-tour-603k.mp4">Download MP4 (3.7 MB)</a> · <a href="assets/abundance-results.jpg">Still image</a></sub>

The [red thread](docs/design.md) follows the selected paper from the results
into the reading pane. Arcs between results represent references recorded by
OpenAlex. **A citation can also be a disagreement.** The evidence matrix
lets readers record what each study measured and where findings diverge.

## Run the public demo

From the repository root, with Node.js 22.13+ (24 recommended) and npm:

```bash
cd frontend
npm ci
npm run dev
```

Open [localhost:4290](http://localhost:4290/). The standalone app includes
1,008 papers, three editorial reports and recorded model runs. No sign-in or
provider key is required. To start the indexed **26,000-paper** version
instead, run `docker compose -f compose.demo.yml up --build` at the repository
root, or start the [Python catalog](backend/README.md#local-catalog) alongside
Next.js. [E5 and local translation](docs/search.md#multilingual-title-search)
are separate downloads.

### A 90-second tour

1. Choose **Deep Learning** or search for `10.1038/nature14539` to go
   directly to the Nature paper. Open it, follow **Zitiert** or **Zitiert von**
   and save two papers. Try the arrow keys and `s` on desktop.
2. Open **Bibliothek → Evidenzmatrix**. Enter conflicting findings for the
   same claim and measure. Compare study design before drawing a conclusion.
3. Try [Lesepfad](http://localhost:4290/lesepfad). This free search combines
   several queries into a reading list with citation paths and RIS, BibTeX
   and Markdown exports.
4. Open [DeepSearch](http://localhost:4290/deepsearch). Trace a recorded
   answer back to its sources. Expand **Laufzeit und Kosten** to inspect
   the work done in parallel. In the local RAG demo, try the four-day
   workweek question to see a case where the model abstained.

The [home page](assets/abundance-scholar.jpg) and tour show an optional
603,095-work index. [See the same search on Atlas](assets/abundance-atlas.png)
with 6,808,154 works, sorted by citation count. The results label the active collection. Personal
notes, bookmarks and [PDF search](frontend/README.md#data-boundaries) stay
in the browser. Crossref is a separate, explicitly selected external search.

## How DeepSearch works

One submission starts three retrieval agents. The catalog finds papers,
the passage index searches text by words and embeddings, and Tavily searches
the web and opens originals. The [LangGraph workflow](docs/orchestration.md)
merges copies, reads each work, checks for gaps and can run one focused
follow-up round. A source must be readable before it can support a claim.

[![DeepSearch joins catalog, passage and web retrieval in one investigation.](assets/abundance-deepsearch.jpg)](assets/abundance-deepsearch.jpg)

| Engineering decision | Where to inspect it |
| --- | --- |
| Keep private abstracts local | [Retrieval agents](docs/rag.md) turn unreleased text into bibliographic leads. Only approved notes and web text can enter model prompts. |
| Separate a quote from its interpretation | [Sentence binding and claim checks](docs/verification.md) link a model verdict to a passage. The private workspace checks claims by default. Switching verification off labels every claim as unchecked and skips the model summary. |
| Control cost and partial failure | [Graph budgets](docs/adr/0005-joint-multi-agent-deepsearch.md) limit parallel work, follow-ups and retries. The [run record](docs/live.md) distinguishes model spend, missing prices and web credits. |
| Make a run inspectable | [FastAPI and Next.js](docs/architecture.md#streaming-contract) stream typed events with cancellation. PostgreSQL stores reports, feedback and checkpoints. Raw evidence quotations stay out of public recordings. |

The default research model is DeepSeek V4.1 Flash 1214 through OpenRouter.
The [private workspace](#quick-start) is the only UI that can start a paid
run. Opening a page, preparing a question and replaying examples are free.
For a machine with the large indexes installed, the
[private Atlas launcher](docs/atlas-private.md) checks the stored vectors
and opens the indexes before accepting the first question.

## What the tests show

| Task | Result | Interpretation |
| --- | --- | --- |
| [Recover a paper from three title words](docs/title-hints.md) | Hybrid **717/780** first, BM25 **680/780** on the bundled catalog | Known-paper lookup. Title reranking explains much of the gain in the larger test. |
| [Repeat fixed searches as the catalog grows](docs/title-hints.md#repeat-the-same-queries-on-atlas) | Hybrid found **727/780** targets in the first ten on Atlas, down from **769/780** on 603,095 works | More titles compete for each query. The targets all come from the earlier collection. |
| [Find a cited paper in BEIR SCIDOCS](docs/scidocs.md) | E5 **487/1,000** in the top ten, BM25 **431**, hybrid **401** | On [500 Atlas queries](docs/atlas-citations.md), adding E5 to short lists found more cited papers but missed both targets for changing the DeepSearch catalog agent. |
| [Retrieve a study note for a German question](docs/embeddings.md) | Hosted E5-large **8/10** first, local E5-small **7/10**, FTS5 **5/10** on a second set | Small comparison over 16 notes. All three still returned results for two of six negative controls. |
| [Build a reading list from a German question](docs/lesepfad.md#the-same-52-questions-on-atlas) | Both topics appeared in a top-five title for **30/52** questions on Atlas, up from **22/52** on 603,095 works | Word overlap is a rough signal. In a separate [known-paper test](docs/search.md#fixed-target-test), translated E5 fell from **13/26** to **7/26**. |
| [Check a claim against a source](docs/verification.md) | **129/144** correct verdicts and **0/96** false confirmations | Three repeats on 48 synthetic controls. The 15 errors involved unverifiable claims. |
| [Answer one research question end to end](docs/joint-eval.md) | Two of the first three reports omitted both requested rates despite **15/15** supported claims. The [full Atlas run](docs/joint-eval.md#one-live-run-on-the-full-atlas) recovered both rates in **53.7 s**. | The Atlas report lacked counterevidence and used only three of seven documents for support. |
| [Compare web search and hybrid retrieval](docs/paired-eval.md#third-comparison-with-shorter-claims) | **6/6 reports** completed in the third comparison. The hybrid coding report cited both original studies and omitted a wide confidence interval. | Three questions, one pair each. No run passed every check. |

**An instructive failure.** One model accepted a citation that confused percent
and percentage points. The [source review](docs/live-audit.md) compares four
actual outputs with the original measurements. The [regression tests](backend/tests/test_measurements.py)
cover that error in English and German. [Release tests](docs/verification.md)
keep unsupported claims visible during development.

Reproduce the 780-query benchmark and inspect a retrieval result with
[Python dependencies installed](backend/README.md#local-catalog). Neither
command requires credentials or an additional data download.

```bash
cd backend
python -m evals.catalog_retrieval --check
python -m evals.rag_demo --question "Senken zwei Tage Homeoffice pro Woche die Fluktuation?"
```

The [local RAG walkthrough](docs/rag-demo.md) adds generation with Qwen3
and shows the exact text offsets, including a rejected answer.

## Data and reproducibility

The [OpenAlex pipeline](docs/dataset.md) combines a resumable API import
with checksum-pinned Parquet files. DuckDB filters the snapshot, SQLite
indexes the records, and [independent checks](backend/scripts/audit_corpus.py)
reconcile counts, IDs, dates and links against the manifests.

| Collection | Works | Internal citation links | Availability |
| --- | ---: | ---: | --- |
| Browser sample | 1,008 | 1,600 | In Git |
| [Compact index](docs/dataset.md#compact-offline-catalog) | 26,000 | 203,944 | Compressed catalog in Git |
| [Extended](docs/dataset.md#frozen-snapshot-supplement) | 603,095 | 3,488,259 | Local build |
| [Atlas](docs/atlas.md) | 6,808,154 | 16,840,305 | Local build, [audit report](docs/quality/atlas.json) |

The collections overlap. Atlas spans 26 fields and supplies **521,736 abstracts**
for a separate local retrieval index. They include 499,013 in English,
[826 in German](docs/rag-german.md) and
[21,897 in Portuguese and Spanish](docs/rag-languages.md). A
[text check](docs/rag-languages.md#damaged-text) excludes six damaged
abstracts from retrieval, leaving **521,730 searchable texts**. With the
full title as the query, [combined retrieval](docs/rag-languages.md#retrieving-a-known-work)
found the correct abstract in the first five for 45 to 48 of 50 cases
per language. With [German questions about English abstracts](docs/rag-vectors.md#what-changed-on-atlas),
the corresponding count was 9 of 26. An [exploratory test with local English
translations](docs/rag-vectors.md#what-if-the-passage-query-is-in-english)
found 16 of those 26 targets on the same index.
The abstracts, model weights and large indexes stay out of Git. [License checks](docs/rag-corpus.md)
found conflicting metadata. The [Retraction Watch snapshot](docs/notices.md)
flags 11 withdrawn papers in Atlas. They remain discoverable, and DeepSearch
excludes them from evidence. Coverage is uneven and about half the Atlas works
have no local citation edge. A systematic review needs additional databases
and explicit inclusion criteria.

## Quick start

Use this setup for **private DeepSearch**. [Public search](#run-the-public-demo) needs neither provider key.

### 1. Backend

```bash
cd backend
[ -f .env ] || cp .env.example .env
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,multilingual]"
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

Generate separate random secrets locally and keep them out of Git.
Use the same random service token for `RESEARCH_BACKEND_TOKEN` in the frontend
and `ABUNDANCE_INTERNAL_API_TOKEN` in the backend.

### Production requirements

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
On a busy machine, `--browser-workers 1` runs the same Playwright tests
sequentially with the original timeouts.

The full run creates a temporary PostgreSQL cluster on a private Unix socket,
executes 1,560 ranked searches on the bundled catalog, rebuilds the browser
fixtures, checks the production site in Chrome at desktop
and phone widths and exercises login and streaming with a local fixture.
It then starts the installed Python package and standalone Next.js build as
two processes. It also checks the Compose configuration when Docker is
available. Direct pushes use local checks. The [GitHub workflow](.github/workflows/ci.yml)
is available for pull requests and manual runs.

The tests cover graph topology, partial retrieval failures, PostgreSQL checkpoints,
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
