'use client'

import { useEffect, useRef, useState, type ReactNode } from 'react'
import Link from 'next/link'
import Image from 'next/image'
import { useTheme } from 'next-themes'
import {
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  CalendarDays,
  ChartNoAxesColumn,
  Check,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  CodeXml,
  Compass,
  Download,
  FileText,
  Layers3,
  LayoutGrid,
  LibraryBig,
  Link2,
  ListChecks,
  Moon,
  Printer,
  Scale,
  Share2,
  Sparkles,
  Sun,
  X,
} from 'lucide-react'
import type { DiscoveredEvidence, PublicResearchReport } from '@/lib/types'
import { asMarkdown, confidence, groupEvidence } from '@/lib/report'
import alpine from './alpine.png'

const project = 'https://github.com/ChrBoebel/Abundance'

export function Brand() {
  return (
    <Link href="/" className="brand">
      <Image src="/abundance-mark.svg" width={48} height={32} alt="" priority />
      Abundance
    </Link>
  )
}

type Example = {
  key: string
  thesis: string
  selection: { key: string; label: string; title: string }[]
  workspace: boolean
}

function Header({ example }: { example?: Example }) {
  const library = useRef<HTMLDialogElement>(null)
  const { theme, setTheme } = useTheme()
  const method = useRef<HTMLDialogElement>(null)
  return (
    <header className="masthead no-print">
      <div className="measure">
        <Brand />
        <nav aria-label="Hauptmenü">
          <button onClick={() => method.current?.showModal()} aria-label="Methodik">
            <BookOpen />
            <span>Methodik</span>
          </button>
          <a className="project" href={project} target="_blank" rel="noopener noreferrer">
            <CodeXml /> GitHub
          </a>
          <button
            className="theme"
            onClick={() => setTheme(theme === 'light' ? 'dark' : 'light')}
            aria-label="Farbschema wechseln"
          >
            <Sun />
            <Moon />
          </button>
          {example && (
            <button
              className={example.workspace ? 'browse' : 'reportPrimary'}
              onClick={() => library.current?.showModal()}
            >
              Beispiele <ChevronDown />
            </button>
          )}
          {(!example || example.workspace) && (
            <Link href="/workspace" prefetch={false} className="reportPrimary">
              Arbeitsbereich <ArrowUpRight />
            </Link>
          )}
        </nav>
      </div>
      {example && (
        <dialog ref={library} className="reportDialog exampleList" aria-labelledby="exampleTitle">
          <button className="close" aria-label="Schließen" onClick={() => library.current?.close()}>
            <X />
          </button>
          <h2 id="exampleTitle">Beispielanalysen</h2>
          {example.selection.map(({ key, label, title }, index) => (
            <Link
              key={key}
              className="option"
              href={index ? '/analyse?thema=' + key : '/analyse'}
              aria-current={key === example.key ? 'page' : undefined}
              onClick={() => library.current?.close()}
            >
              <span>
                <small>{label}</small>
                {title}
              </span>
              {key === example.key ? <Check /> : <ChevronRight />}
            </Link>
          ))}
          <Link href="/workspace" prefetch={false}>
            {example.workspace ? 'Eigene Recherche starten' : 'Arbeitsbereich einrichten'} <ArrowUpRight />
          </Link>
        </dialog>
      )}
      <dialog ref={method} className="reportDialog" aria-labelledby="methodTitle">
        <button className="close" aria-label="Schließen" onClick={() => method.current?.close()}>
          <X />
        </button>
        <h2 id="methodTitle">Wie Abundance arbeitet</h2>
        {example && (
          <p>
            Dieses Beispiel ist redaktionell zusammengestellt. Die Grafik ordnet die Quellen zur These „
            {example.thesis}“ ein. Es läuft keine Live-Recherche.
          </p>
        )}
        <h3>1 · Planung und Suche</h3>
        <p>
          Abundance formuliert Teilfragen und bevorzugt bei der Suche Fachzeitschriften und wissenschaftliche
          Archive. Für die Suche nach Gegenbelegen entfällt diese Gewichtung. Der gewählte Modus begrenzt
          die Zahl der Suchanfragen und Quellen.
        </p>
        <h3>2 · Quellen und Gegenargumente</h3>
        <p>
          Abundance entfernt doppelte URLs und ordnet Aussagen nur aufgenommene Quellen zu. Die Zuordnung
          stammt aus der Synthese. Eine zusätzliche KI-Prüfung wird separat ausgewertet und ändert den Bericht
          nicht.
        </p>
        <h3>3 · Unsicherheit</h3>
        <p>
          Die Konfidenz ist eine qualitative Einschätzung. Fehlende Quellen und gewichtige Einwände begrenzen
          sie bei Live-Recherchen. Auch mehrere Websites können dieselbe Studie zitieren. Öffne eine
          Kernaussage, um die Belege selbst zu prüfen.
        </p>
        {example?.key === 'entwicklung' && (
          <details className="runReview">
            <summary>Wie zuverlässig war die KI im Live-Test?</summary>
            <p>
              Am 23. Dezember 2026 haben wir dieselbe Frage separat mit DeepSeek V4.1 Flash und Tavily
              untersucht. Hier siehst du vier Läufe mit unterschiedlichen Anweisungen und Quellen.
            </p>
            <h4>Falsche Einheit · 88 Sekunden</h4>
            <p>
              Das Prüfmodell konnte alle fünf Aussagen mit den zitierten Texten abgleichen. Eine
              Sekundärquelle nannte 7 % mehr erfolgreiche Abschlüsse. Die Originalstudie nennt 7
              Prozentpunkte. Der Unterschied war statistisch nicht signifikant.
            </p>
            <a href="https://arxiv.org/pdf/2302.06590#page=5" target="_blank" rel="noreferrer">
              Originalstudie, S. 5–6 <ArrowUpRight />
            </a>
            <h4>Wenige Belege · 76 Sekunden</h4>
            <p>
              Trotz präziserer Vorgaben wurden nur zwei von neun Quellen zitiert. Die automatische
              Qualitätsprüfung scheiterte an der geringen Quellennutzung. Nur zwei von fünf Aussagen
              ließen sich automatisch prüfen.
            </p>
            <h4>Verwechselte Stichprobe · 98 Sekunden</h4>
            <p>
              Die KI setzte die 95 Teilnehmenden mit den Personen gleich, die die Aufgabe abschlossen.
              Die Studie berechnete die Bearbeitungszeit nur für die erfolgreichen Abschlüsse.
            </p>
            <h4>Suche nach Originalarbeiten · 75 Sekunden</h4>
            <p>
              Die Suche fand die METR-Originalarbeit. Der Bericht zitierte zwei von neun Quellen.
              Das Prüfmodell konnte alle vier Aussagen mit den Texten abgleichen. Nur eine stufte es
              als ausreichend belegt ein.
            </p>
            <a href={project + '/blob/main/docs/live.md'} target="_blank" rel="noreferrer">
              Messwerte und Prüfverfahren <ArrowUpRight />
            </a>
          </details>
        )}
        <a href={project + '/blob/main/docs/architecture.md'} target="_blank" rel="noreferrer">
          Architektur auf GitHub <ArrowUpRight />
        </a>
      </dialog>
    </header>
  )
}

