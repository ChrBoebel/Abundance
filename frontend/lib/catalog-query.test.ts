import { describe, expect, it } from 'vitest'
import { catalogIdentifiers, quotedPhrases, titleWords } from './catalog-query'
import { planReading, selectPapers } from './deepsearch'
import { previewMatcher } from './scholar-preview'
import sample from './sample.json'

const doi = '10.1038/nature14539'
const id = 'W2919115771'

describe('known work lookup', () => {
  it('uses the DOI or work ID in a natural-language request, never translating it', () => {
    for (const [question, key] of [
      ['Was besagt die Studie mit DOI ' + doi + '?', doi],
      ['DOI: ' + doi, doi],
      ['DOI ' + doi, doi],
      ['Was besagt die Arbeit ' + id + '?', id],
      ['Studie (https://openalex.org/' + id.toLowerCase() + ').', id],
      ['Wofür steht (' + doi + ')?', doi],
      ['Was zeigt „' + doi + '“?', doi],
      [
        'Diese Publikation https://doi.org/10.1038%2Fnature14539?utm_source=feed',
        'https://doi.org/10.1038%2Fnature14539',
      ],
    ]) {
      const plan = planReading(question, { semanticAvailable: true, translationAvailable: true })
      expect(plan, question).toEqual([{ query: key, method: 'lexical' }])
      expect(sample.filter(previewMatcher(key)).map((r) => r.id)).toEqual([id])
    }
  })
  it('does not drop an internal suffix or invent identifiers from unrelated strings', () => {
    for (const key of ['10.1234/abc?', '10.1234/x(42)', '10.1234/#%25', '10.1234/slug.']) {
      expect(catalogIdentifiers(key)).toEqual([key])
    }
    expect(catalogIdentifiers('Was ist (10.1234/test(23))?')).toEqual(['10.1234/test(23)'])
    for (const q of [
      'W3-Projekt Studie',
      'AW123456',
      'W123456x',
      'https://other.example/10.1038/x',
      'Präfix 310.1234/y',
    ]) {
      expect(catalogIdentifiers(q)).toEqual([])
    }
  })
  it('deduplicates resolvers, limits each reading plan and preserves the exact query order', () => {
    const query = 'Vergleiche ' + doi + ', https://doi.org/10.1038/NATURE14539 und W1234567.'
    expect(catalogIdentifiers(query)).toEqual([doi, 'W1234567'])
    expect(planReading(query, { semanticAvailable: false })).toEqual([
      { method: 'lexical', query: doi },
      { method: 'lexical', query: 'W1234567' },
    ])
    expect(() => planReading('W123456 W223456 W323456 W423456', { semanticAvailable: true })).toThrow('drei')
  })
  it('resolves every sample DOI and every full OpenAlex ID in an embedded question', () => {
    for (const item of sample) {
      expect(catalogIdentifiers('Was zeigt die Arbeit ' + item.id + '?')).toEqual([item.id])
      if (item.doi) expect(catalogIdentifiers('Was besagt DOI ' + item.doi + '?')).toEqual([item.doi])
    }
  })
  it('retains the surrounding question when an exact phrase is embedded in it', () => {
    const q = 'Wie hat „Deep learning“ die Forschung zu KI beeinflusst?'
    const plan = planReading(q, { semanticAvailable: true, translationAvailable: true })
    expect(plan).toHaveLength(3)
    expect(plan[0]).toEqual({ method: 'lexical', query: '„Deep learning“' })
    expect(plan[1]).toEqual({ method: 'semantic', query: q })
    expect(quotedPhrases('„a“ oder "b" oder “c”')).toEqual(['„a“', '"b"', '“c”'])
    expect(titleWords('„Naïve Biología“')).toBe(titleWords('nai\u0308ve BIOLOGÍA.'))
  })
})

it('keeps literally registered punctuation while removing only surrounding delimiters', () => {
  for (const value of ['10.1234/abc..', '10.1234/abc]', '10.1234/v(2)', '10.1234/ab<0045:nxy>3.0']) {
    expect(catalogIdentifiers('Was besagt DOI ' + value + '?')).toEqual([value])
  }
  expect(catalogIdentifiers('Siehe (DOI 10.1234/v(2)).')).toEqual(['10.1234/v(2)'])
  expect(catalogIdentifiers('Was besagt die Studie W77663?')).toEqual(['W77663'])
})

it('promotes an exact title in a question while retaining other contextual results', () => {
  const cited = sample.find((paper) => paper.id === id)!
  const context = { ...cited, id: 'W123456', title: 'Deep learning in biology', doi: '10.1234/abc' }
  const result = selectPapers(
    [
      { step: { query: '„Deep learning“', method: 'lexical', found: 2 }, items: [context, cited] },
      { step: { query: 'KI', method: 'semantic', found: 1 }, items: [context] },
    ],
    'Was zeigte „Deep learning“ zur KI?',
  )
  expect(result.papers.map((p) => p.id)).toEqual([id, context.id])
})
