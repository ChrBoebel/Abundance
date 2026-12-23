import type { Paper } from './scholar'

export const stances = {
  '': 'Nicht bewertet',
  supports: 'Stützt die These',
  opposes: 'Widerspricht der These',
  mixed: 'Gemischter Befund',
  unclear: 'Unklar',
}

export type Note = {
  claim: string
  design: string
  measure: string
  result: string
  stance: keyof typeof stances
  gap: string
}

export const blankNote: Note = {
  claim: '',
  design: '',
  measure: '',
  result: '',
  stance: '',
  gap: '',
}

export type MatrixRow = { paper: Paper; note: Note }

export function readNote(raw: string | null): Note {
  if (!raw) return blankNote
  const note = JSON.parse(raw)
  if (
    !note ||
    !Object.keys(blankNote).every((field) => typeof note[field] === 'string') ||
    !Object.hasOwn(stances, note.stance)
  ) {
    throw new Error('Ungültige Notiz')
  }
  return note
}

// Preserve case in units and variable names. Never infer a stance from prose.
function normalized(value: string) {
  return value.trim().replace(/\s+/gu, ' ').normalize()
}

export function compareNotes(rows: MatrixRow[]) {
  const groups = new Map<string, { claim: string; measure: string; supports: number[]; opposes: number[] }>()
  const gaps: { text: string; row: number }[] = []
  rows.forEach(({ note }, index) => {
    const row = index + 1
    if (note.gap.trim()) gaps.push({ text: note.gap.trim(), row })
    const claim = normalized(note.claim)
    const measure = normalized(note.measure)
    if (!claim || !measure || !note.result.trim()) return
    if (note.stance !== 'supports' && note.stance !== 'opposes') return
    const key = JSON.stringify([claim, measure])
    if (!groups.has(key)) groups.set(key, { claim, measure, supports: [], opposes: [] })
    groups.get(key)![note.stance].push(row)
  })
  const conflicts = [...groups.values()].filter((g) => g.supports.length && g.opposes.length)
  const highlighted = new Set(conflicts.flatMap((group) => [...group.supports, ...group.opposes]))
  return { conflicts, highlighted, gaps }
}

function csvCell(value: string) {
  // Guard spreadsheet formulas in both bibliographic metadata and user notes.
  const safe = /^\s*[=+@-]/u.test(value) ? "'" + value : value
  return '"' + safe.replaceAll('"', '""') + '"'
}

export function matrixCsv(rows: MatrixRow[]) {
  const { highlighted } = compareNotes(rows)
  const header = [
    'Nr.',
    'Titel',
    'Autoren',
    'Jahr',
    'Publikationsort',
    'DOI',
    'Link',
    'Quelle',
    'ID',
    'These',
    'Messgröße',
    'Studiendesign und Stichprobe',
    'Ergebnis',
    'Einordnung',
    'Möglicher Widerspruch',
    'Mögliche Forschungslücke',
  ]
  const values = rows.map(({ paper, note }, i) => [
    String(i + 1),
    paper.title,
    paper.authors.join(', '),
    String(paper.year || ''),
    paper.venue,
    paper.doi,
    paper.url,
    paper.source,
    paper.id,
    note.claim,
    note.measure,
    note.design,
    note.result,
    stances[note.stance],
    highlighted.has(i + 1) ? 'Prüfen' : '',
    note.gap,
  ])
  return '\uFEFF' + [header, ...values].map((line) => line.map(csvCell).join(';')).join('\r\n') + '\r\n'
}
