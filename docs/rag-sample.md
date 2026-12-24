# Curated evidence sample

The [sample](../backend/data/rag-sample.jsonl) contains 16 short German notes
on research papers and preprints. It is part of the repository, so local retrieval has
something to search immediately after a fresh checkout. The main topics are AI
in software development and hybrid work. Customer service, consulting and
retrieval methods add contrast.

The [local demo](rag-demo.md) uses these notes to answer a question, cite
specific sentences or decline when a retrieved passage misses the outcome.

Each note paraphrases one primary study in our own words. It states the
setting, the measured outcome with its unit, and the limits of the result.
The bibliographic catalogs remain separate and contain no text from this file.

## Format

The file is UTF-8 JSONL with one document per line and exactly eight fields.

| Field | Content |
| --- | --- |
| `id` | Stable identifier with the prefix `note-` |
| `title` | Original title of the study |
| `url` | DOI or arXiv page of the study |
| `year` | Year of the linked version, or first release for the NBER paper |
| `authors` | Names as printed in the publication record |
| `field` | OpenAlex field name, assigned by hand |
| `license` | `original-note`, which refers to our text and grants no rights to the study |
| `text` | German paraphrase, at most 8,000 characters |

## Where the statements come from

The sources were checked on 24 December 2026. Page numbers count PDF pages in
the version named here. Publisher metadata came from Crossref or the DOI
registry.

| Note | Version read | Location of the main statements |
| --- | --- | --- |
| `note-peng-2023` | [arXiv 2302.06590](https://arxiv.org/pdf/2302.06590) | Design p. 3, times p. 5, success rate p. 6, self-estimates p. 7, scope pp. 7–8 |
| `note-becker-2025` | [arXiv 2507.09089](https://arxiv.org/pdf/2507.09089) | Results pp. 1–2, scope p. 3, caveats p. 12 |
| `note-cui-2025` | [Working paper, February 2025](https://economics.mit.edu/sites/default/files/inline-files/draft_copilot_experiments.pdf) | Sample p. 1, estimates p. 2, seniority and power p. 3, builds p. 11 |
| `note-perry-2023` | [arXiv 2211.03622](https://arxiv.org/pdf/2211.03622) | Sample p. 3, overall result p. 5, SQL and C tasks p. 7, limits p. 12 |
| `note-barke-2022` | [arXiv 2206.15000](https://arxiv.org/pdf/2206.15000) | Two modes pp. 1–2, participants p. 4, limits pp. 23–24 |
| `note-jimenez-2024` | [arXiv 2310.06770](https://arxiv.org/pdf/2310.06770) | Dataset p. 1, context length p. 5, resolved issues p. 6, limits p. 10 |
| `note-liu-2023` | [arXiv 2307.03172](https://arxiv.org/pdf/2307.03172) | Retrieval case study p. 3, position effect p. 5 |
| `note-lewis-2020` | [arXiv 2005.11401](https://arxiv.org/pdf/2005.11401) | Index p. 4, scores and human ratings p. 6, index replacement p. 8 |
| `note-bloom-2024` | [Nature article](https://www.nature.com/articles/s41586-024-07500-2.pdf) | Results pp. 1–2, code equivalence test p. 8 |
| `note-yang-2021` | [Nature Human Behaviour](https://www.nature.com/articles/s41562-021-01196-4) | Abstract only |
| `note-brucks-2022` | [Nature](https://www.nature.com/articles/s41586-022-04643-y) | Abstract only |
| `note-gibbs-2023` | [Journal abstract](https://ideas.repec.org/a/ucp/jpemic/doi10.1086-721803.html) and [2021 working paper](https://bfi.uchicago.edu/wp-content/uploads/2021/05/BFI_WP_2021-56.pdf) | Journal abstract, then working paper pp. 2–4 for period and children |
| `note-emanuel-2023` | [Record of NBER paper 31880](https://ideas.repec.org/p/nbr/nberwo/31880.html) | Abstract of the revised version only |
| `note-brynjolfsson-2025` | [arXiv 2304.11771](https://arxiv.org/pdf/2304.11771) and the [journal abstract](https://doi.org/10.1093/qje/qjae044) | Sample p. 1, tenure and outages pp. 3–4, lowest quintile p. 20, limits p. 35 |
| `note-zhang-2026` | [Record of the journal article](https://ideas.repec.org/a/inm/ormnsc/v72y2026i1p73-95.html) | Abstract only |
| `note-dellacqua-2023` | [Working paper, September 2023](https://mitsloan.mit.edu/sites/default/files/2023-10/SSRN-id4573321.pdf) | Results p. 4, two task groups p. 10, correct answers p. 18 |

Three sources deserve extra care.

- **SWE-bench.** The current arXiv version reports 1.96% for Claude 2 in the
  text and 1.97% in Table 5. The table also lists Claude 3 Opus at 3.79%. The
  note uses the figure from the original evaluation and says so.
- **Later journal versions.** The studies by [Cui et al.](https://doi.org/10.1287/mnsc.2025.00535)
  and [Dell'Acqua et al.](https://doi.org/10.1287/orsc.2025.21838) have since
  appeared in journals. We could not open those versions. The notes link to
  the working papers and name their dates.
- **Proximity to coworkers.** Drafts of NBER paper 31880 report different
  estimates. The note follows the revised abstract.

## Fixed questions

The [question file](../backend/evals/rag_questions.json) holds 24 German
questions. Eighteen name the notes that should be found. Six are negative
controls on topics the sample does not cover, and their `expected` list is
empty. Every study has at least one question. Three questions expect more than
one study.

The questions and expected notes were written before any retrieval run.
Changing them in response to a score would remove their value as a check. A new
question should be added with a reason, and earlier results then need a rerun.

## Limits

- One author wrote the notes and the questions. Shared vocabulary can make
  retrieval look better than it would on questions from real users.
- Sixteen documents make a high hit rate easy. The questions can expose a
  regression, but they are no independent benchmark.
- The expected lists are judgments. A search may return another related note
  that a reader would still find useful.
- Four notes rest on abstracts. They omit effect sizes that the abstract does
  not report.
- The selection is neither systematic nor balanced. It cannot support a claim
  about the overall state of research.
- Several studies test models from 2020 to 2023. Their rates do not describe
  current systems.

## Check the files

The [offline tests](../backend/tests/test_rag_sample.py) verify the format,
unique studies and the link between questions and notes. They do not open the
sources and cannot confirm a statement.

```bash
cd backend
.venv/bin/python -m pytest tests/test_rag_sample.py -q
```