export function PublicReport({ report, example }: { report: PublicResearchReport; example?: Example }) {
  const demo = Boolean(example)
  return (
    <div className="publication">
      <Header example={example} />
      <main>
        <div className="cover">
          <Image src={alpine} alt="" priority sizes="(max-width: 700px) 100vw, 65vw" />
          <div className="measure">
            <div className="kicker">
              <span />
              {demo ? 'Beispielanalyse' : 'Geteilte Analyse'}
            </div>
            <h1>{report.title}</h1>
            <div className="byline">
              <span>
                <CalendarDays />
                {new Date(report.completed_at).toLocaleDateString('de-DE', {
                  day: 'numeric',
                  month: 'long',
                  year: 'numeric',
                  timeZone: 'UTC',
                })}
              </span>
              <span>
                <LibraryBig />
                {report.evidence.length} {report.evidence.length === 1 ? 'Quelle' : 'Quellen'}
              </span>
              <span>
                <Layers3 />
                {report.claims.length} {report.claims.length === 1 ? 'Kernaussage' : 'Kernaussagen'}
              </span>
            </div>
          </div>
        </div>
        <div className="measure">
          <ReportBody
            report={report}
            thesis={example?.thesis}
            actions={<ReportActions report={report} demo={demo} />}
          />
        </div>
      </main>
      <footer className="measure no-print">
        <Brand />
        <a href={project} target="_blank" rel="noreferrer">
          Projekt auf GitHub <ArrowUpRight />
        </a>
      </footer>
    </div>
  )
}

