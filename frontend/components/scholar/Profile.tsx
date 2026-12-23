import { useState } from 'react'
import { ChartNoAxesColumn, ChevronDown, LockKeyholeOpen, X } from 'lucide-react'
import { fieldLabel, number, yearOptions, type Query, type Result } from '@/lib/scholar'
import './Profile.css'

type Props = {
  result: Result
  query: Query
  change: (next: Query) => void
}

export default function Profile({ result, query, change }: Props) {
  const [selected, setSelected] = useState<number>()
  const [expanded, setExpanded] = useState(false)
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
    <aside className="profile" aria-label="Treffer im Überblick">
      <button
        className="profileToggle"
        aria-expanded={expanded}
        aria-controls="profile-detail"
        onClick={() => setExpanded(!expanded)}
      >
        <ChartNoAxesColumn size={18} /> Treffer im Überblick <ChevronDown size={16} />
      </button>
      <div id="profile-detail" className={expanded ? 'isOpen' : ''}>
        <h2>
          <ChartNoAxesColumn size={19} /> Treffer im Überblick
        </h2>
        <section>
          <h3>Fachgebiete</h3>
          {fields.map(([name, count]) => (
            <button
              type="button"
              className="fieldCount"
              key={name}
              aria-pressed={query.field === name}
              onClick={() => change({ ...query, field: query.field === name ? '' : name })}
            >
              <span>{fieldLabel(name)}</span>
              <strong>{number(count)}</strong>
              {query.field === name ? (
                <X size={14} />
              ) : (
                <span aria-hidden="true">
                  <i style={{ width: (100 * count) / total + '%' }} />
                </span>
              )}
            </button>
          ))}
        </section>
        {recent > 0 && (
          <section>
            <h3>Erscheinungsjahr</h3>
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
                {selected ? selected + ' · ' + number(profile.years[selected] || 0) : 'Ab Jahr filtern'}
              </span>
              <span>{years.at(-1)}</span>
            </div>
          </section>
        )}
        <button
          type="button"
          role="switch"
          aria-checked={query.oa}
          onClick={() => change({ ...query, oa: !query.oa })}
          className="accessCount"
        >
          <LockKeyholeOpen size={16} /> Open Access <strong>{number(profile.openAccess)}</strong>
        </button>
        <p>
          Die Verteilung bezieht sich auf{' '}
          {query.method === 'semantic' ? 'diese Titelvorschläge' : 'alle Treffer der aktuellen Suche'}.
        </p>
      </div>
    </aside>
  )
}
