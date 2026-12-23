import { describe, expect, it } from 'vitest'
import { blankNote, compareNotes, matrixCsv, readNote, type MatrixRow, type Note } from './matrix'

function row(id: string, changes: Partial<Note>): MatrixRow {
  return {
    paper: {
      id,
      title: 'Studie ' + id,
      authors: ['L. Meier'],
      year: 2020,
      venue: '',
      doi: '',
      url: 'https://openalex.org/' + id,
      citations: 0,
      field: '',
      references: [],
      openAccess: null,
      source: 'OpenAlex',
      keywords: [],
    },
    note: { ...blankNote, claim: 'These A', measure: 'Zeit in s', result: 'Befund', ...changes },
  }
}

describe('Evidenzmatrix', () => {
  const support = row('W1', { stance: 'supports' })
  const opposition = row('W2', { stance: 'opposes' })

  it('groups opposing assessments with matching claims and measures', () => {
    const { conflicts, highlighted } = compareNotes([
      support,
      row('W3', { stance: 'mixed' }),
      opposition,
      row('W4', { stance: 'supports', claim: ' These  A  ', measure: 'Zeit in s ' }),
    ])
    expect(conflicts).toEqual([{ claim: 'These A', measure: 'Zeit in s', supports: [1, 4], opposes: [3] }])
    expect([...highlighted].sort()).toEqual([1, 3, 4])
  })

  it('avoids inferring disagreements from result text, incomplete rows or different units', () => {
    const differences: Partial<Note>[] = [
      { result: '  ' },
      { measure: '' },
      { measure: 'Zeit in S' },
      { claim: 'These B' },
      { claim: '' },
      { stance: 'unclear' },
      { stance: 'mixed' },
      { stance: 'supports' },
      { stance: '', result: 'Widerspricht der These' },
    ]
    for (const change of differences) {
      expect(compareNotes([support, row('W2', { stance: 'opposes', ...change })]).conflicts).toEqual([])
    }
  })

  it('surfaces only explicit research questions with their source row', () => {
    expect(compareNotes([support, row('W3', { gap: ' Langzeitwirkung? ' })]).gaps).toEqual([
      { row: 2, text: 'Langzeitwirkung?' },
    ])
    expect(compareNotes([row('W4', blankNote)]).gaps).toEqual([])
  })

  it('validates stored note types and known stances', () => {
    expect(readNote(null)).toEqual(blankNote)
    expect(readNote(JSON.stringify(support.note))).toEqual(support.note)
    expect(() => readNote('invalid')).toThrow()
    expect(() => readNote(JSON.stringify({ ...blankNote, result: 3 }))).toThrow()
    expect(() => readNote(JSON.stringify({ ...blankNote, stance: 'constructor' }))).toThrow()
  })

  it('exports Unicode and multiline cells, flags disagreements and escapes spreadsheet formulas', () => {
    const edited = row('W2', { stance: 'opposes', gap: '  =1+1', result: 'Änderung; "klein"\nSeite 4' })
    edited.paper.title = '@SUM(A1)'
    const csv = matrixCsv([support, edited])
    expect(csv.startsWith('\uFEFF"Nr.";"Titel"')).toBe(true)
    expect(csv).toContain('"Änderung; ""klein""\nSeite 4"')
    expect(csv).toContain('"\'  =1+1"')
    expect(csv).toContain('"\'@SUM(A1)"')
    expect(csv.match(/"Prüfen"/g)).toHaveLength(2)
    expect(csv).toContain('Widerspricht der These')
  })
})
