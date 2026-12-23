import { useState } from 'react'
import dynamic from 'next/dynamic'
import { ArrowRight, ArrowUpRight, ChevronRight, Search } from 'lucide-react'
import { fieldLabel, names, number, type CatalogStats } from '@/lib/scholar'
import { Modal } from './Modal'
import './Catalog.css'

const SearchComparison = dynamic(() => import('./SearchComparison'))

interface Props {
  stats?: CatalogStats
  initialTab: 'about' | 'fields' | 'comparison'
  close: () => void
  explore: (field: string) => void
}

const periods = [1800, 1990, 2000, 2010, 2015, 2020, 2024, 2027]
function Timeline({ stats }: { stats: CatalogStats }) {
  const sums = periods.slice(1).map((end, i) => {
    const start = periods[i]
    const count = Object.entries(stats.years).reduce((sum, [year, value]) => {
      return sum + (Number(year) >= start && Number(year) < end ? value : 0)
    }, 0)
    return { count, label: i ? start + '–' + (end - 1) : 'Vor 1990' }
  })
  const max = Math.max(1, ...sums.map((p) => p.count))
  return (
    <figure className="catalogTime">
      <figcaption>Erscheinungszeitraum</figcaption>
      {sums.map(({ label, count }) => (
        <div key={label}>
          {label}
          <span aria-hidden="true">
            <i style={{ width: (count / max) * 100 + '%' }} />
          </span>
          <strong>{number(count)}</strong>
        </div>
      ))}
    </figure>
  )
}

export default function Catalog({ stats, initialTab, close, explore }: Props) {
  const [tab, setTab] = useState(initialTab)
  const [word, setWord] = useState('')
  const fields = Object.keys(stats?.fields ?? names)
    .filter((field) => (fieldLabel(field) + ' ' + field).toLowerCase().includes(word.toLowerCase().trim()))
    .sort((a, b) => fieldLabel(a).localeCompare(fieldLabel(b), 'de'))
  return (
    <Modal title={tab === 'fields' ? 'Alle Fachgebiete' : 'Daten & Methodik'} close={close}>
      <div className="sTools catalogTabs">
        <button className="sPlain" aria-pressed={tab === 'about'} onClick={() => setTab('about')}>
          Datenbestand
        </button>
        <button className="sPlain" aria-pressed={tab === 'fields'} onClick={() => setTab('fields')}>
          Fachgebiete
        </button>
        <button className="sPlain" aria-pressed={tab === 'comparison'} onClick={() => setTab('comparison')}>
          Suchvergleich
        </button>
      </div>
      {tab === 'comparison' ? (
        <SearchComparison />
      ) : tab === 'fields' ? (
        <>
          <label className="catalogSearch">
            <Search size={17} />
            <input
              aria-label="Fachgebiet suchen"
              value={word}
              placeholder="Fachgebiet suchen …"
              onChange={(e) => setWord(e.target.value)}
            />
          </label>
          {!fields.length && <p role="status">Kein passendes Fachgebiet. Versuche einen kürzeren Begriff.</p>}
          <div className="sAll">
            {fields.map((field) => (
              <button key={field} onClick={() => explore(field)}>
                {fieldLabel(field)}
                {stats && <small>{number(stats.fields[field])}</small>}
                <ChevronRight size={16} />
              </button>
            ))}
          </div>
        </>
      ) : (
        <>
          {stats && (
            <>
              <dl className="catalogNumbers">
                {(
                  [
                    ['Publikationen', stats.size],
                    ['Mit DOI', stats.withDoi],
                    ['Open Access', stats.openAccess],
                    ['Lokale Zitationen', stats.links],
                  ] as const
                ).map(([label, count]) => (
                  <div key={label}>
                    <dt>{label}</dt>
                    <dd>{number(count)}</dd>
                  </div>
                ))}
              </dl>
              <Timeline stats={stats} />
              <button className="sText" onClick={() => setTab('fields')}>
                {Object.keys(stats.fields).length} Fachgebiete erkunden <ArrowRight />
              </button>
            </>
          )}
          <div className="catalogNotes">
            <h3>Welche Literatur ist enthalten?</h3>
            <p>
              {stats?.preview ? 'Du siehst die kleine Offline-Auswahl. ' : ''}
              Der Katalog umfasst bibliografische Daten von{' '}
              <a href="https://openalex.org" target="_blank" rel="noreferrer">
                OpenAlex
              </a>
              . Stark zitierte Arbeiten sind überrepräsentiert. Zitationszahlen messen Aufmerksamkeit und sind
              kein Qualitätsurteil. Das Zitationsnetz zeigt nur Verweise innerhalb des lokalen Bestands.
            </p>
            <h3>Was findet die Suche?</h3>
            <p>
              {stats?.preview
                ? 'In der Vorschau müssen alle Stichwörter in den bibliografischen Angaben vorkommen.'
                : 'Die hybride Suche kombiniert Stichwörter mit thematischer Ähnlichkeit. Titel, Fachbegriffe und Autoren helfen beim Eingrenzen.'}
              {stats?.semanticAvailable &&
                ' Die KI-Suche vergleicht deine Frage mit Titeln in mehreren Sprachen. Sie zeigt bis zu 100 Vorschläge. Prüfe die Ergebnisse in der Originalarbeit.'}
            </p>
            <h3>Wo bleiben meine Daten?</h3>
            <p>
              Die lokale Suche bleibt auf diesem Server. Nur wenn du „Crossref · extern“ auswählst, gehen
              Suchbegriffe an Crossref. Bibliothek, Notizen und Suchaufträge bleiben in diesem Browser. PDFs
              werden direkt auf deinem Gerät gelesen.
            </p>
            <a
              className="sText"
              href="https://github.com/ChrBoebel/Abundance/blob/main/docs/dataset.md"
              target="_blank"
              rel="noreferrer"
            >
              Datenauswahl und Grenzen <ArrowUpRight />
            </a>
          </div>
        </>
      )}
    </Modal>
  )
}
