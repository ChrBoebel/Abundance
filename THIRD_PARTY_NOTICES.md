# Third-Party Notices

Abundance includes software adapted from the following open-source project.

## LangChain Open Deep Research

- Project: `langchain-ai/open_deep_research`
- Repository: https://github.com/langchain-ai/open_deep_research
- Baseline used by the original Abundance backend: commit
  `7bbed5e4c5bbc854dcd6a43e5e4d754a739e83b7`
- License: MIT
- Original copyright: Copyright (c) 2025 LangChain

The MIT license text that applies to the adapted portions is included in the
repository-level `LICENSE` file.

Abundance has subsequently added and changed, among other areas, its web
application, authentication and session handling, streaming API integration,
model routing, academic search integrations, reliability handling, product
design, and evidence-oriented research workflow.

This notice is intended to preserve the provenance of the open-source
foundation while keeping the actively maintained Abundance application and
its modifications clearly identified.

## Academic metadata and optional local models

The [OpenAlex metadata](https://help.openalex.org/data/licenses/) in the
sample and its browser subset is available under CC0. The [data card](docs/dataset.md)
records the source, transformation and limits of this selection. Linked
publications have their own rights and licenses.

The [multilingual encoder](https://huggingface.co/intfloat/multilingual-e5-small)
and [German to English translation model](https://huggingface.co/Helsinki-NLP/opus-mt-de-en)
are optional local downloads. The translation code uses
[Xenova’s ONNX conversion](https://huggingface.co/Xenova/opus-mt-de-en/tree/399dfd68706739fffd503f876093e455ae268a06).
The repository contains no model weights. See the [installation notes](docs/search.md)
for exact artifacts, opt-in downloads and integrity checks.