function ReportActions({ report, demo }: { report: PublicResearchReport; demo: boolean }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [copied, setCopied] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [link, setLink] = useState('')
  function download() {
    const url = URL.createObjectURL(
      new Blob([asMarkdown(report, demo)], { type: 'text/markdown;charset=utf-8' }),
    )
    const a = document.createElement('a')
    a.href = url
    a.download = 'abundance.md'
    a.click()
    URL.revokeObjectURL(url)
    dialog.current?.close()
  }
  return (
    <div className="tools">
      <button
        aria-label="Teilen"
        onClick={() => {
          setLink(window.location.href)
          setCopied(false)
          setExporting(false)
          dialog.current?.showModal()
        }}
      >
        <Share2 />
        <span>Teilen</span>
      </button>
      <button
        aria-label="Exportieren"
        onClick={() => {
          setExporting(true)
          dialog.current?.showModal()
        }}
      >
        <Download />
        <span>Exportieren</span>
      </button>
      <dialog ref={dialog} className="reportDialog" aria-labelledby="actionTitle">
        <button className="close" aria-label="Schließen" onClick={() => dialog.current?.close()}>
          <X />
        </button>
        <h2 id="actionTitle">{exporting ? 'Bericht exportieren' : 'Bericht teilen'}</h2>
        {exporting ? (
          <>
            <button className="option" onClick={download}>
              <FileText />
              Markdown herunterladen
            </button>
            <button
              className="option"
              onClick={() => {
                dialog.current?.close()
                window.print()
              }}
            >
              <Printer />
              Drucken oder als PDF speichern
            </button>
          </>
        ) : (
          <>
            <p>Jeder mit diesem Link kann den Bericht lesen.</p>
            <input aria-label="Berichtslink" readOnly value={link} onFocus={(e) => e.target.select()} />
            <button
              className="option"
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(link)
                  setCopied(true)
                } catch {
                  dialog.current?.querySelector('input')?.select()
                }
              }}
            >
              {copied ? <Check /> : <Link2 />}
              {copied ? 'Link kopiert' : 'Link kopieren'}
            </button>
          </>
        )}
      </dialog>
    </div>
  )
}

function Sources({ items }: { items: DiscoveredEvidence[] }) {
  return (
    <div className="citations">
      {items.map((source) => (
        <a key={source.id} href={source.url} target="_blank" rel="noopener noreferrer nofollow">
          <FileText />
          <span>
            {source.title}
            <small>
              {new URL(source.url).hostname.replace(/^www\./, '')}
              {source.published_at && ' · ' + source.published_at.slice(0, 4)}
            </small>
          </span>
          <ArrowUpRight />
        </a>
      ))}
    </div>
  )
}

function SourceIndex({
  report,
  items,
  reveal,
}: {
  report: PublicResearchReport
  items: DiscoveredEvidence[]
  reveal: (index: number) => void
}) {
  const [query, setQuery] = useState('')
  const term = query.trim().toLowerCase()
  const matching = items.filter((item) =>
    (item.title + ' ' + new URL(item.url).hostname).toLowerCase().includes(term),
  )
  return (
    <div className="sourceIndex">
      {report.evidence.length > 6 && (
        <input
          type="search"
          aria-label="Quellen durchsuchen"
          placeholder="Titel oder Website suchen"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      )}
      {!matching.length && <p role="status">Keine Quellen in dieser Auswahl.</p>}
      {matching.map((source) => (
        <div key={source.id}>
          <Sources items={[source]} />
          <div className="sourceUses">
            {report.claims.map((claim, index) => {
              const supports = claim.evidence_ids.includes(source.id)
              const challenges = claim.counter_evidence.some((counter) =>
                counter.evidence_ids.includes(source.id),
              )
              if (!supports && !challenges) return null
              return (
                <button key={claim.id} onClick={() => reveal(index)}>
                  {supports && challenges ? 'Beleg und Einwand' : challenges ? 'Einwand' : 'Beleg'} zu Aussage{' '}
                  {String(index + 1).padStart(2, '0')} <ArrowRight />
                </button>
              )
            })}
          </div>
        </div>
      ))}
    </div>
  )
}

