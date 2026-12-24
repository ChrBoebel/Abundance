# A reading list for a research question

The [catalog planner](../frontend/lib/deepsearch.ts) finds a small set of
papers, follows directed citations and records which queries ran. It uses
local metadata. A paper's title or its position in the citation graph does
not establish a finding. The [private web research workflow](orchestration.md)
is separate and needs an explicit submission before it calls paid providers.

## What the planner does

1. **Preserve the question.** A DOI or OpenAlex identifier, even inside
   a longer question, takes one lexical lookup per distinct key. The
   planner accepts up to three. A quoted phrase reserves a lexical pass.
   When a quoted title appears inside a question, remaining passes can
   explore the context. Whole-title matches take priority over partial
   phrase hits. For other text, use up to three search passes.
   When E5 is available, a semantic pass uses the original question. A
   German language hint and an enabled [local Marian model](search.md#local-german-query-translation)
   allow an English pass. The last hybrid search reuses up to 16 distinct
   keywords from the actual translation. It preserves distinctive tokens
   such as ChatGPT and CO2 from the question. If translation fails, it
   uses a short bilingual glossary or the original terms. There is no
   extra model call. Without a translated pass the remaining budget can
   cover lexical matching. The standalone sample matches every term and
   can search individual topics separately.
2. **Combine rankings.** Admit up to twelve results per pass. Check record
   shape, exclude titles marked as withdrawn or retracted, and deduplicate
   by DOI or work ID within each list. Sum `weight / (10 + rank)` using
   one-based ranks. The translated E5 pass has weight two. Without it,
   original E5 has weight two. Two identical semantic queries count once.
   Other passes have weight one. For two or
   three recognized topics, double the score if the title matches every
   topic. Return at most six starting points. The weight is a retrieval
   heuristic, never a confidence score.
3. **Trace actual links.** Fetch citation details for the first three works.
   Prefer links within the list. For nearby works use shared title words
   and field as tie breakers among actual references and citing works.
   Keep up to four directed edges. A similar title alone cannot create a
   citation. The [local graph has gaps](field-coverage.md).
4. **Report limits.** The client issues at most two requests at once, seven
   in total including catalog statistics. It rejects a sample response
   during a full-index search and identifies partial results. A cancellation
   aborts in-flight requests and suppresses further batches. Markdown
   contains the queries and directed links. RIS and BibTeX include distinct
   list and graph works.

## Can a question point to a specific paper?

A diagnostic check used 12 works from the sample on the 603,095-work
catalog. Before identifier extraction, direct DOI and OpenAlex lookups
each placed all 12 intended works first. In a German sentence, neither
kind of identifier recovered any of the intended works in the first
six results. The [current planner](../frontend/lib/catalog-query.ts) found
all 12 as a single result for both kinds of embedded identifier. On
questions with a quoted title and surrounding context the count in
the first six rose from 4 to 12, including the
[complete-title ranking change](search.md#quoted-short-titles).

These 12 examples were selected to reproduce observed failure modes.
They cannot estimate general retrieval accuracy. Repeat against a local
Next.js instance with the extended catalog, E5 and translation enabled.

```bash
cd frontend
IDENTIFIER_CATALOG_PORT=4290 npx vitest run evals/identifiers.test.ts
```

## Do both topics appear in the title?

A separate language-model session wrote [24 German questions and their
bilingual word lists](../frontend/evals/two-aspects.json) without seeing the
ranking code or results. We fixed the questions, labels and scoring rules
before measuring either system. Only the German question goes into the
planner. The word lists are exclusively for scoring.

For each query, take the first five titles. One point requires a term from
each of the two aspects in the **same title**. Empty positions and repeated
normalized titles score zero. Both systems searched the
[603,095-work collection](dataset.md#coverage-measured-on-23-december-2026).
The table counts lexical coverage. It does not measure scientific accuracy.

| Method | Matching positions | Questions with at least one match | Separate known-work task |
| --- | ---: | ---: | ---: |
| E5 on the original German question | 13/120 | 10/24 | 9/26 |
| E5 on the local English translation | 42/120 | 15/24 | 13/26 |
| Earlier list with glossary keywords | 42/120 | 15/24 | 12/26 |
| Reading list using translated keywords when available | 48/120 | 17/24 | 14/26 |

Relative to German E5 the current list improved 15 queries and tied nine.
Relative to English E5 it gained one matching title on six queries and
tied 18. Compared with the [earlier list](https://github.com/ChrBoebel/Abundance/blob/ce0414f/frontend/evals/reading-list.json)
there were six gains, 17 ties and one loss. The porosity and thermal
conductivity question lost one matching title. Seven questions still
had no matching title.

**Why keep both languages?** The translation for graph coloring used
“dyeing planar graphs”. A word list can count matches even when the
relationship between topics is wrong, and a publication can address the
question with different terminology. The test is small and the questions
are synthetic. This development set informed the choice of strategy.
Testing with researchers' own questions would be more informative.

## Transfer protocol

A second, independent language-model session received only the names of the
26 OpenAlex fields and the task of writing two German questions per field.
We fixed the [52 questions and bilingual labels](../frontend/evals/held-out.json)
and the planner in the same commit, before inspecting these questions or
running them against the catalog. Use the same scoring rule for all
260 positions. Compare German E5, E5 with an explicit local translation
and the deployed planner's reading list. Keep the planner's language
detection in place and report skipped translations. Retain every question,
including ties, misses and regressions. Use this set only for evaluation.

## Reproduce the result

Run from `frontend/` after `npm ci`. The [offline test](../frontend/evals/aspects.test.ts)
pins the question file by digest and recomputes the scores for the original query,
its English translation and the combined list from the [recorded OpenAlex titles and ordered IDs](../frontend/evals/reading-list.json).
It requires neither model.

```bash
npx vitest run evals/aspects.test.ts
```

For a live comparison, start the extended catalog with both E5 and
[local query translation](search.md#local-german-query-translation), then
start Next.js on port 4290. The optional test allows only the loopback
catalog. It checks all 24 questions plus the [26 fixed target questions](../backend/evals/scholar_de.json).
It fails on incomplete runs. Choose a new output file for every run.

```bash
ASPECT_CATALOG_PORT=4290 ASPECT_OUTPUT=/tmp/reading-list.json \
  npx vitest run evals/aspects.test.ts --silent=false
diff -u evals/reading-list.json /tmp/reading-list.json
```

Repeating the run on the original machine reproduced the ranking IDs and
scores. Refreshed data, other model artifacts and numerical differences can
change the result.
