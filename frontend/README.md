# Abundance web application

Next.js 16 and React 19. The German interface combines a public academic
catalog, editorial examples and an optional private workspace.

## Public demo

With Node.js 22.13+ and npm installed, run the following from `frontend/`.

```bash
npm ci
npm run dev
```

Open [localhost:4290](http://localhost:4290/). With `RESEARCH_BACKEND_URL`
unset, the app looks for a [local catalog](../backend/README.md#local-catalog)
at `http://127.0.0.1:8000`. If it cannot reach one, the app labels and uses
the bundled 1,008-work selection. Set `RESEARCH_BACKEND_URL` to keep searches
on a specific catalog, even on localhost. An outage then shows an error
with a retry option in the results and citation network.

The bundled selection matches all input terms as substrings.
It supports local library and citation browsing. Semantic search and saved
search monitoring require a compatible backend.

The [red thread](../docs/design.md) ties the search field to a two-pane
reading view. [Fadenlauf icons](components/Icon.tsx) identify the tools.
The [Lesepfad planner](lib/lesepfad.ts) runs several searches against the
same catalog and follows recorded citation edges. The separate DeepSearch
page can pass an editable draft to a private workspace. In the public
demo the only search it starts is a free Lesepfad.

The [search comparison](components/scholar/SearchComparison.tsx) replays
recorded test results and labels even when a smaller collection is active.
Run `node scripts/sample.mjs` to rebuild both frontend fixtures from the
versioned backend files. Test the changes with `npm test` and review the diff.

### Data boundaries

- Local queries reach the Next.js server and can appear in the browser's
  history. Selecting the external Crossref service sends the search directly
  to that provider.
- The library, matrix and saved searches use browser storage. Clearing site
  data removes them. Removing a bookmark leaves its study notes available
  when added again. Export references as BibTeX or RIS and notes as CSV.
- The [PDF reader](components/scholar/Reader.tsx) loads PDF.js on demand and
  retrieves short passages with page numbers. Text stays in this tab. The
  reader accepts text PDFs up to 20 MiB, 300 pages and 1.5 million characters.
  Image-only scans need OCR before import.
- The workspace can receive a draft via the URL fragment. It waits for the
  user to submit the question before contacting research providers.

## Private workspace responsibilities

- protect the workspace with an encrypted, HTTP-only session
- enforce same-origin requests and distributed abuse limits
- proxy the backend SSE body without process-local job state
- propagate browser cancellation to the research API
- render model-controlled Markdown without trusting raw HTML
- load persisted history from the API and store visibility preferences locally.

## Environment

The three example reports use fixed editorial datasets. Private research and history require a session.
Hiding a run is reversible on this browser and leaves the server copy intact.
This is a shared workspace. The browser also retains up to 50 completed local
reports and questions across sign-outs. Avoid using it for sensitive material
on shared devices.

In **Rechercheprotokoll**, the reader can inspect [individual citation checks](../docs/orchestration.md#inspect-individual-citations)
from the authenticated stream or the server history. The browser excludes
these rows from local storage, print, Markdown and public links. To enable
them, set `RESEARCH_BACKEND_TOKEN` to match the backend service token and
leave the backend verifier enabled. The [component evaluation](../docs/verification.md)
records how the default setting was chosen. Historical reports with only
aggregate counts continue to display those counts.

For a dedicated public catalog with no sign-in, set `ABUNDANCE_CATALOG_ONLY=1`.
Then `/api/health` checks the real catalog size. Otherwise it checks research
provider readiness. The static fallback alone never satisfies these probes.

Set the following for local development.

- `RESEARCH_BACKEND_URL=http://127.0.0.1:8000`
- `SESSION_SECRET` with at least 32 characters
- `APP_PASSWORD` with at least 12 characters

Production adds the following requirements.

- `RESEARCH_BACKEND_TOKEN` matching the backend service token
- `UPSTASH_REDIS_REST_URL`
- `UPSTASH_REDIS_REST_TOKEN`
- `RATE_LIMIT_KEY_SECRET` independent of the session secret.

In production, login and paid research require a successful check of the
shared rate limit. Missing configuration or the SDK's timeout response
returns 503. A reached limit returns 429 with `Retry-After`. The client
can also raise a transport error. That prevents the operation as well.
Development without a shared store uses a bounded in-process limiter.

## Run and verify

```bash
[ -f .env ] || cp .env.example .env
npm ci
npm run dev

npm test
npm run lint
npm run typecheck
npm run build
npm run test:e2e
node scripts/workspace-smoke.mjs
node scripts/workspace-smoke.mjs --standalone
npm audit --audit-level=high
```

The Playwright tests use installed Google Chrome with desktop and mobile
viewports. They start a standalone production build on port 4292. Set
`E2E_BASE_URL` to test an existing server instead.

The [workspace smoke test](scripts/workspace-smoke.mjs) uses a temporary
server, random credentials and a local SSE fixture. It exercises browser
login, report comparison, draft reset and logout without sending a paid
request. Run it in both modes.

- The development server uses substitute fonts. It checks early typing on
  a separate page after the main flow because hot reload can refresh other tabs.
- With `--standalone`, the script runs a copy of the production build and
  checks that opening a second tab leaves the first draft intact. Its
  [Upstash fixture](scripts/upstash-fixture.mjs) confirms that the app
  called the login, research and reset operations on loopback. It simulates
  the SDK responses without running Redis or connecting to a provider.

Behind a reverse proxy set `APP_ORIGIN` to the exact browser origin, including
the scheme and any non-default port, with no trailing slash. This also supplies
the base URL for social preview images.

## Main routes

- `/` — discover literature, browse fields or run a search
- `/lesepfad?q=…` — public reading list, citation paths and reference exports
- `/deepsearch` — recordings and an editable question for paid joint research
- `/?view=library`, `/?view=matrix`, `/?view=alerts` — personal study tools
- `/api/scholar` — GET proxy for search, publication detail and coverage
- `/analyse` — editorial examples, also available at `/analyse?thema=hybrid` and `/analyse?thema=service`
- `/workspace` — protected research workspace with citation-based source groups
- `/shared/[token]` — read-only capability report
- `/login` — password login
- `/api/research-runs/stream` — authenticated POST/SSE proxy
- `/api/health` — frontend/backend health projection.
