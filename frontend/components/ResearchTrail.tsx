'use client'

import { useState } from 'react'
import { ChevronDown, ExternalLink, Loader2, Scale, Search } from 'lucide-react'
import { filterSources, type SourceFilter } from '@/lib/research-records'
import type { ResearchStage, SearchUnit, Source } from '@/lib/types'

const stages: Record<ResearchStage, string> = {
  inquiry: 'Frage eingrenzen',
  planning: 'Suchfragen entwickeln',
  evidence: 'Quellen sammeln',
  review: 'Belege und Einwände prüfen',
  synthesis: 'Bericht erstellen',
}

const filters: Record<SourceFilter, string> = {
  all: 'Alle Suchrichtungen',
  supports: 'Belege',
  challenges: 'Gegenbelege',
  context: 'Kontext',
  primary: 'Mögliche Primärquellen',
}

interface ResearchTrailProps {
  stage: ResearchStage | null
  searches: SearchUnit[]
  sources: Source[]
}

export default function ResearchTrail({ stage, searches, sources }: ResearchTrailProps) {
  const [filter, setFilter] = useState<SourceFilter>('all')
  const visible = filterSources(sources, filter)
  const steps = Object.keys(stages)
  const index = stage ? steps.indexOf(stage) : -1

  return (
    <section className="researchTrail">
      <div role="status">
        <h2>
          <Loader2 className="motion-safe:animate-spin" size={19} />
          {stage ? stages[stage] : 'Verbindung herstellen'}
        </h2>
        {stage && (
          <small>
            Schritt {index + 1} von {steps.length}
          </small>
        )}
      </div>
      <div className="progressSteps" aria-hidden="true">
        {steps.map((key, i) => (
          <span key={key} data-active={i <= index} />
        ))}
      </div>
      {searches.map(({ id, query, challenge, failed }) => (
        <div className="searchQuery" key={id}>
          {challenge ? <Scale size={17} /> : <Search size={17} />}
          <div>
            <small>
              {challenge ? 'Gegenfrage' : 'Suchfrage'}
              {failed && ' · Suche unvollständig'}
            </small>
            {query}
          </div>
        </div>
      ))}
      {sources.length > 0 && (
        <details>
          <summary>
            {sources.length} {sources.length === 1 ? 'Quelle' : 'Quellen'} gefunden <ChevronDown size={16} />
          </summary>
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
          {!visible.length && <p>Keine Quellen in dieser Auswahl.</p>}
          {visible.map((source) => (
            <a href={source.url} key={source.url} target="_blank" rel="noopener noreferrer nofollow">
              {source.title || new URL(source.url).hostname}
              <ExternalLink size={14} />
            </a>
          ))}
        </details>
      )}
    </section>
  )
}
