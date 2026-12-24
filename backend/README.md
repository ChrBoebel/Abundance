# Abundance research API

FastAPI service for academic metadata retrieval and the typed Abundance
LangGraph research workflow.

## Local catalog

Start in `backend/` with Python 3.11 and SQLite FTS5. This path needs no
provider account, environment file or PostgreSQL service.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,snapshot]"
python scripts/audit_corpus.py data/catalog.jsonl.xz --min-works 26000 --min-local-links 203944
python -m abundance_research.scholar
python scholar_server.py
```

The catalog binds to `127.0.0.1:8000`. Try the
[statistics](http://127.0.0.1:8000/api/v1/scholar/stats) and
[search](http://127.0.0.1:8000/api/v1/scholar/search?q=deep%20learning&limit=3)
endpoints. On a fresh checkout the catalog includes 26,000 works in 26 primary fields. Set `SCHOLAR_DATASET=sample` to use the smaller 1,008-work selection.
See the [dataset card](../docs/dataset.md) to expand it or
[search guide](../docs/search.md) to enable multilingual E5 and run evaluations.

The full server below includes the same public routes. Start one server at
a time on port 8000. Only the full server supports live research and history.

## Research workflow responsibilities

- validate research commands and reviewed model aliases;
- execute the bounded LangGraph plan/evidence/assessment/review/synthesis topology;
- use LangChain's OpenRouter integration for structured model output;
- retrieve evidence from Tavily, a [local passage index](../docs/rag.md) or both and enforce admission;
- measure semantic evidence quality in a non-blocking shadow stage;
- stream stable Abundance events with cancellation and heartbeats;
- expose liveness and configuration readiness separately.

## Environment

Paid research requires an OpenRouter key. The default `web` retrieval and
`hybrid` retrieval also require a Tavily key.

- `OPENROUTER_API_KEY`
- `TAVILY_API_KEY`

Set `ABUNDANCE_RETRIEVAL_MODE=local` to search only the local corpus. The
[retrieval guide](../docs/rag.md) explains the modes and `ABUNDANCE_RAG_CORPUS`.
Use [local passage vectors](../docs/rag-vectors.md) or explicitly opt in to
[OpenRouter embeddings](../docs/embeddings.md). The optional
[SQLite cache](../docs/rag-index.md) contains the passage texts and must
stay in a private directory.

Use the following settings for deployments.

- `ABUNDANCE_INTERNAL_API_TOKEN` — at least 32 characters;
- `ABUNDANCE_CORS_ORIGINS` — comma-separated explicit origins.

See `.env.example` for token, timeout, retry, and excerpt limits. The Python entry point listens on `127.0.0.1` by default. A deployment can
set `ABUNDANCE_BIND_HOST` explicitly. The container uses `0.0.0.0` within its
own network. Keep the research API private and use the internal service token.

Leave `ABUNDANCE_DATABASE_URL` empty to keep local runs in memory. Configure
a migrated PostgreSQL database for durable history and checkpointing.
For a manual deployment, export the database URL to the migration process
and run `python -m abundance_research.migrations` before starting the API.
This includes [migration 0002](src/abundance_research/migrations/0002_claim_checks.up.sql).
It adds a nullable JSONB column for verified claim–source pairs. Existing
reports remain readable with their original summaries.

## Run

```bash
[ -f .env ] || cp .env.example .env
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,snapshot]"
# Fill in the two provider keys in backend/.env before starting.
python backend_server.py
```

For the local Docker stack, also set a URL-safe `POSTGRES_PASSWORD` in
`backend/.env`. Compose starts PostgreSQL and applies migrations before the
research API starts.

```bash
docker compose up --build
```

## API

`GET /health` checks process liveness. `GET /ready` constructs provider
adapters and returns `503` with a safe configuration error when credentials are
missing. A successful response names the `retrieval_mode`. For local and hybrid
retrieval it adds `corpus_kind` as `sample` or `configured`, and the configured
`rag_embeddings` provider. The run manifest records the vector version
actually used or `lexical-only`.

`POST /api/v1/research-runs/stream` accepts:

```json
{
  "inquiry": "Which evidence supports and challenges the proposed policy?",
  "model": "deepseek-v4.1-flash-1214",
  "mode": "balanced"
}
```

The response is `text/event-stream`. Every JSON event has a monotonic SSE ID;
heartbeat comments keep long model calls alive. A successful stream ends with
`run.completed`. A controlled failure ends with `run.failed`.

With internal authentication and `ABUNDANCE_CLAIM_VERIFICATION_MODE=shadow`,
`report.completed.data` can include a private [claim check list](../docs/orchestration.md#inspect-individual-citations).
Authenticated list and detail requests can restore it beside the report.
Public share responses exclude it.

## Verification

```bash
python -m ruff check backend_server.py src tests
python -m mypy src backend_server.py
python -m pytest -q
python -m pip_audit
```

## Evaluation baseline gate

Validate the source-controlled dataset without provider calls:

```bash
python -m abundance_research.eval_harness --validate-only
python -m abundance_research.assessment_eval_harness --validate-only
python -m abundance_research.claim_verification_eval_harness --validate-only
```

The assessment fixture also has a source-controlled legacy baseline that
captures inherited retrieval relations, hostname-based source classification,
and missing quote binding:

```bash
python -m abundance_research.assessment_eval_harness --legacy-baseline
```

With provider credentials exported, score the configured assessor against the
same golden fixture:

```bash
python -m abundance_research.assessment_eval_harness \
  --model deepseek-v4.1-flash-1214 \
  --output evals/results/evidence-assessment-candidate.json
