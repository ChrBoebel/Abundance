import type { ReactNode } from 'react'
import type { CounterVerdict, RecordedRunTrace } from '@/lib/types'
import { RunDiagnostics } from './RunDiagnostics'
import TrackLanes, { foundBy, originKeys, trackText, type Lane } from './TrackLanes'
import Verdict, { verdictNames, verdictNote } from './Verdict'

const amount = (n: number) => n.toLocaleString('de-DE')
const plural = (n: number, one: string, many: string) => n + ' ' + (n === 1 ? one : many)

function lanes({ tracks, searches }: RecordedRunTrace): Lane[] {
  return originKeys.flatMap((origin) => {
    const track = tracks.find((t) => t.origin === origin)
    if (!track) return []
    return [
      {
        origin,
        lost: track.status === 'unavailable',
        text: trackText(track),
        knots: searches
          .filter((s) => s.origin === origin)
          .sort((a, b) => a.round - b.round)
          .map(
            (s) =>
              ({
                round: s.round,
                state: s.failed ? 'failed' : s.hits || s.leads ? 'found' : 'none',
              }) as const,
          ),
      },
    ]
  })
}

/**
 * What a person noticed when comparing question and statements. No check of the run finds such gaps, so each note
 * belongs to exactly one recording and disappears with it.
 */
const missing: Record<string, string> = {
  '2026-12-24T03:33:35.914071Z':
    'Es fehlen die gefragten Kündigungsquoten beider Gruppen. Genannt ist nur der Rückgang um ein Drittel.',
}

