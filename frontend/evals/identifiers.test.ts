/** Replay against the local archive or catalog only when the corresponding flag is set. */
import { createReadStream } from 'node:fs'
import { createInterface } from 'node:readline'
import { expect, it, vi } from 'vitest'
import { catalogIdentifiers } from '../lib/catalog-query'
import { researchCatalog } from '../lib/lesepfad'
import { bareDoi } from '../lib/doi'
import { cleanMetadata } from '../lib/publication'
import sample from '../lib/sample.json'
import type { Paper } from '../lib/scholar'

const examples = [
  'W2919115771',
  'W2626778328',
  'W2064675550',
  'W2911964244',
  'W4239510810',
  'W2296319761',
  'W4225414052',
  'W2752782242',
  'W3111162498',
  'W2152195021',
  'W4390874575',
  'W4211007335',
].map((id) => sample.find((p) => p.id === id)!)

it('pins the diagnostic set to twelve publications in the shipped sample', () => {
  expect(new Set(examples.map((p) => p.doi)).size).toBe(12)
  expect(examples.every((p) => p.title && p.doi && p.id)).toBe(true)
})

if (process.env.AUDIT_IDENTIFIERS === '1') {
  it('round-trips full catalog identifiers inside German questions without network calls', async () => {
    const path = new URL('../../backend/data/extended.jsonl', import.meta.url)
    const lines = createInterface({ input: createReadStream(path), crlfDelay: Infinity })
    const counts = { works: 0, noDoi: 0, rejected: 0, accepted: 0, failures: 0 }
    const matches = (q: string, target: string) => {
      const keys = catalogIdentifiers(q)
      return q.length <= 256 && keys.length === 1 && (keys[0] === target || bareDoi(keys[0]) === target)
    }
    for await (const line of lines) {
      const row = JSON.parse(line) as Paper
      counts.works++
      if (!matches('Was besagt die Studie ' + row.id + '?', row.id)) counts.failures++
      if (!row.doi) counts.noDoi++
      else if (!bareDoi(row.doi)) {
        counts.rejected++
        const cleaned = cleanMetadata(row)
        if (cleaned.doi || !cleaned.doiWarning || cleaned.url !== 'https://openalex.org/' + row.id)
          counts.failures++
      } else {
        counts.accepted++
        if (!matches('Was besagt die Studie mit DOI ' + row.doi + '?', row.doi)) counts.failures++
        if (!matches('Siehe: ' + row.url + '?utm_source=ref', row.doi)) counts.failures++
      }
    }
    console.log(counts)
    expect(counts).toEqual({ works: 603095, noDoi: 64975, rejected: 24, accepted: 538096, failures: 0 })
  }, 120000)
}

for (const [value, size] of [
  [process.env.IDENTIFIER_CATALOG_PORT, 603095],
  [process.env.IDENTIFIER_ATLAS_PORT, 6808154],
] as const) {
  if (!value) continue
  it(`finds the intended work among ${size} through the actual reading-list workflow`, async () => {
    const port = Number(value)
    if (!Number.isInteger(port) || port < 1 || port > 65535) throw Error('Invalid local port')
    const get = globalThis.fetch
    vi.stubGlobal('fetch', (path: string, init?: RequestInit) => {
      if (!path.startsWith('/api/scholar?')) throw Error('Unexpected non-catalog request')
      return get('http://127.0.0.1:' + port + path, { ...init, redirect: 'error' })
    })
    try {
      const signal = AbortSignal.timeout(180000)
      const hits = { doi: 0, id: 0, title: 0 }
      for (const paper of examples) {
        const questions = {
          doi: 'Was besagt die Studie mit DOI ' + paper.doi + '?',
          id: 'Was besagt die Studie ' + paper.id + '?',
          title: 'Wie hat „' + paper.title + '“ die Forschung zu KI beeinflusst?',
        }
        for (const key of ['doi', 'id', 'title'] as const) {
          const data = await researchCatalog(questions[key], signal, () => {})
          expect(data.size).toBe(size)
          expect(data.preview).toBe(false)
          if (key !== 'title') expect(data.papers.map((p) => p.id)).toEqual([paper.id])
          if (data.papers.some((p) => p.id === paper.id)) hits[key]++
        }
      }
      console.log(hits)
      expect(hits).toEqual({ doi: 12, id: 12, title: 12 })
    } finally {
      vi.unstubAllGlobals()
    }
  }, 180000)
}
