# Abundance design principles

Abundance should feel like a research tool that someone could use throughout a thesis. The first screen invites exploration. Once a reader has a result, bibliographic detail, the next action and the limits of the evidence take priority.

[![Academic search in daylight](../assets/abundance-scholar.jpg)](../assets/abundance-scholar.jpg)

## From research to interface

| Observation | Product decision |
| --- | --- |
| Researchers interviewed by [Ithaka S+R](https://sr.ithaka.org/publications/making-ai-generative-for-higher-education/) describe concerns about accuracy and responsible use of AI. | Separate retrieval, user interpretation and generated synthesis. Name the source of a judgment and link to the original. Show an unsuccessful model check alongside successful ones. |
| [Semantic Scholar](https://webflow.semanticscholar.org/product) presents citation exploration, filters and a personal library as parts of discovery. | Let readers follow an incoming citation, return to the seed and save the result without losing the query. Break down the entire result set by field and year. |
| [Elicit's review workflow](https://support.elicit.com/en/articles/14759154-systematic-reviews-in-elicit) distinguishes discovery, screening and structured extraction. | Provide a matrix for user-entered study designs, metrics, results, judgments and gaps. Point out possible conflicts for matching claims and metrics. Keep the notes editable. |
| [Crossref's discussion of metadata](https://www.crossref.org/blog/metadata-beyond-discoverability/) connects persistent identifiers and relationships to research infrastructure. | Keep publication IDs and original URLs visible. Deduplicate saved titles by DOI when possible. Offer RIS and BibTeX for use in reference managers. |
| [eLife's publishing redesign](https://elifesciences.org/labs/c8e0dddf/welcome-to-elife-2-0) treats accessibility and usability as publishing concerns. | Give the reader an unobstructed type hierarchy, keyboard-operable controls and print styles. Every visual relationship in the graph also appears as a text list. |

These sources informed the design. The decisions remain hypotheses to test with researchers.

## Identity

The [mark](../frontend/public/abundance-mark.svg) combines an opening book and a four-point star. It appears on the search page, in the report header and as the site icon. Preserve its 48 × 40 view box, including when scaling it to the navigation bar. Use the blue silhouette on a light ground and a lighter version on dark surfaces.

The illustrated lake and ridgelines frame the question on the landing page. Six colored engraving motifs distinguish subject areas. The reader moves to a compact search strip and a quiet results page. The artwork carries no navigation or scientific data. See [asset notes](../assets/illustration.md) for provenance.

| Role | Light | Dark | Purpose |
| --- | --- | --- | --- |
| Ink | `#111F39` | `#F1F5FF` | Titles, text, high-emphasis controls |
| Secondary text | `#56637B` | `#B6C4DF` | Authors, venues, explanations |
| Ultramarine | `#204ED6` | `#9EBAFF` | Links, selected modes, interactive marks |
| Paper | `#FFFFFF` | `#0D1627` | Main background |
| Wash | `#F3F6FC` | `#151F32` | Grouped controls and explanatory panels |
| Rule | `#DFE4EF` | `#303E58` | Decorative separators |

Use Playfair Display for the wordmark, question and selected editorial headings. Inter carries the controls, citations, dense titles and metadata. Numeric summaries use tabular figures. The [US Web Design System typography guide](https://designsystem.digital.gov/components/typography/) informed line lengths and spacing. The [custom symbols](../frontend/components/scholar/Symbol.tsx) share a 24-unit grid with standard Lucide actions. Buttons with icons alone need accessible names.

## Interaction and checks

- **Discovery.** Ctrl or Cmd + K focuses search. Direct DOI and OpenAlex identifiers navigate the index precisely. A question can select the multilingual method. The method is always visible and can be changed.
- **Reading.** The source remains one click from each result. A graph node has a visible index and an accessible name with the work title and citation direction. Back returns to the previous work. Escape closes the dialog.
- **Interpretation.** Use words as well as color for access status, evidence and disagreements. Do not equate citation counts with quality or similar titles with supporting evidence. The test comparison labels its recorded collection and date.
- **Responsive views.** The right-hand breakdown on desktop collapses on narrow screens. Text fields remain legible on phones. A4 export includes sources, limitations and the date.

[![The results page with filters and a breakdown of the search](../assets/abundance-results.jpg)](../assets/abundance-results.jpg)

The [browser tests](../frontend/e2e/) use Chrome at 1440 × 900 and 390 × 844. They check navigation, export, persistence, the graph, automated WCAG rules and horizontal overflow. The [WCAG contrast criterion](https://www.w3.org/WAI/WCAG21/Understanding/contrast-minimum.html) sets the target for body text at 4.5:1. Automated checks cannot replace keyboard, assistive-technology and user testing.

[Read the two-page report](../assets/abundance-report.pdf) · [See the report in the browser](../assets/abundance-report.jpg)
