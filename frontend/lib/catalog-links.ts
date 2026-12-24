import type { Paper } from './scholar'

/** Project outgoing edges onto a single page without copying the complete graph into search results. */
export function withPageLinks(items: Paper[]): Paper[] {
  const ids = new Set(items.map((paper) => paper.id))
  return items.map((paper) => {
    const links = new Set<string>()
    for (const id of paper.references) {
      if (id !== paper.id && ids.has(id)) links.add(id)
    }
    return { ...paper, references: [], links: [...links] }
  })
}
