import { useState } from 'react'
import { fieldLabel, number, yearOptions, type Query, type Result } from '@/lib/scholar'
import Icon from '../Icon'
import './Profile.css'

type Props = {
  result: Result
  query: Query
  change: (next: Query) => void
  expanded: boolean
  expand: (open: boolean) => void
}

export default function Profile({ result, query, change, expanded, expand }: Props) {
  const [selected, setSelected] = useState<number>()
  const { profile, total } = result
  if (!profile || !total) return null
  const fields = Object.entries(profile.fields)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, 5)
  const years = yearOptions.filter((year) => year >= 2015).reverse()
  const counts = years.map((year) => profile.years[year] || 0)
  const max = Math.max(1, ...counts)
  const recent = counts.reduce((total, x) => total + x, 0)
  return (
    <>
      <button
        className={'btn small profileToggle' + (expanded ? ' on' : '')}
        aria-expanded={expanded}
        aria-controls="profile-detail"
        onClick={() => expand(!expanded)}
      >
        <Icon name="bars" /> Treffer im Überblick
      </button>
      {expanded && (
        <aside className="profile" id="profile-detail" aria-label="Verteilung der Treffer">
          <section>
            <h2>Fachgebiete</h2>
            {fields.map(([name, count]) => (
              <button
                type="button"
                className="fieldCount"
                key={name}
                aria-pressed={query.field === name}
                onClick={() => change({ ...query, field: query.field === name ? '' : name })}
              >
                <span>{fieldLabel(name)}</span>
                <b>{number(count)}</b>
                {query.field === name && <Icon name="close" />}
                <i aria-hidden="true" style={{ width: (100 * count) / total + '%' }} />
              </button>
            ))}
          </section>
          <section>
            {recent > 0 && (
              <>
                <h2>Erscheinungsjahr</h2>
                <div
                  className="yearCounts"
                  onMouseLeave={() => setSelected(undefined)}
                  onBlur={() => setSelected(undefined)}
                >
                  {years.map((year, i) => (
                    <button
                      type="button"
                      key={year}
                      aria-label={`Ab ${year} filtern. ${number(counts[i])} Titel im Jahr ${year}.`}
                      aria-pressed={query.since === String(year)}
                      onMouseEnter={() => setSelected(year)}
                      onFocus={() => setSelected(year)}
                      onClick={() =>
                        change({ ...query, since: query.since === String(year) ? '' : String(year) })
                      }
                    >
                      <span style={{ height: (counts[i] ? Math.max(3, (100 * counts[i]) / max) : 0) + '%' }} />
                    </button>
                  ))}
                </div>
                <div className="yearCaption">
                  <span>{years[0]}</span>
                  <span>
                    {selected ? `${selected}: ${number(profile.years[selected] || 0)} Titel` : 'Ab Jahr filtern'}
                  </span>
                  <span>{years.at(-1)}</span>
                </div>
              </>
            )}
            <button
              type="button"
              role="switch"
              aria-checked={query.oa}
              onClick={() => change({ ...query, oa: !query.oa })}
              className={'btn small accessCount' + (query.oa ? ' on' : '')}
            >
              <Icon name={query.oa ? 'check' : 'open'} /> Open Access <b>{number(profile.openAccess)}</b>
            </button>
          </section>
          <p>
            Die Verteilung bezieht sich auf{' '}
            {query.method === 'semantic' ? 'diese Titelvorschläge' : 'alle Treffer der aktuellen Suche'}.
          </p>
        </aside>
      )}
    </>
  )
}
