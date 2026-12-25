# Would E5 help the catalog agent on the full Atlas?

In a DeepSearch run, the catalog agent ranks titles with BM25 and SVD. It then
drops every title that shares too few words with the query. This offline test
asks whether local E5 title vectors would add useful works when little remains.

**Decision.** Keep the current DeepSearch catalog agent. Adding E5
found cited papers more often, but the gain over extra BM25 results
and the response time both missed the
[criteria set before the run](https://github.com/ChrBoebel/Abundance/blob/35c7f2364b615185b85ca6c6d75f45c826b49f2f/docs/atlas-citations.md).
This decision applies only to extra title searches by this agent.
[Semantic title search](search.md#multilingual-title-search) and
[passage retrieval](rag-vectors.md) use E5 separately.

## Results on 25 December 2026

The [offline run](quality/atlas-citations.json) used [6,808,154 works](atlas.md)
and sampled 19 or 20 queries per field. Of 500 starting works, 370 came
from outside the previous 603,095-work export. The median starting work
had six distinct citations resolved inside Atlas.

The existing agent returned fewer than three results for **261 of 500**
queries. Only those 261 received extra results. A hit means that at least
one result was cited by the starting work.

| Method | Hits across 500 queries | Hits on the 261 short lists | Extra results | Cited extra results |
| --- | ---: | ---: | ---: | ---: |
| Existing agent | 34 | 5 | 0 | 0 |
| Agent plus E5 | 59 | 30 | 783 | 32 |
| Agent plus BM25 | 48 | 19 | 780 | 16 |

Compared with leaving the short lists unchanged, adding E5 gained
**9.58 percentage points** (paired 95% interval 6.13 to 13.41).
Compared with adding BM25 results, E5 won 15 queries, lost four and
tied 242. The net gain was **4.21 points** (1.15 to 7.66), below the
required five. Both comparisons use all 261 short lists.

The extra E5 search took **1,659 ms at the median** and **2,370 ms at
the 95th percentile**, above the 500 ms limit. The benchmark ran 200
requests with four concurrent workers after eight warm-up requests.
The compressed E5 matrix fit in memory. Load per CPU was 0.42.

Long queries account for many short lists. The agent returned fewer
than three results on 9 of 72 queries with at most six search words,
152 of 313 with seven to twelve and 100 of 115 with more than twelve.
Real planning queries may be shorter. The experiment measures retrieval
of recorded references, leaving the quality of a final answer untested.

## Rules

**Queries.** 500 works, each with its own title as the query and the works it
cites as targets.

- Works are taken in the order of the SHA-256 of `atlas-citations-v1:<work ID>`,
  one per field in turn. A field that runs out is skipped.
- Each cites at least three different works in the Atlas. Works are compared by
  the key that the app uses for DOI, arXiv or OpenAlex IDs. Another record of
  the starting work is not a citation.
- The 780 targets of the [title hints](title-hints.md) are excluded. So are
  titles that are empty for the search, longer than 500 characters or an identifier.

**Arms.** All three skip the starting work, including records with the same key
or the same title words.

| Arm | Results |
| --- | --- |
| A | The unchanged catalog agent with its limit of five works in balanced mode |
| B | A. If A has fewer than three works, up to three new ones from E5 follow |
| C | A. If A has fewer than three works, up to three new ones from BM25 follow |

B and C never displace or repeat a result of A and do not apply its word filter.
C shows whether E5 helps or merely a longer list.

**Measure.** A work counts as a success if its list contains at least one cited
work. B is compared with A and with C on the thin works, those with fewer than
three results in A. The intervals resample these pairs 2,000 times with seed 42.

**Conditions.** E5 is worth a further test only if all of them hold.

1. At least 10% of the works are thin.
2. On thin works, B succeeds at least 5 percentage points more often than A and
   also than C. The lower end of each paired 95% interval is above zero.
3. The additional E5 search has a warm 95th percentile of at most 500 ms with
   four parallel requests. It is measured on 200 of the titles after eight others.

With fewer than 500 works or fewer than 50 thin ones, the verdict is
`inconclusive`. All numbers are still reported.

## Limits

- **A title is not a planned query.** It is often longer, and A requires half of
  up to 16 words to match. The share of thin works is therefore probably higher
  than in real runs. The report splits it by query length.
- **Citations are incomplete labels.** Only references that resolve inside the
  Atlas count. A useful work that was not cited counts as a miss, so the numbers
  compare the arms and do not measure precision.
- The sample gives every field about the same weight. It does not represent the
  Atlas as a whole, or works with fewer than three local citations.
- E5 may have seen some of these titles or citations in training.
- Latency depends on the load of the machine and on whether the E5 copy fits in
  memory. Both are reported and neither relaxes the limit.
- Meeting the conditions would justify a comparison on recorded planned queries.
  It would not justify a change of the default.

## Run

The [script](../backend/evals/atlas_citations.py) needs the finished title index
with SVD and E5 vectors and the local model. It stops if one is missing and
never builds, downloads or contacts a service. From `backend/`:

```bash
export SCHOLAR_DATASET=atlas OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python -m evals.atlas_citations --titles 6808154 > atlas-citations.json
```

Export `SCHOLAR_CACHE_DIR` and `SCHOLAR_E5_DIR` if the index was built with them.
Run it once, alone and after other large jobs. It loads the title index like the
server, including about 3.6 GB for the vector copies. Titles and citations stay
in SQLite and are read as needed. At three seconds per search, 500 agent searches
take 25 minutes and the additions at most 50 more. Progress goes to standard error.

The report holds counts, the seed, versions and checksums of the code and the
catalog. It contains no title, work ID or path. A run is discarded if the code or
the catalog changes meanwhile. The [tests](../backend/tests/test_atlas_citations.py)
use a small synthetic catalog and a stub encoder.
