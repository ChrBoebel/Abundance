import { useState } from 'react'
import { ArrowUpRight, ChevronLeft, ChevronRight } from 'lucide-react'
import rankings from '@/lib/rankings.json'
import './SearchComparison.css'

const methods = { semantic: 'KI-Suche · E5', hybrid: 'Hybrid', lexical: 'BM25' }
type Method = keyof typeof methods
type Case = (typeof rankings)[number]

function ordered(row: Case, method: Method) {
  const records = new Map(row.papers.map((p) => [p.id, p]))
  return row.top5[method].map((id) => records.get(id)!)
}
const summary = (Object.keys(methods) as Method[]).map((method) => ({
  method,
  hits: rankings.filter((row) => ordered(row, method).some((p) => p.grade === 2)).length,
}))
const grade = ['Ohne Bezug', 'Verwandt', 'Direkt passend']

export default function SearchComparison() {
  const [method, select] = useState<Method>('semantic')
  const [index, setIndex] = useState(10)
  const row = rankings[index]
  function step(delta: number) {
    setIndex((previous) => (previous + delta + rankings.length) % rankings.length)
  }
  return (
    <section className="comparison" aria-label="Vergleich der Suchverfahren">
      <small>Test vom 23.12.2026 · 603.095 Publikationen</small>
      <h3>Wie gut funktioniert die Suche auf Deutsch?</h3>
      <p>
        Bei wie vielen der {rankings.length} Fragen war unter den ersten fünf Treffern mindestens ein direkt
        passender Titel? Wähle ein Verfahren, um die gespeicherten Treffer zu prüfen.
      </p>
      <div className="scoreSelect">
        {summary.map((s) => (
          <button key={s.method} aria-pressed={s.method === method} onClick={() => select(s.method)}>
            {methods[s.method]}
            <strong>
              {s.hits} / {rankings.length}
            </strong>
            <span aria-hidden="true">
              <i style={{ width: (100 * s.hits) / rankings.length + '%' }} />
            </span>
          </button>
        ))}
      </div>
      <div className="comparisonPrompt">
        <div>
          <label htmlFor="test-case">Testfrage</label>
          <select id="test-case" value={index} onChange={(e) => setIndex(Number(e.target.value))}>
            {rankings.map((item, i) => (
              <option key={item.query} value={i}>
                {i + 1} von {rankings.length}
              </option>
            ))}
          </select>
          <button aria-label="Vorherige Testfrage" onClick={() => step(-1)}>
            <ChevronLeft size={18} />
          </button>
          <button aria-label="Nächste Testfrage" onClick={() => step(1)}>
            <ChevronRight size={18} />
          </button>
        </div>
        <h4 aria-live="polite">{row.query}</h4>
      </div>
      <ol aria-label={methods[method] + ' · Top 5'}>
        {ordered(row, method).map((paper, i) => (
          <li key={paper.id}>
            <span>{i + 1}</span>
            <a href={'https://openalex.org/' + paper.id} target="_blank" rel="noreferrer">
              {paper.title} <ArrowUpRight size={14} />
            </a>
            <span data-grade={paper.grade}>{grade[paper.grade]}</span>
          </li>
        ))}
      </ol>
      <p>
        Drei Durchläufe desselben Sprachmodells bewerteten den Themenbezug anhand des Titels, ohne Kenntnis
        von Rang und Verfahren. Der mittlere der drei Werte zählt. Diese kleine Stichprobe misst weder die
        Studienqualität noch die Vollständigkeit einer Recherche.
      </p>
      <a
        className="sText"
        href="https://github.com/ChrBoebel/Abundance/blob/main/docs/search.md"
        target="_blank"
        rel="noreferrer"
      >
        Testaufbau und Einzelurteile <ArrowUpRight size={15} />
      </a>
    </section>
  )
}