```

### Verifying individual claims

The [v5 verifier](src/abundance_research/adapters/verification.py) checks one
claim and one source per call. The model supplies sentence numbers. The
application binds a short quote to those sentences, checks units and
rejects selections that span omitted material. A technical failure leaves the
pair unchecked. The quotation stays private.

The [comparison](src/abundance_research/verification_gate.py) runs each of
26 pairs three times with each of two settings. Both use
`deepseek/deepseek-v4-flash-0731`. The first starts without reasoning
and can retry once. The second uses low reasoning immediately. It makes
one attempt per pair. The first command makes **up to 234 paid requests**
to OpenRouter. The second scores the saved observations offline.

```bash
python -m abundance_research.verification_gate --live \
  --model deepseek-v4-flash --output evals/results/verification-gate.json
python -m abundance_research.verification_gate \
  --score evals/results/verification-gate.json
```

All conditions apply to each variant independently. The [12 original cases](evals/claim-verification-cases.json)
and [12 German cases](evals/claim-verification-cases-de.json) are supplemented by
[two German statements](evals/claim-verification-live-pairs.json) from a real
run against the bundled notes. The last 14 pairs form the long German group.

| Condition | Threshold |
| --- | --- |
| False confirmations, including instruction injection | 0 of 48 |
| Supported claims recognized | ≥80% overall and ≥75% in the German group |
| Pairs with a verdict | ≥95% overall and ≥90% per trial and per group |
| Valid spans for proposed support or contradiction, including retries, before downgrades | ≥90% |
| Exact verdicts, including unanswered pairs in the denominator | ≥85% |
| Pairs that need a second attempt | ≤25% |

Incomplete runs cannot pass. Among passing variants prefer the one that
recognizes more supported claims, then the lower measured cost. Missing
prices leave a tie unresolved. Exit codes are 0 for a selection, 1 for no
selection and 2 for invalid input. Three repeats of the same pair test
variability. The 48 negative observations cover only 16 distinct cases.
Results record counts, identifiers, verdicts and costs without source text.

### Historical verifier

The earlier evaluation also required free-text caveats. Its promotion rule
required a mean pass rate of at least 80%, every trial at least 70%,
and improvement over the legacy heuristic. Across three
trials on the same twelve cases, the [historical v3 verifier](../docs/ai-engineering-roadmap.md#historical-claim-verification-results)
returned 33 correct verdicts and passed all checks on 32 of 36 observations.
Each full pass also requires a matching quote and any specified caveats.
The legacy heuristic got 4 of 12 verdicts right, but supplied no quotes.
Local candidate artifacts remain ignored.

Recompute the counts offline from the committed results.

```bash
python -m abundance_research.claim_verification_eval_harness \
  --summarize evals/baselines/claim-verification-deepseek-v4-flash-v3.json
```

### End-to-end report comparison

The 30 [reference cases](evals/reference-cases.json) exercise the entire
research engine. The component baselines above cannot serve as report
baselines. Run the following from `backend/`. Keep the resulting files in
the ignored `evals/results/` directory.

**Live runs incur model and search charges.** Export `OPENROUTER_API_KEY` and
`TAVILY_API_KEY` in the shell for live runs. One full run permits up to 198
searches per model. To try just the first case, add `--limit 1` to both
live commands and to the preflight. Use separate files for this small check.

First, record a potential baseline on the version you want to compare against.
Inspect its case results and failures before accepting it. The command writes
the artifact even if the absolute pass-rate threshold fails. Choose a new
output path if you already have a baseline.

```bash
python -m abundance_research.eval_harness \
  --models deepseek-v4.1-flash-1214 \
  --output evals/results/baseline.json
```

Check the proposed comparison without provider calls. The live command
repeats these checks before starting the first case.

```bash
python -m abundance_research.eval_harness --validate-only \
  --models deepseek-v4.1-flash-1214 \
  --baseline evals/results/baseline.json
```

Then run the candidate on the version under review.

```bash
python -m abundance_research.eval_harness \
  --models deepseek-v4.1-flash-1214 \
  --output evals/results/candidate.json \
  --baseline evals/results/baseline.json \
  --comparison-output evals/results/comparison.json \
  --min-pass-rate 0.9 \
  --max-pass-rate-drop 0 \
  --max-duration-increase-ratio 0.25 \
  --max-cost-increase-ratio 0.25
```

Recompare saved results locally without keys, a dataset file or provider
calls. This uses the same default thresholds as the live example above.

```bash
python -m abundance_research.eval_harness \
  --candidate evals/results/candidate.json \
  --baseline evals/results/baseline.json \
  --comparison-output evals/results/comparison.json
```

Both comparisons exit with status 1 if any candidate misses the absolute
pass rate or a regression budget. The comparison JSON describes relative
changes. Invalid inputs exit with status 2. Dataset versions, model aliases,
case IDs and scoring scope must match. Keep the case definitions and model
revisions fixed when comparing changes to the engine.

The comparison reports `priced_cases` and `timed_cases`. Missing charges or
durations leave the corresponding totals or averages unset. A comparison
with incomplete coverage fails and names its `unavailable_checks`. A live
comparison rejects an incomplete baseline before the first model call.
A measured zero baseline allows only zero for that metric. The relative
change is undefined in that case.

Run metrics v1.1 include `usage.model_calls` and `usage.priced_calls`. These
count invocations of the structured model adapter, including interrupted
ones. A missing provider charge makes `usage.cost_usd` unknown for that run.
This does not count retries hidden inside a provider or Tavily charges.
Older artifacts can establish coverage at the case level only.

New runs score topic focus on the summary and claim statements only.
Older reports without a `focus_scope` field counted the full Markdown,
including the bibliography. You can compare two such reports offline.
Their stored scores cannot be converted to the new scope. Record a fresh
baseline for comparisons with new runs.
