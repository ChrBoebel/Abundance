import type { DiscoveredEvidence, PublicResearchReport, Source } from './types'

export const confidence = { low: 'Niedrig', medium: 'Mittel', high: 'Hoch' }

// A search direction is not a verdict. Classify live sources by their citation
// roles, retaining both roles if the report uses a source on different sides.
export function groupEvidence(report: PublicResearchReport, editorial = false) {
  const cited = new Set(report.claims.flatMap((claim) => claim.evidence_ids))
  const opposed = new Set(
    report.claims.flatMap((claim) => claim.counter_evidence.flatMap((c) => c.evidence_ids)),
  )
  const groups: Record<string, DiscoveredEvidence[]> = {
    supports: [],
    challenges: [],
    context: [],
    both: [],
  }
  for (const item of report.evidence) {
    const role = editorial
      ? item.relation
      : opposed.has(item.id)
        ? cited.has(item.id)
          ? 'both'
          : 'challenges'
        : cited.has(item.id)
          ? 'supports'
          : 'context'
    groups[role].push(item)
  }
  return groups
}

/** Name the passage in the stored corpus text, not a position in the original paper. */
export function passageLabel({ passage }: Pick<Source, 'passage'>) {
  if (!passage) return ''
  const basis = passage.text_basis === 'paraphrase' ? 'Studiennotiz' : 'Abstract'
  return `${basis} · ${passage.document_id} · Zeichen ${passage.start}–${passage.end}`
}

// Escape generated prose so it stays text in downloaded Markdown.
function prose(text: string) {
  return text
    .replace(/([\\`*_{}[\]()<>#!|~])/g, '\\$1')
    .replace(/\s+/g, ' ')
    .trim()
}

export function asMarkdown(report: PublicResearchReport, demo = false) {
  const indices = new Map(report.evidence.map((entry, i) => [entry.id, i + 1]))
  const cite = (ids: string[]) =>
    ids
      .filter((id) => indices.has(id))
      .map((id) => '[' + indices.get(id) + ']')
      .join(' ')
  return [
    '# ' + prose(report.title),
    (demo ? 'Abundance · Beispielanalyse' : 'Abundance') + ' · ' + report.completed_at.slice(0, 10),
    ...report.summary.split(/\n\s*\n/).map(prose),
    '**Konfidenz:** ' + confidence[report.confidence],
    '## Kernaussagen',
    ...report.claims.flatMap((claim) => [
      '### ' + prose(claim.statement) + ' ' + cite(claim.evidence_ids),
      '**Konfidenz:** ' + confidence[claim.confidence],
      ...claim.counter_evidence.map((c) => '**Einwand:** ' + prose(c.summary) + ' ' + cite(c.evidence_ids)),
      ...claim.uncertainty_notes.map((note) => '**Einschränkung:** ' + prose(note)),
    ]),
    '## Offene Fragen',
    ...report.open_questions.flatMap((q) => [
      '### ' + prose(q.question),
      prose(q.why_it_matters),
      prose(q.suggested_next_step || ''),
    ]),
    '## Quellen',
    ...report.evidence.map((e) => {
      const passage = passageLabel(e)
      return (
        cite([e.id]) +
        ' ' +
        prose(e.title) +
        ' — <' +
        new URL(e.url).href +
        '>' +
        (passage && ' · ' + prose(passage))
      )
    }),
    ...(report.evidence.some((e) => e.passage)
      ? [
          'Zeichenpositionen beziehen sich auf den gespeicherten Text im Belegkorpus, nicht auf die Originalpublikation. Das Ende ist nicht eingeschlossen.',
        ]
      : []),
  ].join('\n\n')
}