function Findings({ report, target }: { report: PublicResearchReport; target: number | null }) {
  const selected = useRef<HTMLDetailsElement>(null)
  useEffect(() => {
    const node = selected.current
    if (!node) return
    node.open = true
    node.querySelector('summary')?.focus({ preventScroll: true })
    node.scrollIntoView({ block: 'start' })
  }, [target])

  function citations(ids: string[]) {
    const items = report.evidence.filter((e) => ids.includes(e.id))
    return items.length ? <Sources items={items} /> : <p>Keine Quelle zugeordnet.</p>
  }
  return (
    <section className="findings">
      <h2>Kernaussagen</h2>
      {!report.claims.length && <p>Keine einzelnen Aussagen erfasst.</p>}
      {report.claims.map((claim, i) => (
        <details key={claim.id} ref={i === target ? selected : undefined}>
          <summary>
            <span className="number">{String(i + 1).padStart(2, '0')}</span>
            <span>{claim.statement}</span>
            <ChevronDown />
          </summary>
          <div className="findingBody">
            <h3>Belege · Konfidenz {confidence[claim.confidence].toLowerCase()}</h3>
            {citations(claim.evidence_ids)}
            {claim.counter_evidence.map((counter, j) => (
              <div key={j}>
                <h3 className="challenge">
                  <Scale /> Einwand
                </h3>
                <p>{counter.summary}</p>
                {citations(counter.evidence_ids)}
              </div>
            ))}
            {claim.uncertainty_notes.length > 0 && <h3>Einschränkungen</h3>}
            {claim.uncertainty_notes.map((note, j) => (
              <p key={j}>{note}</p>
            ))}
          </div>
        </details>
      ))}
    </section>
  )
}

function Questions({ report }: { report: PublicResearchReport }) {
  return (
    <section className="questions">
      <h2>Offene Fragen</h2>
      {!report.open_questions.length && <p>Keine offenen Fragen erfasst.</p>}
      {report.open_questions.map((q, i) => (
        <div key={i}>
          <h3>{q.question}</h3>
          <p>{q.why_it_matters}</p>
          {q.suggested_next_step && (
            <p>
              <strong>Nächster Schritt</strong> · {q.suggested_next_step}
            </p>
          )}
        </div>
      ))}
    </section>
  )
}

type Groups = ReturnType<typeof groupEvidence>
function Distribution({
  groups,
  labels,
  select,
}: {
  groups: Groups
  labels: Record<string, string>
  select: (filter: string) => void
}) {
  const total = Object.values(groups).flat().length
  const keys = Object.keys(labels)
  return (
    <aside className="distribution">
      <h2>
        <Scale /> Evidenzlage
      </h2>
      <div className="chart">
        <div className="sourceRing">
          <svg viewBox="0 0 100 100" aria-hidden="true">
            {keys.map((key, index) => {
              const portion = (groups[key].length / total) * 100
              const start = (keys.slice(0, index).reduce((sum, k) => sum + groups[k].length, 0) / total) * 100
              const gap = Math.min(1, portion / 3)
              return (
                portion > 0 && (
                  <circle
                    key={key}
                    className={key}
                    cx="50"
                    cy="50"
                    r="44"
                    pathLength="100"
                    strokeDasharray={String(portion === 100 ? 100 : portion - gap) + ' 100'}
                    strokeDashoffset={-start}
                  />
                )
              )
            })}
          </svg>
          <b>{total}</b>
          {total === 1 ? 'Quelle' : 'Quellen'}
        </div>
        <div className="legend">
          {keys.map((key) => (
            <button className={key} key={key} disabled={!groups[key].length} onClick={() => select(key)}>
              <i />
              {labels[key]}
              <b>{groups[key].length}</b>
            </button>
          ))}
        </div>
      </div>
      <button className="allSources" onClick={() => select('all')}>
        Alle Quellen ansehen <ArrowRight />
      </button>
    </aside>
  )
}

