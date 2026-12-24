import { expect, test } from '@playwright/test'
import type { Detail, Result } from '../lib/scholar'

test('the result graph carries only direct citations on this page', async ({ request }) => {
  const response = await request.get('/api/scholar?sort=citations&limit=36')
  expect(response.status()).toBe(200)
  const { items }: Result = await response.json()
  expect(items).toHaveLength(36)
  const ids = new Set(items.map((paper) => paper.id))
  for (const paper of items) {
    expect(paper.references).toEqual([])
    expect(paper.links).toBeDefined()
    for (const id of paper.links ?? []) {
      expect(ids.has(id)).toBe(true)
      expect(id).not.toBe(paper.id)
    }
  }
  const source = items.find((paper) => paper.links?.length)
  expect(source).toBeDefined()
  const detail: Detail = await (await request.get('/api/scholar?id=' + source!.id)).json()
  expect(source!.links).toEqual(detail.paper.references.filter((id) => ids.has(id)))
  const single: Result = await (await request.get('/api/scholar?q=' + source!.id)).json()
  expect(single.items[0].links).toEqual([])
  for (const invalid of ['0', '51', '-2', '1.5', 'ten']) {
    expect((await request.get('/api/scholar?limit=' + invalid)).status()).toBe(400)
  }
})
