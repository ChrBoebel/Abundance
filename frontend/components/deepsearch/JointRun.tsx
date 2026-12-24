import type { ReactNode } from 'react'
import type { CounterVerdict, RecordedRunTrace } from '@/lib/types'
import { RunDiagnostics } from './RunDiagnostics'
import TrackLanes, { foundBy, originKeys, trackText, trackUse, type Lane } from './TrackLanes'
import Verdict, { verdictNote } from './Verdict'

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
        note: trackUse(track),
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
    'In diesen Aussagen fehlen die gefragten Kündigungsquoten beider Gruppen. Genannt ist nur der Rückgang um ein Drittel.',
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
  const { used } = run.sourceUse
  const objection = (verdict?: CounterVerdict) =>
    verdict === 'supports'
      ? 'als Einwand zitiert, laut Prüfmodell gestützt'
      : verdict === 'not_checked'
        ? 'als Einwand zitiert, nicht geprüft'
        : 'als Einwand verwendet'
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
            item.secondary && 'Sekundärbericht',
            foundBy(item.origins),
          ]
            .filter(Boolean)
            .join(' · ')}
        </small>
      </li>
    )
  }
  return (
    <div className="insightRun jointRun">
      <h3>{run.question}</h3>
      <TrackLanes label="Suchwege in diesem Lauf" lanes={lanes(run)} />
      <ol className="trailRounds" aria-label="Runden">
        {rounds.map((r) => (
          <li key={r.round}>
            Runde {r.round}: {r.opened} von {plural(r.leads, 'gefundenen Original', 'gefundenen Originalen')}{' '}
            geöffnet, {r.gaps ? plural(r.gaps, 'Lücke', 'Lücken') + ' gefunden' : 'keine Lücke gemeldet'}
            {r.followUps > 0 && `, dazu ${plural(r.followUps, 'Nachfrage', 'Nachfragen')}`}
          </li>
        ))}
      </ol>
      <div className="jointSum">
        <section>
          <h4>Was der Lauf zeigt</h4>
          <p>
            {plural(sources.length, 'Quelle', 'Quellen')} gelesen,{' '}
            {cited === undefined
              ? `${used} davon verwendet`
              : `${cited} zitiert, ${used || 'keine'} in bestätigten Aussagen`}
            .{' '}
            {supported
              ? `Das Prüfmodell sieht ${supported} von ${plural(claims.length, 'Aussage', 'Aussagen')} durch Quellen gestützt.`
              : claims.length > 0 && 'Keine Aussage gilt als bestätigt.'}
          </p>
          {claims.some((c) => c.verdict !== 'not_checked') && <small>{verdictNote}</small>}
        </section>
        <section>
          <h4>Was offen bleibt</h4>
          <ul>
            {claims.some((c) => c.verdict !== 'not_checked') && (
              <li>
                Geprüft wurde jede Aussage für sich, nicht ob alle zusammen die Frage beantworten.{' '}
                {missing[run.recordedAt]}
              </li>
            )}
            {sources.length > 1 && (
              <li>
                {sources.length} Quellen sind nicht {sources.length} Studien.{' '}
                {secondary > 0 &&
                  `${secondary} ${secondary === 1 ? 'ist' : 'sind'} als Sekundärbericht markiert. `}
                Mehrere Quellen können dasselbe Werk behandeln.
              </li>
            )}
            {unchecked > 0 && (
              <li>{unchecked === 1 ? 'Ein Einwand wurde' : `${unchecked} Einwände wurden`} nicht geprüft.</li>
            )}
            {questions > 0 && (
              <li>
                Der Bericht nennt {plural(questions, 'offene Frage', 'offene Fragen')}. Der Wortlaut ist hier nicht
                aufgezeichnet.
              </li>
            )}
            <li>Das ist ein einzelner Lauf. Ein neuer kann andere Quellen und Aussagen liefern.</li>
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
                  <Verdict verdict={claim.verdict} />
                  <b>{claim.statement ?? `Aussage ${i + 1}, Wortlaut nicht veröffentlicht`}</b>
                </div>
                <ul className="jointSources">
                  {claim.pairs.map((pair) =>
                    entry(
                      pair.source,
                      pair.source,
                      pair.bound && 'Zitat im Text gefunden',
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
        <section className="jointPart jointRest">
          <h4>Auch gelesen, aber in keiner Aussage zitiert</h4>
          <ul className="jointSources" aria-label="Übrige Quellen">
            {rest.map(({ id }) => entry(id, id))}
          </ul>
        </section>
      )}
      <details className="jointLog">
        <summary>Laufzeit und Kosten</summary>
        <RunDiagnostics metrics={metrics} evaluation={evaluation} />
      </details>
      <footer>
        <ul className="facts">
          <li>Aufgezeichnet am {day}</li>
          <li>{amount(run.scope.catalog)} Werke im Katalog</li>
          <li>{amount(run.scope.abstracts)} Abstracts</li>
          <li>{amount(run.scope.notes)} Studiennotizen</li>
          <li>{run.models.map((m) => m.name).join(', ')}</li>
        </ul>
      </footer>
    </div>
  )
}
