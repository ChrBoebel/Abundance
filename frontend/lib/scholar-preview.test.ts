import { expect, it } from 'vitest'
import { previewMatcher } from './scholar-preview'
import sample from './sample.json'

const paper = {
  ...sample[0],
  title: 'A theory of the climate',
  authors: ['Zoë Martin'],
  venue: 'Nature',
  field: 'Environmental Science',
}
it('matches a whole phrase in one field, preserving word boundaries, repetition and order', () => {
  for (const q of [
    '"a theory of the"',
    '„theory of the climate“',
    '“ZOË MARTIN”',
    '"Zoe Martin"',
    '"Environmental science"',
  ]) {
    expect(previewMatcher(q)(paper)).toBe(true)
  }
  for (const q of [
    '""',
    '"theory of climate"',
    '"the climate Zoe"',
    '"the climate climate"',
    '"zoe mart"',
    '"theory OR climate"',
  ]) {
    expect(previewMatcher(q)(paper)).toBe(false)
  }
})
it('looks up DOIs and OpenAlex identifiers without accidentally matching prefixes', () => {
  expect(previewMatcher('doi: ' + paper.doi)(paper)).toBe(true)
  expect(previewMatcher('https://doi.org/' + paper.doi)(paper)).toBe(true)
  expect(previewMatcher('https://openalex.org/' + paper.id.toLowerCase())(paper)).toBe(true)
  expect(previewMatcher(paper.id.slice(0, -1))(paper)).toBe(false)
  expect(previewMatcher(paper.doi.slice(0, -1))(paper)).toBe(false)
})

it('resolves percent-encoded DOI paths without double decoding literal percent signs', () => {
  const work = { ...paper, doi: '10.1234/abc#%25' }
  expect(previewMatcher('https://doi.org/10.1234/abc%23%2525')(work)).toBe(true)
  expect(previewMatcher(work.doi)(work)).toBe(true)
  expect(previewMatcher('https://doi.org/10.1234/%ax')(work)).toBe(false)
})
