# Where the local citation graph has gaps

In the [extended OpenAlex export](dataset.md#frozen-snapshot-supplement) measured on 23 December 2026, 189,002 of 603,095 works (31.34%) had no local link in either direction. Of those isolated works, 70,335 cited only works outside the export. Adding the cited targets could connect them. The other 118,667 had no recorded references and would need new reference metadata or incoming citations.

## Gaps by field and publication window

The [aggregate CSV](quality/field-coverage.csv) covers all 26 primary fields in three windows. Arts and Humanities through 2019 had the highest isolation rate. Medicine in the same window had the most isolated works and the lowest share of references resolving locally (110,244 of 1,892,399, or 5.83%).

| Selected groups, both DOI statuses | Works | Isolated | Isolated with no references | Isolated with only external targets |
| --- | ---: | ---: | ---: | ---: |
| Arts and Humanities, 1800–2019 | 13,385 | 8,232 (61.50%) | 7,073 | 1,159 |
| Medicine, 1800–2019 | 65,312 | 34,210 (52.38%) | 20,032 | 14,178 |
| Pharmacology, Toxicology and Pharmaceutics, 2024–2026 | 2,228 | 170 (7.63%) | 100 | 70 |

Works without a recorded DOI had higher isolation rates in **all 78 field and window combinations**. Across the export, 51,529 of 64,975 works without a DOI (79.31%) were isolated, compared with 137,473 of 538,120 with a DOI (25.55%). The [selection rules](dataset.md#selection-and-limitations), metadata availability and time available to accrue citations can all affect these comparisons. The audit cannot establish a causal effect of DOI assignment.

Of 3,488,259 directed local links, 2,148,515 stayed within one primary field and 1,339,744 crossed fields (38.41%). Restricting citation traversal to the source field would remove 20,693 of 34,517 local links (59.95%) from Social Sciences in 2020–2023. For retrieval evaluation, report performance separately on isolated works and on works with local links.

## Check citation dates and counts

The [offline audit](../backend/scripts/audit_corpus.py) reports
`citation_diagnostics` for each export. A positive gap means the cited
work has a later publication year than the citing work. Only links with
both endpoints in the export count. The five-year column includes the
ten-year column. The maximum is zero if no target is dated later.

| Export | Local links | Later target | Exactly 1 year | ≥5 years | ≥10 years | Max years | Works above global count |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Sample | 1,600 | 22 | 11 | 0 | 0 | 4 | 0 |
| Compact catalog | 203,944 | 1,961 | 1,336 | 143 | 54 | 42 | 2 |
| API import | 2,235,824 | 13,281 | 7,662 | 2,805 | 1,699 | 97 | 0 |
| API + snapshot | 3,488,259 | 20,563 | 9,400 | 6,424 | 3,686 | 107 | 89 |

The last column counts each work once if its incoming local links exceed
its OpenAlex citation count. The audit skips unknown counts for this
comparison and includes recorded zeros. For example, the compact catalog
lists two works citing `W4281788613`, whose recorded count is zero.

The compact catalog's 42-year gap comes from `W2164777277` (1977)
listing `W2970684805` (2019) as a reference. Such cases warrant a check
of the original publications. Different editions, publication dates or
[snapshot dates](dataset.md#frozen-snapshot-supplement) can contribute
to discrepancies. The audit preserves all links.

Run these commands from `backend/` to reproduce the first two rows.
The [full audit commands](dataset.md#reproduce-the-audit) also cover
the two optional local builds.

```bash
python scripts/audit_corpus.py
python scripts/audit_corpus.py data/catalog.jsonl.xz
```

## Read the CSV

Each field and publication window has two disjoint rows, `doi=present` and `doi=absent`. Each work counts once by its unique OpenAlex ID. Every directed link belongs to its citing work's row. A target anywhere in the export counts as local, even in another window or DOI group. Only aggregate counts and rates are published.

- `works` is the sum of `without_references`, `only_external_references` and `with_local_references`. These count works by their outgoing references. `locally_cited` counts works with at least one incoming local citation and can overlap any of the three.
- `isolated_pct` uses `isolated / works`. Subtract `isolated_without_references` from `isolated` to count isolated works with only external targets. Local isolation is compatible with a positive global citation count.
- `local_reference_pct` uses `local_links / references`, where `references` includes all outbound reference IDs. `local_links` sums `intra_field_links` and `inter_field_links`. `inter_field_pct` uses `inter_field_links / local_links`.

Percentages are rounded to two decimals and blank when the denominator is zero. To combine rows, sum counts before dividing. For example, DOI coverage in a field and window is the number of works in its `present` row divided by the combined number of works in both rows.

## Reproduce offline

Run from `backend/` with Python 3.10+ and the standard library. The [script](../backend/scripts/field_coverage.py) first runs the [corpus audit](dataset.md#reproduce-the-audit) against the sibling manifest, then indexes work IDs, resolves links and reconciles totals. Omit the path to inspect the bundled sample. To check the published CSV, use the extended export with SHA-256 `042d94da4b23a7c3dc450c6f60d3149e2c412273e572181de86af10dca006d9b`.

```bash
python scripts/field_coverage.py data/extended.jsonl | cmp - ../docs/quality/field-coverage.csv
```

The [tests](../backend/tests/test_field_coverage.py) cover forward and reverse file order, repeated incoming citations, window boundaries, missing DOIs, empty denominators, invalid input and the sample totals.
