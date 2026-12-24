# Abundance design principles

Abundance should feel like a research tool that someone could use throughout a thesis. The first screen invites exploration. Once a reader has a result, bibliographic detail, the next action and the limits of the evidence take priority.

[![The search field unwinds into a red thread](../assets/abundance-scholar.jpg)](../assets/abundance-scholar.jpg)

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

The [mark](../frontend/public/abundance-mark.svg) draws a lowercase **a** with a single stroke. The stroke continues through the interface as the **Roter Faden**, a visual cue that changes with the reader's task. The [asset notes](../assets/illustration.md) distinguish illustration from data.

| Surface | Meaning of the line |
| --- | --- |
| Search field | A [tangled line](../frontend/components/thread/Tangle.tsx) straightens as the reader types. This is an illustration. Its shape has no relationship to search quality. |
| Results | [Arcs between hits](../frontend/components/scholar/Results.tsx) come from recorded references on that page. Selecting a work highlights its neighbors. The line to the reading pane shows which work is open. |
| Lesepfad | A free search combines several queries. Each citation names both papers and states the direction in words. Reading order is a recommendation. |
| DeepSearch | [Three strands](../frontend/components/thread/Cord.tsx) explain the roles of the catalog, passages and the web. The drawing represents the process. Actual timings and missing results belong to a measured run. |
| Report | Claims have their own links to sources and counterevidence. The reader can inspect a claim without losing their place. |

| Role | Light | Dark | Purpose |
| --- | --- | --- | --- |
| Ink | `#161617` | `#F1F0EE` | Titles, text and high-emphasis controls |
| Secondary text | `#626267` | `#A5A4A8` | Authors, venues and explanations |
| Thread | `#DC2D17` | `#FF5A3F` | Connections, icons and primary actions |
| Emphasis | `#B7220E` | `#FF917E` | Accent text |
| Paper | `#FFFFFF` | `#141415` | Main background |
| Wash | `#F6F5F4` | `#1E1E20` | Grouped controls and explanatory panels |
| Rule | `#E6E5E3` | `#2D2D30` | Decorative separators |

Geist handles questions, labels and controls. Source Serif 4 distinguishes publication titles and reading text. The [US Web Design System typography guide](https://designsystem.digital.gov/components/typography/) informed line lengths and spacing. The [Fadenlauf icons](../frontend/components/Icon.tsx) use a 48-unit drawing grid for the primary tools and simpler 24-unit glyphs for small actions. Icon-only controls have accessible names.

## Interaction and checks

- **Discovery.** Ctrl or Cmd + K and `/` focus search. A DOI or OpenAlex identifier finds a specific paper. The multilingual option appears when the server has the model and its index. Preparing a DeepSearch leaves a draft for review. Only an explicit submission starts paid work.
- **Reading.** On desktop, arrows or `j` and `k` move between hits, and `s` toggles a bookmark when focus is outside a text field. The links “Zitiert” and “Zitiert von” follow references in either direction. A trail keeps previous works within reach.
- **Interpretation.** Use words as well as color for access status, evidence and disagreements. Do not equate citation counts with quality or similar titles with supporting evidence. The test comparison labels its recorded collection and date.
- **Responsive views.** Phones have bottom navigation and a separate publication view. Reduced motion keeps the line legible without animation. A4 export includes sources, limitations and the date.

[![A list of papers and the citations of the selected work](../assets/abundance-results.jpg)](../assets/abundance-results.jpg)

The [browser tests](../frontend/e2e/) use Chrome at 1440 × 900 and 390 × 844. They check navigation, export, persistence, the graph, automated WCAG rules and horizontal overflow. The [WCAG contrast criterion](https://www.w3.org/WAI/WCAG21/Understanding/contrast-minimum.html) sets the target for body text at 4.5:1. Automated checks cannot replace keyboard, assistive-technology and user testing.

[Read the two-page report](../assets/abundance-report.pdf) · [See the report in the browser](../assets/abundance-report.jpg)
