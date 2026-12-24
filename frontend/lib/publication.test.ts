import { expect, it } from 'vitest'
import { cleanMetadata, publicationQuestion, publicationWarning, withdrawn } from './publication'
import { bibliography, citation, paperKey } from './scholar'
import sample from './sample.json'

it('normalizes display text while preserving the original citation identifier and content', () => {
  const source = {
    ...sample[0],
    title: 'Nai\u0308ve Bayesian',
    venue: '\u0098The \u009ccryosphere - The cryosphere',
  }
  expect(cleanMetadata(source)).toMatchObject({
    title: 'Naïve Bayesian',
    venue: 'The cryosphere',
    doi: source.doi,
  })
  expect(source.title).toBe('Nai\u0308ve Bayesian')
  expect(cleanMetadata({ ...source, venue: 'Plant science - Reviews' }).venue).toBe('Plant science - Reviews')
})

it('flags apparent withdrawal headings and irreversible corruption for original-source review', () => {
  for (const title of [
    'WITHDRAWN',
    'Withdrawn - Study',
    'Retracted: Research paper',
    'Article RETRACTED due to manipulation',
    'article retracted: Title',
    '[RETRACTED] Study',
    'Notice of Retraction: Study',
    '5PSQ-031 Abstract withdrawn',
    '2SPD-005 Abstract withdrawn',
  ]) {
    expect(withdrawn({ ...sample[0], title })).toBe(true)
  }
  for (const title of [
    'Retracted publications in science',
    'Debendox withdrawn',
    'Influence of retracted misinformation',
  ]) {
    expect(withdrawn({ ...sample[0], title })).toBe(false)
  }
  expect(publicationWarning({ ...sample[0], authors: ['A\uFFFDB'] })).toContain('Zeichen')
})

it('prepares an evidence question with only the bibliographic fields needed to identify the work', () => {
  const paper = {
    ...sample[0],
    title: 'Bäume & Grünflächen bei 30 °C? #1',
    year: 2020,
    doi: '10.1234/abc',
    url: 'https://example.org/private',
    keywords: ['private'],
    authors: ['private'],
  }
  const question = publicationQuestion(paper)
  expect(question).toContain('"Bäume & Grünflächen bei 30 °C? #1" (2020) · DOI 10.1234/abc')
  expect(question).not.toContain('private')
  expect(question).toMatch(/Methoden.*gemessen.*Ergebnissen.*Grenzen.*unabhängige.*widerlegen/)
})

it('keeps untrusted titles quoted on one line and omits invalid identifiers', () => {
  const paper = {
    title: 'A"\r\n\u202eB\ud800\u0000C',
    year: 0,
    doi: '10.1234/abc\nFake',
  }
  expect(publicationQuestion(paper).split('\n')[0]).toBe('Publikation "A\\" B C"')
  expect(publicationQuestion({ ...paper, title: '\u202e\n' })).toBe('')
  const long = publicationQuestion({ ...paper, title: 'a'.repeat(511) + '🌳'.repeat(5000) })
  expect(long).toContain('…')
  expect(long.length).toBeLessThan(1000)
  expect(decodeURIComponent(encodeURIComponent(long))).toBe(long)
})

it('falls back to the real OpenAlex ID instead of exporting a broken DOI', () => {
  for (const doi of [
    '10.1234/x">https://dx.doi.org/10.1234/x</a',
    '10.1234/work</a></p',
    '10.1234/https://doi.org/10.1234/work',
    '10.1234/ab\u0007cd',
    '10.1234/ab\\t',
  ]) {
    const source = { ...sample[0], doi, url: 'https://doi.org/' + encodeURIComponent(doi) }
    const clean = cleanMetadata(source)
    const address = 'https://openalex.org/' + source.id
    expect(clean).toMatchObject({ doi: '', url: address, doiWarning: true })
    expect(publicationWarning(cleanMetadata(clean))).toContain('DOI')
    expect(publicationQuestion(source)).not.toContain('10.1234/')
    expect(paperKey(source)).toBe(source.id)
    for (const paper of [source, clean]) {
      for (const text of [citation(paper), bibliography([paper], 'ris'), bibliography([paper], 'bib')]) {
        expect(text).toContain(address)
        expect(text).not.toContain('10.1234')
      }
    }
  }
})