export function ReportBody({
  report,
  thesis,
  actions,
}: {
  report: PublicResearchReport
  thesis?: string
  actions?: ReactNode
}) {
  const [tab, setTab] = useState('overview')
  const [target, setTarget] = useState<number | null>(null)
  const [filter, setFilter] = useState('all')
  const nav = useRef<HTMLDivElement>(null)
  const demo = Boolean(thesis)
  const groups = groupEvidence(report, demo)
  const labels: Record<string, string> = demo
    ? { supports: 'Unterstützend', challenges: 'Gegenbelege', context: 'Kontext' }
    : {
        supports: 'Belege',
        challenges: 'Einwände',
        context: 'Unzitiert',
        ...(groups.both.length ? { both: 'Beides' } : {}),
      }
  const tabs = [
    { id: 'overview', name: 'Überblick', Icon: LayoutGrid },
    { id: 'claims', name: 'Kernaussagen', Icon: ListChecks },
    { id: 'sources', name: 'Quellen', Icon: LibraryBig },
    { id: 'questions', name: 'Offene Fragen', Icon: CircleHelp },
  ]
  function navigate(id: string, selection = 'all', claim: number | null = null) {
    setTarget(claim)
    setTab(id)
    setFilter(selection)
    if ((nav.current?.getBoundingClientRect().top ?? 0) < 0) nav.current?.scrollIntoView()
  }
  return (
    <article className="reader">
      <div className="reportNav no-print" ref={nav}>
        <nav aria-label="Berichtsabschnitte">
          {tabs.map(({ id, name, Icon }) => (
            <button key={id} aria-pressed={tab === id} onClick={() => navigate(id)}>
              <Icon />
              {name}
            </button>
          ))}
        </nav>
        {actions}
      </div>
      <div className="reportGrid">
        <div className="reportMain">
          {tab === 'overview' && (
            <section className="verdict">
              <div className="verdictTitle">
                <h2>
                  <Sparkles /> Kurzfazit
                </h2>
                <span>
                  <ChartNoAxesColumn />
                  {{ low: 'Niedrige', medium: 'Mittlere', high: 'Hohe' }[report.confidence]} Konfidenz
                </span>
              </div>
              {report.summary.split(/\n\s*\n/).map((text, i) =>
                demo && text.startsWith('Unsere Empfehlung: ') ? (
                  <p key={i} className="recommendation">
                    <strong>Empfehlung</strong>
                    {text.slice('Unsere Empfehlung: '.length)}
                  </p>
                ) : (
                  <p key={i}>{text}</p>
                ),
              )}
            </section>
          )}
          {(tab === 'overview' || tab === 'claims') && <Findings report={report} target={target} />}
          {tab === 'sources' && (
            <section>
              <h2>Quellen</h2>
              <p>
                {demo
                  ? 'Redaktionelle Einordnung zur These „' + thesis + '“.'
                  : 'Gruppiert nach der Verwendung im Bericht. Eine Quelle kann sowohl Aussagen als auch Einwände belegen.'}
              </p>
              <div className="filters">
                {Object.entries({ all: 'Alle', ...labels }).map(([key, name]) => (
                  <button key={key} aria-pressed={key === filter} onClick={() => setFilter(key)}>
                    {name}
                  </button>
                ))}
              </div>
              <SourceIndex
                report={report}
                items={filter === 'all' ? report.evidence : groups[filter]}
                reveal={(index) => navigate('claims', 'all', index)}
              />
            </section>
          )}
          {tab === 'questions' && <Questions report={report} />}
        </div>
        <div className="reportAside">
          <Distribution groups={groups} labels={labels} select={(key) => navigate('sources', key)} />
          {tab !== 'questions' && report.open_questions.length > 0 && (
            <button className="nextStep" onClick={() => navigate('questions')}>
              <Compass />
              <span>
                Was bleibt offen?
                <small>
                  {report.open_questions.length} offene{' '}
                  {report.open_questions.length === 1 ? 'Frage' : 'Fragen'}
                </small>
              </span>
              <ChevronRight />
            </button>
          )}
        </div>
      </div>
      <div className="printVersion">
        <div className="printHeader">
          <span className="brand">
            <Image src="/abundance-mark.svg" width={48} height={32} alt="" />
            Abundance
          </span>
          {demo ? 'Beispielanalyse' : 'Recherchebericht'}
        </div>
        <h1>{report.title}</h1>
        <p>
          {report.completed_at.slice(0, 10)} · Konfidenz {confidence[report.confidence].toLowerCase()}
        </p>
        <p>{report.summary}</p>
        {report.claims.map((claim, index) => (
          <section key={claim.id}>
            <h3>
              {index + 1}. {claim.statement}
            </h3>
            <p>Konfidenz {confidence[claim.confidence].toLowerCase()}</p>
            <Sources items={report.evidence.filter((item) => claim.evidence_ids.includes(item.id))} />
            {claim.counter_evidence.map((c, i) => (
              <div key={i}>
                <p>Einwand · {c.summary}</p>
                <Sources items={report.evidence.filter((item) => c.evidence_ids.includes(item.id))} />
              </div>
            ))}
            {claim.uncertainty_notes.map((note, i) => (
              <p key={i}>{note}</p>
            ))}
          </section>
        ))}
        <Questions report={report} />
        <h2>Quellenverzeichnis</h2>
        <Sources items={report.evidence} />
      </div>
    </article>
  )
}
