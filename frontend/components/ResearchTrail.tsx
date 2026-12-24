'use client'

import { useState } from 'react'
import { filterSources, type SourceFilter } from '@/lib/research-records'
import Icon from './Icon'
import Mark from './Mark'
import Excluded, { NoticeMark } from './Notice'
import TrackLanes, { originKeys, foundBy, type Lane } from './deepsearch/TrackLanes'
import type { ExcludedWork, Origin, ResearchStage, Source } from '@/lib/types'

const stages: Record<ResearchStage, string> = {
  inquiry: 'Frage eingrenzen',
  planning: 'Suchwege planen',
  evidence: 'Quellen suchen',
  review: 'Lesen und Lücken finden',
  synthesis: 'Aussagen bilden',
  verification: 'Aussagen prüfen',
  report: 'Bericht schreiben',
}

const filters: Record<SourceFilter, string> = {
  all: 'Alle Suchrichtungen',
  supports: 'Belege',
  challenges: 'Gegenbelege',
  context: 'Kontext',
  primary: 'Mögliche Primärquellen',
}

export type LiveSearch = {
  id: string
  query: string
  challenge: boolean
  /** Missing for services that only search the web. */
  origin?: Origin
  round?: number
  state: 'open' | 'done' | 'failed'
  hits?: number
  leads?: number
}
/** What happened between the searches, one entry per round. */
export type LiveRound = {
  round: number
  leads?: number
  opened?: number
  gaps?: number
  gapReviewFailed?: boolean
  followUps?: number
}

const plural = (n: number, one: string, many: string) => n + ' ' + (n === 1 ? one : many)

function laneOf(origin: Origin, searches: LiveSearch[]): Lane {
  const own = searches.filter((s) => s.origin === origin)
  const open = own.filter((s) => s.state === 'open').length
  const failed = own.filter((s) => s.state === 'failed').length
  const found = own.reduce((sum, s) => sum + (s.hits ?? 0) + (s.leads ?? 0), 0)
  const text = !own.length
    ? 'Noch keine Suche'
    : failed === own.length
      ? 'Nicht erreichbar'
      : [
          open ? plural(open, 'Suche läuft', 'Suchen laufen') : '',
          open < own.length - failed ? plural(found, 'Fund', 'Funde') : '',
          failed ? plural(failed, 'Suche fehlgeschlagen', 'Suchen fehlgeschlagen') : '',
        ]
          .filter(Boolean)
          .join(', ')
  return {
    origin,
    text,
    lost: own.length > 0 && failed === own.length,
    knots: own.map((s) => ({
      round: s.round,
      state:
        s.state === 'open' ? 'open' : s.state === 'failed' ? 'failed' : s.hits || s.leads ? 'found' : 'none',
    })),
  }
}

function roundText({ round, leads, opened, gaps, gapReviewFailed, followUps }: LiveRound) {
  const parts = [
    leads === undefined
      ? ''
      : leads === 0
        ? 'keine Hinweise auf weitere Originale'
        : `${opened ?? 0} von ${plural(leads, 'Original', 'Originalen')} geöffnet`,
    gapReviewFailed
      ? 'Lückenprüfung fehlgeschlagen'
      : !gaps
        ? // Only the first round looks for gaps. A zero from any other round says nothing.
          gapReviewFailed === false && round === 1
          ? 'keine Lücke gefunden'
          : ''
        : plural(gaps, 'Lücke', 'Lücken') + ' gefunden' + (followUps ? ', dazu wird nachgesucht' : ''),
  ].filter(Boolean)
  return parts.length ? `Runde ${round}: ${parts.join(', ')}` : ''
}

interface ResearchTrailProps {
  stage: ResearchStage | null
  searches: LiveSearch[]
  rounds: LiveRound[]
  sources: Source[]
  excluded?: ExcludedWork[]
}

export default function ResearchTrail({ stage, searches, rounds, sources, excluded }: ResearchTrailProps) {
  const [filter, setFilter] = useState<SourceFilter>('all')
  const visible = filterSources(sources, filter)
  const steps = Object.keys(stages) as ResearchStage[]
  const index = stage ? steps.indexOf(stage) : -1
  // A service without verification goes straight to the report. That step must not look done.
  const [checked, setChecked] = useState(false)
  if (stage === 'verification' && !checked) setChecked(true)
  const skipped = (key: ResearchStage) => key === 'verification' && !checked
  const joint = searches.some((s) => s.origin)
  const again = searches.some((s) => (s.round ?? 1) > 1) && (stage === 'evidence' || stage === 'review')
  const notes = rounds.map(roundText).filter(Boolean)

  return (
    <section className="researchTrail">
      <div className="trailNow" role="status">
        <Mark busy />
        <h2>
          {stage ? stages[stage] : 'Verbindung herstellen'}
          {again && ', zweite Runde'}
        </h2>
        {stage && (
          <small>
            Schritt {index + 1} von {steps.length}
          </small>
        )}
      </div>
      <ol className="progressSteps" aria-hidden="true">
        {steps.map((key, i) => (
          <li
            key={key}
            data-state={i < index ? (skipped(key) ? undefined : 'done') : i === index ? 'now' : undefined}
          >
            {stages[key]}
          </li>
        ))}
      </ol>
      {joint && <TrackLanes label="Suchwege" lanes={originKeys.map((origin) => laneOf(origin, searches))} />}
      {notes.length > 0 && (
        <ul className="trailRounds">
          {notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
      {searches.length > 0 && (
        <details open={!joint}>
          <summary>
            {plural(searches.length, 'Suchanfrage', 'Suchanfragen')} <Icon name="down" />
          </summary>
          <ul className="searchQueries">
            {searches.map(({ id, query, challenge, state, origin }) => (
              <li key={id} data-challenge={challenge || undefined}>
                <small>
                  {challenge ? 'Gegenfrage' : 'Suchfrage'}
                  {origin &&
                    ' an ' +
                      (origin === 'catalog'
                        ? 'den Katalog'
                        : origin === 'web'
                          ? 'das Web'
                          : 'die Textstellen')}
                  {state === 'failed' && ', Suche unvollständig'}
                </small>
                {query}
              </li>
            ))}
          </ul>
        </details>
      )}
      {sources.length > 0 && (
        <details>
          <summary>
            {plural(sources.length, 'Quelle', 'Quellen')} gefunden <Icon name="down" />
          </summary>
          <div className="btn small select">
            <Icon name="field" />
            <select
              aria-label="Quellen filtern"
              value={filter}
              onChange={(e) => setFilter(e.target.value as SourceFilter)}
            >
              {Object.entries(filters).map(([key, name]) => (
                <option key={key} value={key}>
                  {name}
                </option>
              ))}
            </select>
            <Icon name="down" />
          </div>
          {!visible.length && <p>Keine Quellen in dieser Auswahl.</p>}
          {visible.map((source) => (
            <a
              className="work"
              href={source.url}
              key={source.url}
              target="_blank"
              rel="noopener noreferrer nofollow"
            >
              <u>{source.title || new URL(source.url).hostname}</u>
              <small>
                {source.title && new URL(source.url).hostname.replace(/^www\./, '')}
                {source.origins?.length ? ' · ' + foundBy(source.origins) : ''}
              </small>
              <NoticeMark notice={source.notice} />
            </a>
          ))}
        </details>
      )}
      <Excluded works={excluded} />
    </section>
  )
}
