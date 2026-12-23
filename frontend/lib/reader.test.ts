import { describe, expect, it } from 'vitest'
import { createReader, fileProblem, limits, passages } from './reader'

describe('local PDF retrieval', () => {
  it('retains the page number and literal source spans, including after blank pages', () => {
    const pages = ['', 'Der Fluss ist lang. '.repeat(60) + 'Seine Mündung liegt im Meer.']
    const result = createReader(pages)('Wo liegt die Mündung?')
    expect(result.hits).toHaveLength(1)
    const { page, start, text } = result.hits[0]
    expect(page).toBe(2)
    expect(text).toContain('Mündung')
    expect(text).toBe(pages[1].slice(start, start + text.length))
  })

  it('matches English section headings to German questions', () => {
    const answer = createReader(['Methods and participants', 'Results. Accuracy improved.'])
    expect(answer('Welche Ergebnisse zeigt die Studie?').hits.map((hit) => hit.page)).toEqual([2])
    expect(answer('Welche Methode?').hits.map((hit) => hit.page)).toEqual([1])
  })

  it('uses the previous question on follow-ups and requires a fresh match', () => {
    const answer = createReader(['Risiken von Zucker', 'Risiken von Koffein', 'Koffein und Schlaf'])
    const first = answer('Koffein')
    expect(answer('Und welche Risiken?', first).hits[0].page).toBe(2)
    expect(answer('Welche Risiken?', first).hits[0].page).toBe(1)
    expect(answer('Und Aluminium?', first).hits).toEqual([])
    expect(answer('Was ist das?').hits).toEqual([])
  })

  it('caps passage size and result count even for unbroken text', () => {
    expect(passages(['x'.repeat(2500)]).every((x) => x.text.length <= 480)).toBe(true)
    const answer = createReader(Array(40).fill('Carbon capture.'))
    expect(answer('carbon').hits).toHaveLength(3)
  })

  it('rejects empty, large and unrelated files before parsing', () => {
    const file = { type: '', name: 'Paper.PDF', size: limits.bytes }
    expect(fileProblem(file)).toBe('')
    expect(fileProblem({ ...file, size: limits.bytes + 1 })).toBeTruthy()
    expect(fileProblem({ ...file, size: 0 })).toBeTruthy()
    expect(fileProblem({ ...file, name: 'notes.txt' })).toBeTruthy()
  })
})
