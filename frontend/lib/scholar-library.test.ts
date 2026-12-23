import { expect, it } from 'vitest'
import { initial } from './scholar'
import { restoreLibrary, isLocalAlert, isSavedPaper } from './scholar-library'
import sample from './sample.json'

const paper = sample[0]
const watch = { query: { ...initial, q: 'attention' }, ids: [], date: '2026-01-01', size: 1008 }

it('retains the first saved copy and restores a valid local library independently', () => {
  const data = JSON.stringify([paper, { ...paper, id: 'W9999' }, null, { ...paper, authors: [{}] }])
  const restored = restoreLibrary({ getItem: (key) => (key === 'abundance.library' ? data : 'bad json') })
  expect(restored).toEqual({ saved: [paper], alerts: [], damaged: true })
  const watches = JSON.stringify([watch, { ...watch, query: { ...watch.query, method: 'crossref' } }])
  expect(restoreLibrary({ getItem: (key) => (key === 'abundance.library' ? '{' : watches) }).alerts).toEqual([
    watch,
  ])
})
it('restores all bundled records and rejects malformed metadata', () => {
  expect(sample.every(isSavedPaper)).toBe(true)
  expect(isSavedPaper({ ...paper, url: 'http://example.org' })).toBe(false)
  expect(isSavedPaper({ ...paper, title: {} })).toBe(false)
  expect(isLocalAlert(watch)).toBe(true)
  expect(isLocalAlert({ ...watch, query: { ...watch.query, method: 'crossref' } })).toBe(false)
  expect(isLocalAlert({ ...watch, ids: [4] })).toBe(false)
})
