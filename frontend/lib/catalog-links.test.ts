import { expect, it, vi } from 'vitest'
import { withPageLinks } from './catalog-links'
import { initial, search, type Paper } from './scholar'
import { isSavedPaper } from './scholar-library'
import sample from './sample.json'

it('keeps outgoing page edges, discards foreign, duplicate and self IDs and preserves source metadata', () => {
  const second: Paper = sample[1]
  const first: Paper = {
    ...sample[0],
    references: [sample[2].id, second.id, second.id, sample[0].id],
  }
  const pages = withPageLinks([first, { ...second, references: [] }])
  expect(pages.map((paper) => paper.links)).toEqual([[second.id], []])
  expect(pages.every((p) => p.references.length === 0 && isSavedPaper(p))).toBe(true)
  expect(isSavedPaper({ ...pages[0], links: [42] })).toBe(false)
  expect(withPageLinks([first])[0].links).toEqual([])
  expect(first.references).toHaveLength(4)
})

it('projects all 1,600 sample edges exactly when the entire sample is in view', () => {
  const projected = withPageLinks(sample)
  expect(projected.flatMap((p) => p.links).length).toBe(1600)
  for (const [i, paper] of projected.entries()) expect(paper.links).toEqual(sample[i].references)
})

it('uses twelve results by default and passes a bounded page size on request', async () => {
  const request = vi.fn(async () => Response.json({ items: [] }))
  vi.stubGlobal('fetch', request)
  try {
    const signal = new AbortController().signal
    await search(initial, 0, signal)
    await search(initial, 36, signal, 36)
    expect(request).toHaveBeenNthCalledWith(1, '/api/scholar?limit=12&offset=0', expect.anything())
    expect(request).toHaveBeenNthCalledWith(2, '/api/scholar?limit=36&offset=36', expect.anything())
    for (const limit of [0, -1, 1.5, 51, Number.NaN]) {
      await expect(search(initial, 0, signal, limit)).rejects.toThrow('1 bis 50')
    }
    expect(request).toHaveBeenCalledTimes(2)
  } finally {
    vi.unstubAllGlobals()
  }
})