/** One measured run of the joint search. Texts of sources and searches are not part of the recording. */
export default function JointRun({ run }: { run: RecordedRunTrace }) {
  const { claims, sources, rounds, metrics, evaluation } = run
  const source = new Map(sources.map((s) => [s.id, s]))
  const supported = claims.filter((c) => c.verdict === 'supports').length
  // Unknown in recordings that did not tell cited sources from confirmed ones.
  const cited = sources.every((s) => s.cited !== undefined)
    ? sources.filter((s) => s.cited).length
    : undefined
  const read = sources.every((s) => s.read !== undefined) ? sources.filter((s) => s.read).length : undefined
  const { used } = run.sourceUse
  const objection = (verdict?: CounterVerdict) =>
    verdict === 'supports'
      ? 'Einwand, laut Prüfmodell gestützt'
      : verdict === 'not_checked'
        ? 'Einwand, nicht geprüft'
        : 'Einwand'
  // Long research questions carry instructions after the question itself.
  const first = run.question.match(/^[^?]{20,}\?(?=\s)/)?.[0] ?? run.question
  const more = first !== run.question
  const day = new Date(run.recordedAt).toLocaleDateString('de-DE', {
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  })
  const linked = new Set(claims.flatMap((c) => [...c.pairs.map((p) => p.source), ...c.counter]))
  const rest = sources.filter((s) => !linked.has(s.id))
  const unchecked = claims.reduce(
    (n, c) => n + c.counter.filter((id) => c.counterVerdicts?.[id] === 'not_checked').length,
    0,
  )
  const secondary = sources.filter((s) => s.secondary).length
  const questions = evaluation.open_question_count
  /** The number stays with a source, so a second mention is not mistaken for another one. */
  const entry = (id: string, key: string, note?: string | false, verdict?: ReactNode) => {
    const item = source.get(id)
    if (!item) return <li key={key}>{id}</li>
    return (
      <li key={key}>
        <span className="sourceNo">
          <span className="sr-only">Quelle </span>
          {sources.indexOf(item) + 1}
        </span>
        <a href={item.url} target="_blank" rel="noopener noreferrer nofollow">
          {item.title}
        </a>
        <small>
          {verdict}
          {[
            note,
            new URL(item.url).hostname.replace(/^www\./, ''),
            item.read === false && 'nicht ausgewertet',
            item.secondary && 'Sekundärbericht',
            // The other sources have nothing else to tell. For the cited ones the lanes show the tracks.
            !linked.has(id) && foundBy(item.origins),
          ]
            .filter(Boolean)
            .join(' · ')}
        </small>
      </li>
    )
  }
  return (
    <div className="insightRun jointRun">
      <h3>{first}</h3>
      {more && (
        <details className="jointQuestion">
          <summary>Ganze Frage</summary>
          <p>{run.question}</p>
        </details>
      )}
      <TrackLanes label="Suchwege in diesem Lauf" lanes={lanes(run)} />
      <div className="jointSum">
        <section>
          <h4>Was der Lauf zeigt</h4>
          <p>
            {read !== undefined && read < sources.length && read + ' von '}
            {plural(sources.length, 'Quelle', 'Quellen')} {read === undefined ? 'ausgewählt' : 'gelesen'},{' '}
            {cited === undefined
              ? `${used} davon verwendet`
              : `${cited} zitiert, ${used || 'keine'} davon in bestätigten Aussagen`}
            .{' '}
            {supported
              ? `Laut Prüfmodell ${supported === 1 ? 'ist' : 'sind'} ${supported} von ${plural(claims.length, 'Aussage', 'Aussagen')} gestützt.`
              : claims.length > 0 && 'Keine Aussage gilt als bestätigt.'}
          </p>
          {claims.some((c) => c.verdict !== 'not_checked') && <small>{verdictNote}</small>}
        </section>
        <section>
          <h4>Was offen bleibt</h4>
          <ul>
            <li>
              {missing[run.recordedAt] ??
                (claims.some((c) => c.verdict !== 'not_checked')
                  ? 'Geprüft wurde jede Aussage einzeln, nicht ob alle zusammen die Frage beantworten.'
                  : 'Keine Aussage wurde geprüft.')}
            </li>
            {sources.length > 1 && (
              <li>
                {sources.length} Quellen sind nicht {sources.length} Studien
                {secondary > 0 && `, ${secondary} ${secondary === 1 ? 'ist ein Sekundärbericht' : 'sind Sekundärberichte'}`}.
              </li>
            )}
            {rounds.some((r) => r.gapReviewFailed) && <li>Die Lückenprüfung ist fehlgeschlagen.</li>}
            {unchecked > 0 && (
              <li>{unchecked === 1 ? 'Ein Einwand ist' : `${unchecked} Einwände sind`} nicht geprüft.</li>
            )}
            {questions > 0 && <li>Der Bericht nennt {plural(questions, 'offene Frage', 'offene Fragen')}.</li>}
          </ul>
        </section>
      </div>
      {claims.length > 0 && (
        <section className="jointPart">
          <h4>Aussagen und ihre Quellen</h4>
          <ol className="jointClaims" aria-label="Aussagen und Prüfung">
            {claims.map((claim, i) => (
              <li key={claim.id}>
                <div>
                  {/* The summary already counts the supported ones. Only what differs needs a label. */}
                  {claim.verdict === 'supports' ? (
                    <span className="sr-only">{verdictNames.supports}</span>
                  ) : (
                    <Verdict verdict={claim.verdict} />
                  )}
                  <b>{claim.statement ?? `Aussage ${i + 1}, Wortlaut nicht veröffentlicht`}</b>
                </div>
                <ul className="jointSources">
                  {claim.pairs.map((pair) =>
                    entry(
                      pair.source,
                      pair.source,
                      !pair.bound && 'ohne wörtliche Fundstelle',
                      // With a single source its verdict is the one already shown for the claim.
                      (claim.pairs.length > 1 || pair.verdict !== claim.verdict) && (
                        <Verdict verdict={pair.verdict} />
                      ),
                    ),
                  )}
                  {claim.counter.map((id) => entry(id, 'c' + id, objection(claim.counterVerdicts?.[id])))}
                </ul>
              </li>
            ))}
          </ol>
        </section>
      )}
      {rest.length > 0 && (
        <details className="jointLog">
          <summary>{plural(rest.length, 'weitere Quelle', 'weitere Quellen')}, nicht zitiert</summary>
          <ul className="jointSources jointRest" aria-label="Übrige Quellen">
            {rest.map(({ id }) => entry(id, id))}
          </ul>
        </details>
      )}
      <details className="jointLog">
        <summary>Laufzeit und Kosten</summary>
        <ol className="trailRounds" aria-label="Runden">
          {rounds.map((r) => (
            <li key={r.round}>
              Runde {r.round}: {r.opened} von {plural(r.leads, 'gefundenen Original', 'gefundenen Originalen')}{' '}
              geöffnet
              {r.gapReviewFailed
                ? ', Lückenprüfung fehlgeschlagen'
                : r.gaps !== undefined && r.gaps > 0
                  ? `, ${plural(r.gaps, 'Lücke', 'Lücken')} gefunden`
                  : // Without this value nobody knows whether the check ran at all.
                    r.gapReviewFailed === false && ', keine Lücke gefunden'}
              {r.followUps > 0 && `, dazu ${plural(r.followUps, 'Nachfrage', 'Nachfragen')}`}
            </li>
          ))}
        </ol>
        <RunDiagnostics metrics={metrics} evaluation={evaluation} />
      </details>
      <footer>
        <ul className="facts">
          <li>Aufgezeichnet am {day}</li>
          <li>{amount(run.scope.catalog)} Werke im Katalog</li>
          <li>{amount(run.scope.abstracts)} Abstracts</li>
          <li>{amount(run.scope.notes)} Studiennotizen</li>
          <li>{run.models.map((m) => m.name).join(', ')}</li>
          <li>Suchanfragen bleiben privat</li>
        </ul>
      </footer>
    </div>
  )
}
