import { noticeCheckText, noticeLine } from './notices'
import type { ClaimVerdict, DiscoveredEvidence, PublicClaim, PublicResearchReport, Source } from './types'

export const confidence = { low: 'Niedrig', medium: 'Mittel', high: 'Hoch' }

export const verdictNames: Record<ClaimVerdict, string> = {
  supports: 'Durch die Quelle gestützt',
  contradicts: 'Quelle widerspricht',
  insufficient: 'Beleg reicht nicht aus',
  unverifiable: 'Nicht prüfbar',
  not_checked: 'Ohne Prüfergebnis',
}

/** What a verdict and a matched quote mean. Nobody has checked them by hand. */
export const verdictNote =
  '„Gestützt“ ist ein KI-Urteil, keine Prüfung durch Menschen. Der Beleg kann auch nur einen Teil der Aussage betreffen.'

// Reports from before the joint search and the examples carry no verdict at all.
const isJudged = (report: PublicResearchReport) => report.claims.some((claim) => claim.verdict)

// A search direction is not a verdict. Classify live sources by their citation
// roles, retaining both roles if the report uses a source on different sides.
// In a judged report, only a confirmed claim turns a citation into support, and an
// unchecked objection does not count as one. The group `unconfirmed` holds sources
// that are cited without any confirmation.
export function groupEvidence(report: PublicResearchReport, editorial = false) {
  const judged = !editorial && isJudged(report)
  const citedBy = (claims: PublicClaim[]) => new Set(claims.flatMap((claim) => claim.evidence_ids))
  const cited = citedBy(report.claims)
  const objections = report.claims.flatMap((claim) => claim.counter_evidence)
  const backing = judged ? citedBy(report.claims.filter((claim) => claim.verdict === 'supports')) : cited
  const opposing = judged ? objections.filter((c) => c.verdict !== 'not_checked') : objections
  const opposed = new Set(opposing.flatMap((c) => c.evidence_ids))
  if (judged) for (const id of objections.flatMap((c) => c.evidence_ids)) cited.add(id)
  const groups: Record<string, DiscoveredEvidence[]> = {
    supports: [],
    challenges: [],
    context: [],
    both: [],
    ...(judged ? { unconfirmed: [] } : {}),
  }
  for (const item of report.evidence) {
    const role = editorial
      ? item.relation
      : opposed.has(item.id)
        ? backing.has(item.id)
          ? 'both'
          : 'challenges'
        : backing.has(item.id)
          ? 'supports'
          : cited.has(item.id)
            ? 'unconfirmed'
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

/** Keep confirmed claims apart, and say so if nothing was checked at all. */
function claimSections(report: PublicResearchReport, demo: boolean) {
  const { claims } = report
  if (demo || !isJudged(report)) return [{ title: 'Kernaussagen', note: '', claims }]
  if (claims.every((claim) => claim.verdict === 'not_checked'))
    return [
      {
        title: 'Aussagen ohne Prüfergebnis',
        note: 'Für diesen Bericht liegt kein Prüfergebnis vor. Keine Aussage gilt als bestätigt.',
        claims,
      },
    ]
  const supported = claims.filter((claim) => claim.verdict === 'supports')
  const others = claims.filter((claim) => claim.verdict !== 'supports')
  return [
    {
      title: 'Durch Quellen gestützt',
      note: supported.length ? verdictNote : 'Keine Aussage dieses Berichts wurde durch ihre Quellen bestätigt.',
      claims: supported,
    },
    ...(others.length
      ? [{ title: 'Nicht bestätigt', note: 'Das Kurzfazit stützt sich nicht auf diese Aussagen.', claims: others }]
      : []),
  ]
}

export function asMarkdown(report: PublicResearchReport, demo = false) {
  const { excluded = [], notices } = report
  const indices = new Map(report.evidence.map((entry, i) => [entry.id, i + 1]))
  const cite = (ids: string[]) =>
    ids
      .filter((id) => indices.has(id))
      .map((id) => '[' + indices.get(id) + ']')
      .join(' ')
  // The model rates itself. Next to a verdict this must not read like a second check.
  const rating = !demo && isJudged(report) ? '**Konfidenz laut Modell:** ' : '**Konfidenz:** '
  const claimLines = (claim: PublicClaim) => [
    '### ' + prose(claim.statement) + ' ' + cite(claim.evidence_ids),
    ...(claim.verdict && !demo ? ['**Prüfergebnis:** ' + verdictNames[claim.verdict]] : []),
    rating + confidence[claim.confidence],
    ...claim.counter_evidence.map(
      (c) =>
        (c.verdict === 'not_checked' ? '**Einwand, nicht geprüft:** ' : '**Einwand:** ') +
        prose(c.summary) +
        ' ' +
        cite(c.evidence_ids),
    ),
    ...claim.uncertainty_notes.map((note) => '**Einschränkung:** ' + prose(note)),
  ]
  return [
    '# ' + prose(report.title),
    (demo ? 'Abundance · Beispielanalyse' : 'Abundance') + ' · ' + report.completed_at.slice(0, 10),
    ...report.summary.split(/\n\s*\n/).map(prose),
    rating + confidence[report.confidence],
    ...claimSections(report, demo).flatMap(({ title, note, claims }) => [
      '## ' + title,
      ...(note ? [note] : []),
      ...claims.flatMap(claimLines),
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
        (passage && ' · ' + prose(passage)) +
        (e.read === false && !demo ? ' · nicht ausgewertet' : '') +
        (e.notice ? ' · ' + noticeLine(e.notice) : '')
      )
    }),
    ...(report.evidence.some((e) => e.passage)
      ? [
          'Zeichenpositionen beziehen sich auf den gespeicherten Text im Belegkorpus, nicht auf die Originalpublikation. Das Ende ist nicht eingeschlossen.',
        ]
      : []),
    ...(excluded.length
      ? [
          '## Ausgeschlossene Arbeiten',
          'Diese Arbeiten sind zurückgezogen. Der Bericht stützt sich nicht auf sie.',
          ...excluded.map(
            ({ title, url, notice }) =>
              '- ' + prose(title) + (url ? ' — <' + new URL(url).href + '>' : '') + ' · ' + noticeLine(notice),
          ),
        ]
      : []),
    ...(notices ? [noticeCheckText(notices)] : []),
  ].join('\n\n')
}
