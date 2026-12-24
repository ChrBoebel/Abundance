# The red thread

The [mark](../frontend/public/abundance-mark.svg) is a lowercase **a** drawn
with a single line. Its [animated counterpart](../frontend/components/Mark.tsx)
and the [Fadenlauf icons](../frontend/components/Icon.tsx) are original SVG
paths. The [social preview](../frontend/app/opengraph-image.png) uses an
image of red cord generated for this project from the mark.

- On the [home page](abundance-scholar.jpg) the thread untangles as the
  reader types. This illustration does not encode a score.
- In the [results](abundance-results.jpg), the arcs to the left connect
  actual citations on the page. A different line follows the selection
  into the reading pane. The written labels give the citation direction.
- The [DeepSearch drawing](abundance-deepsearch.jpg) shows three kinds of
  retrieval joining in a report. A recorded run lists the actual sources,
  including missing results and unverified claims.
- The [example report](abundance-report.jpg) and its [two-page PDF](abundance-report.pdf)
  use the same editorial example. Print styles retain source links.

The screenshots come from [the working application at 7fa4c3f](https://github.com/ChrBoebel/Abundance/commit/7fa4c3f)
at 1440 × 1000 pixels, with 603,095 publications and paid execution disabled.
The count in a new installation depends on the active catalog.
The [design notes](../docs/design.md) cover type, color, motion and keyboard use.

The [24-second tour](abundance-tour-603k.mp4) records the same interface.
The search and selection run in real time. DeepSearch and the answer with
passages replay saved model outputs. The edit adds cuts, camera movements
and a pointer at the recorded click positions. The README uses a
[smaller animation](abundance-tour-603k.webp) and requests a
[still frame](abundance-tour-603k.jpg) when the reader prefers reduced motion.
