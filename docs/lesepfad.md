# Lesepfad · A reading list for a research question

The [catalog planner](../frontend/lib/lesepfad.ts) finds a small set of
papers, follows directed citations and records which queries ran. It uses
local metadata. A paper's title or its position in the citation graph does
not establish a finding. The [private DeepSearch workflow](orchestration.md)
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
   topic. Select up to six starting points, giving [different works](#two-versions-in-one-reading-list)
   priority over a second version. The weight is a retrieval heuristic,
   never a confidence score.
3. **Trace actual links.** Fetch citation details for the first three works.
   Combine same-page citation IDs with each seed's reference IDs, then
   inspect up to 40 resolved neighbors per direction. Prefer links within
   the list. For nearby works use shared title words
   and field as tie breakers among actual references and citing works.
   Keep up to four directed edges. A similar title alone cannot create a
   citation. The [local graph has gaps](field-coverage.md).
4. **Report limits.** The client issues at most two requests at once, seven
   in total including catalog statistics. It rejects a sample response
   during a full-index search and identifies partial results. A cancellation
   aborts in-flight requests and suppresses further batches. Markdown
   contains the queries and directed links. RIS and BibTeX include distinct
   list and graph works.

### Two versions in one reading list

The Deep Learning example originally led with a [journal perspective](https://www.nature.com/articles/s41583-020-00395-8)
and a [preprint](https://arxiv.org/abs/2004.07580) by the same three authors.
Their titles differ by one word. Their abstracts cover the same material.
Each has its own DOI, so a DOI check alone kept both.

The [selector](../frontend/lib/lesepfad.ts) now saves the second place for
another candidate. In this example, a [paper from 2015](https://doi.org/10.1038/nature14539)
enters the list in sixth place. The first entry keeps its original score,
links and metadata. The catalog still contains both records.

The rule requires a unique pair with two usable DOIs, exactly one with
a recognized preprint prefix. The catalog year and ordered author list
must agree, allowing for missing middle initials. At least two authors
and four distinct content words are required. The titles can differ by
one small grammatical change, such as an optional “then” after an “if”
clause. [Tests](../frontend/lib/lesepfad.test.ts) cover opposing claims,
different numbers, percentage and minus signs, replies and corrections.

Publication notices, ambiguous pairs and titles named in the question
are exempt. Identifiers, quotations and explicit requests for versions
disable this step. If fewer than six other candidates remain, both
records can appear. A preprint can rank above the journal article.
This is a way to vary a short reading list. It cannot establish that
two publications report the same experiment.

### Citation lookup on the full Atlas

The reading list requests `/api/scholar?id=…&related=0`. The proxy forwards
`related=false` to the catalog. This skips three searches for similar works.
Opening a paper directly still includes the recommendations. For twelve
papers from the [Atlas](atlas.md), the reduced responses matched the full
responses after removing the `related` field, including all 182 displayed
references and incoming citations.

Before the change to version selection, a browser test on 25 December
2026 ran “Welche Grundlagen hat Deep Learning?”
ten times against a warm 6,808,154-work index. In the control runs Playwright
removed only the `related=0` parameter. Both versions ran in the same Chrome
session with a 1440 × 900 viewport. The order alternated between pairs.

| Median of five runs | Full details | Citations only |
| --- | ---: | ---: |
| From first detail request to last detail response | 1,369 ms | 106 ms |
| From clicking the button to a visible list | 5,447 ms | 3,960 ms |

All ten runs displayed the same six titles and four citation paths in the
same order. The server was also building passage vectors and running tests.
The times describe one question under that load. The change leaves both
semantic searches and the hybrid search in place.

### When a link looks wrong or goes missing

The [survey](https://openalex.org/W4405114800) cites
[Megatron-LM](https://openalex.org/W2973727699) in the catalog.
Neither end of this link appears among the other work's 40 most cited
neighbors. Searching for `W4405114800 W2973727699` now recovers it from
the survey's reference IDs without another network request. Two works
can still be disconnected in the reading list if they never occur on
the same page and neither receives a detail lookup.

OpenAlex also records a link from [a 1977 work](https://openalex.org/W2164777277)
to [a 2019 work](https://openalex.org/W2970684805). Lesepfad retains the
recorded direction and flags a later year on any displayed target.
Publication dates may refer to different editions. A date discrepancy
alone cannot tell us whether the link is incorrect.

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
They cannot estimate general retrieval accuracy. The same 36 checks
also passed on [Atlas](atlas.md). Repeat against a local Next.js
instance with E5 and translation enabled. Choose the port for the
corresponding catalog.

```bash
cd frontend
IDENTIFIER_CATALOG_PORT=4290 npx vitest run evals/identifiers.test.ts
IDENTIFIER_ATLAS_PORT=4291 npx vitest run evals/identifiers.test.ts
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

## Transfer to 52 new questions

A second, independent language-model session received only the names of the
26 OpenAlex fields and the task of writing two German questions per field.
The [52 questions and bilingual labels](../frontend/evals/held-out.json)
and the planner were [frozen together](https://github.com/ChrBoebel/Abundance/commit/2f9375b1ed0df825fcf5f72f82e98375486ce64c)
before we inspected the questions or ran them against the catalog. The
same rule scores all 260 positions. Topics can recur across sets, for
example minimum wages and employment. This is a test of transfer to new
questions, with only two per field. It cannot rank fields by quality.

| Method | Matching positions | Questions with at least one match | Matching first title |
| --- | ---: | ---: | ---: |
| E5 on the original German question | 15/260 | 9/52 | 5/52 |
| E5 on the local English translation | 40/260 | 20/52 | 9/52 |
| Combined reading list | 47/260 | 22/52 | 15/52 |

All 52 questions triggered translation. Relative to English E5, six
questions gained matching titles, 44 tied and two lost matches (image
recognition and lameness in dairy cows). Only eight queries separated
the methods, so these results are weak evidence of a general advantage.
The larger difference was between the two languages. In 30 questions
the combined list still had zero matches. For example, the first ranked
wheat paper mentions a mungbean–wheat rotation and yield gains but fails
the two exact term lists. The metric misses paraphrases and can count
papers that name both topics without answering the question.

The first attempt returned only one of three planned searches for one
question and stopped before scoring the set. Two complete runs of the
unchanged planner then produced byte-identical [rankings and scores](../frontend/evals/held-out-results.json).
The initial interruption remains unexplained. No incomplete rows were
included in either run.

### The same 52 questions on Atlas

The larger catalog returned at least one title containing terms for both
topics on **30 of 52 questions**, up from **22 of 52**. Ten questions
gained their first match, including the one about grain size and material
hardness. Two lost their only match. One asked how exchange rates affect
consumer prices, the other how treewidth relates to graph coloring.
In total, 22 questions had no matching title in the first five on Atlas.

| Method on 6,808,154 works | Matching positions | Questions with at least one match | Matching first title |
| --- | ---: | ---: | ---: |
| E5 on the original German question | 17/260 | 11/52 | 3/52 |
| E5 on the local English translation | 74/260 | 29/52 | 23/52 |
| Combined reading list | 80/260 | 30/52 | 22/52 |

The [Atlas results](../frontend/evals/atlas-held-out-results.json) use
the same 52 English translations as the smaller catalog. English E5 alone
covered all but one of the questions the combined list covered and had
one more match at rank one. On a [separate test of 26 questions](search.md#fixed-target-test),
English E5 recovered a specific paper less often as the catalog grew.
The two tests reward different outcomes. A new paper that names both
topics can improve coverage while pushing an earlier target out of view.

### What changed after separating versions

We saved the ranked candidate lists for 105 searches on Atlas and ran both
selectors on those same candidates. This included the three example questions,
24 development questions, 26 known targets and 52 transfer questions.
Two lists changed. The first suggestion stayed the same in all 105.

- The Deep Learning example gained a sixth distinct starting point, as
  [described above](#two-versions-in-one-reading-list).
- In `holdout-15`, the [preprint](https://doi.org/10.31234/osf.io/h74a3)
  kept first place. A [journal article](https://doi.org/10.1016/j.jesp.2023.104539)
  with the same title, authors and catalog year left the list. The question
  concerned time pressure and risk taking. No title among the first five
  matched both topics before or after this change.

We then repeated the live catalog comparisons. Only that one row differs
from the [previous 52 Atlas rankings](https://github.com/ChrBoebel/Abundance/blob/4e8004fdcaa00e669d5ee20aa90face36cdf5c7c/frontend/evals/atlas-held-out-results.json).
The result remains 80 matching titles across 30 questions. On the smaller
603,095-work catalog both output files stayed byte-identical. These checks
measure changes in selection. They do not measure scientific relevance.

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
catalog. The first command checks all 24 development questions plus the
[26 fixed target questions](../backend/evals/scholar_de.json). The second
uses the 52 transfer questions. Both fail on incomplete requests. Choose
a new output file for every run.

```bash
ASPECT_CATALOG_PORT=4290 ASPECT_OUTPUT=/tmp/reading-list.json \
  npx vitest run evals/aspects.test.ts --silent=false
diff -u evals/reading-list.json /tmp/reading-list.json

HELD_OUT_CATALOG_PORT=4290 HELD_OUT_OUTPUT=/tmp/held-out-results.json \
  npx vitest run evals/aspects.test.ts --silent=false
diff -u evals/held-out-results.json /tmp/held-out-results.json
```

For the same 52 questions on Atlas, point a local Next.js instance at
the [full index](atlas.md#search-the-larger-export) with both models
enabled. The test checks the catalog size and every translation before
saving the results.

```bash
HELD_OUT_ATLAS_PORT=4291 HELD_OUT_ATLAS_OUTPUT=/tmp/atlas-held-out-results.json \
  npx vitest run evals/aspects.test.ts --silent=false
diff -u evals/atlas-held-out-results.json /tmp/atlas-held-out-results.json
```

Repeating the run on the original machine reproduced the ranking IDs and
scores. Refreshed data, other model artifacts and numerical differences can
change the result.
