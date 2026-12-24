'use client'

import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'
import Link from 'next/link'
import type { CounterEvidence, DiscoveredEvidence, PublicResearchReport } from '@/lib/types'
import { excludedText } from '@/lib/notices'
import { asMarkdown, confidence, groupEvidence, passageLabel } from '@/lib/report'
import { RecordedRun } from './deepsearch/RunDiagnostics'
import TrackLanes, { lanesOf, foundBy } from './deepsearch/TrackLanes'
import Verdict, { ClaimCaveat, verdictNames, verdictNote } from './deepsearch/Verdict'
import Icon from './Icon'
import Excluded, { ExcludedList, NoticeLine, NoticeMark, NoticeState } from './Notice'
import Mark from './Mark'
import SiteHeader from './scholar/SiteHeader'

const project = 'https://github.com/ChrBoebel/Abundance'

export function Brand() {
  return (
    <Link href="/" className="brand">
      <Mark />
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

function ReportTools({ example, children }: { example?: Example; children: ReactNode }) {
  const library = useRef<HTMLDialogElement>(null)
  const method = useRef<HTMLDialogElement>(null)
  return (
    <div className="reportTools no-print">
      {example && (
        <button className="btn" onClick={() => library.current?.showModal()}>
          Beispiele <Icon name="down" />
        </button>
      )}
      <button className="btn" onClick={() => method.current?.showModal()}>
        <Icon name="help" />
        Methodik
      </button>
      {children}
      {example && (
        <dialog ref={library} className="reportDialog exampleList" aria-labelledby="exampleTitle">
          <button className="iconBtn close" aria-label="Schließen" onClick={() => library.current?.close()}>
            <Icon name="close" />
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
              <Icon name={key === example.key ? 'check' : 'next'} />
            </Link>
          ))}
          <Link href="/workspace" prefetch={false}>
            {example.workspace ? 'Eigene DeepSearch vorbereiten' : 'Arbeitsbereich einrichten'} <Icon name="arrow" />
          </Link>
        </dialog>
      )}
      <dialog ref={method} className="reportDialog" aria-labelledby="methodTitle">
        <button className="iconBtn close" aria-label="Schließen" onClick={() => method.current?.close()}>
          <Icon name="close" />
        </button>
        <h2 id="methodTitle">Wie Abundance arbeitet</h2>
        {example && (
          <p>
            Dieses Beispiel ist redaktionell zusammengestellt, es läuft kein Modell. These: „{example.thesis}“
          </p>
        )}
        <h3>1 · Planung und Suche</h3>
        <p>
          Abundance bildet Teilfragen und bevorzugt Fachzeitschriften und wissenschaftliche Archive. Gegenbelege
          sucht es ohne diese Gewichtung.
        </p>
        <h3>2 · Quellen und Gegenargumente</h3>
        <p>
          Jede Aussage verweist auf gelesene Quellen. Danach vergleicht eine KI beide miteinander.
        </p>
        <h3>3 · Unsicherheit</h3>
        <p>
          Die Konfidenz ist eine Einschätzung, kein Messwert. Mehrere Quellen können dieselbe Studie zitieren.
        </p>
        {example?.key === 'entwicklung' && (
          <details className="runReview">
            <summary>Wie zuverlässig war die KI im Live-Test?</summary>
            <p>
              Vier Läufe zur selben Frage, 23. Dezember 2026, DeepSeek V4.1 Flash und Tavily.
            </p>
            <h4>Falsche Einheit · 88 Sekunden</h4>
            <p>
              Eine Sekundärquelle nannte 7 % mehr erfolgreiche Abschlüsse, die Originalstudie 7 Prozentpunkte.
              Der Unterschied war statistisch nicht signifikant.
            </p>
            <a href="https://arxiv.org/pdf/2302.06590#page=5" target="_blank" rel="noreferrer">
              Originalstudie, S. 5–6 <Icon name="out" />
            </a>
            <h4>Wenige Belege · 76 Sekunden</h4>
            <p>
              Zwei von neun Quellen zitiert. Die Qualitätsprüfung scheiterte an der geringen Quellennutzung, nur
              zwei von fünf Aussagen ließen sich prüfen.
            </p>
            <h4>Verwechselte Stichprobe · 98 Sekunden</h4>
            <p>
              Die KI bezog die Bearbeitungszeit auf alle 95 Teilnehmenden. Die Studie maß sie nur bei
              erfolgreichem Abschluss.
            </p>
            <h4>Suche nach Originalarbeiten · 75 Sekunden</h4>
            <p>
              Die METR-Originalarbeit wurde gefunden. Das Prüfmodell glich alle vier Aussagen ab. Nur eine stufte es
              als ausreichend belegt ein.
            </p>
            <a href={project + '/blob/main/docs/live.md'} target="_blank" rel="noreferrer">
              Messwerte und Prüfverfahren <Icon name="out" />
            </a>
          </details>
        )}
        <a href={project + '/blob/main/docs/architecture.md'} target="_blank" rel="noreferrer">
          Architektur auf GitHub <Icon name="out" />
        </a>
      </dialog>
    </div>
  )
}

export function PublicReport({ report, example }: { report: PublicResearchReport; example?: Example }) {
  const facts = [
    new Date(report.completed_at).toLocaleDateString('de-DE', {
      day: 'numeric',
      month: 'long',
      year: 'numeric',
      timeZone: 'UTC',
    }),
    report.evidence.length + (report.evidence.length === 1 ? ' Quelle' : ' Quellen'),
    report.claims.length + (report.claims.length === 1 ? ' Kernaussage' : ' Kernaussagen'),
  ]
  const recording =
    example?.key === 'entwicklung' ? (
      <RecordedRun />
    ) : example?.key === 'hybrid' ? (
      <RecordedRun study="hybrid-work" />
    ) : undefined
  return (
    <div className="page publication">
      <SiteHeader workspace={example?.workspace ?? true} />
      <main className="measure">
        <header className="cover">
          <p>{example ? 'Beispielanalyse' : 'Geteilte Analyse'}</p>
          <h1>{report.title}</h1>
          <ul className="facts">
            {facts.map((fact) => (
              <li key={fact}>{fact}</li>
            ))}
          </ul>
          <ReportTools example={example}>
            <ReportActions report={report} demo={Boolean(example)} />
          </ReportTools>
        </header>
        <ReportBody report={report} thesis={example?.thesis} recording={recording} />
      </main>
      <div className="measure no-print">
        <footer className="siteFooter">
          <span>{example ? 'Redaktionell zusammengestelltes Beispiel' : 'Geteilt über Abundance'}</span>
          <Link href="/">Literatursuche</Link>
          <Link href="/deepsearch">DeepSearch</Link>
          <a href={project} target="_blank" rel="noreferrer">
            GitHub
          </a>
        </footer>
      </div>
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
    <>
      <button
        className="btn"
        onClick={() => {
          setLink(window.location.href)
          setCopied(false)
          setExporting(false)
          dialog.current?.showModal()
        }}
      >
        <Icon name="share" />
        Teilen
      </button>
      <button
        className="btn"
        onClick={() => {
          setExporting(true)
          dialog.current?.showModal()
        }}
      >
        <Icon name="file" />
        Exportieren
      </button>
      <dialog ref={dialog} className="reportDialog" aria-labelledby="actionTitle">
        <button className="iconBtn close" aria-label="Schließen" onClick={() => dialog.current?.close()}>
          <Icon name="close" />
        </button>
        <h2 id="actionTitle">{exporting ? 'Bericht exportieren' : 'Bericht teilen'}</h2>
        {exporting ? (
          <>
            <button className="option" onClick={download}>
              <Icon name="text" />
              Markdown herunterladen
            </button>
            <button
              className="option"
              onClick={() => {
                dialog.current?.close()
                window.print()
              }}
            >
              <Icon name="print" />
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
              <Icon name={copied ? 'check' : 'link'} />
              {copied ? 'Link kopiert' : 'Link kopieren'}
            </button>
          </>
        )}
      </dialog>
    </>
  )
}

function Sources({ items }: { items: DiscoveredEvidence[] }) {
  return (
    <div className="citations">
      {items.map((source) => (
        <Fragment key={source.id}>
          <a href={source.url} target="_blank" rel="noopener noreferrer nofollow">
            <span>{source.title}</span>
            <small>
              {new URL(source.url).hostname.replace(/^www\./, '')}
              {source.published_at && ', ' + source.published_at.slice(0, 4)}
              {Boolean(source.passage) && ' · ' + passageLabel(source)}
              {source.origins?.length ? ' · ' + foundBy(source.origins) : ''}
              {source.secondary && ' · Sekundärbericht'}
              {source.read === false && ' · nicht ausgewertet'}
            </small>
          </a>
          <NoticeLine notice={source.notice} />
        </Fragment>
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
          className="field"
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
              const counters = claim.counter_evidence.filter((counter) => counter.evidence_ids.includes(source.id))
              const challenges = counters.length > 0
              if (!supports && !challenges) return null
              const unconfirmed = supports && claim.verdict && claim.verdict !== 'supports'
              const cited = unconfirmed ? 'Quelle' : 'Beleg'
              const open = [
                unconfirmed && 'Aussage nicht bestätigt',
                counters.some(({ verdict }) => verdict === 'not_checked') && 'Einwand nicht geprüft',
              ].filter(Boolean)
              return (
                <button key={claim.id} onClick={() => reveal(index)}>
                  {supports && challenges ? `${cited} und Einwand` : challenges ? 'Einwand' : cited} zu Aussage{' '}
                  {String(index + 1).padStart(2, '0')}
                  {open.length > 0 && ` (${open.join(', ')})`} <Icon name="arrow" />
                </button>
              )
            })}
          </div>
        </div>
      ))}
    </div>
  )
}

function objection({ verdict }: CounterEvidence) {
  return verdict === 'not_checked' ? 'Einwand, nicht geprüft' : 'Einwand'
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
  /** A closed claim must not hide that one of its sources carries a warning. */
  const warned = (ids: string[]) =>
    report.evidence.find(
      ({ id, notice }) => ids.includes(id) && notice && notice.status !== 'corrected' && notice.status !== 'reinstated',
    )?.notice
  const rows = report.claims.map((claim, index) => ({ claim, index }))
  // Reports from before the joint search carry no verdict and stay one list.
  const judged = rows.some(({ claim }) => claim.verdict)
  const unchecked = judged && rows.every(({ claim }) => claim.verdict === 'not_checked')
  const groups = unchecked
    ? [
        {
          title: 'Aussagen ohne Prüfergebnis',
          note: uncheckedNote,
          empty: '',
          rows,
        },
      ]
    : judged
    ? [
        {
          title: 'Durch Quellen gestützt',
          note: verdictNote,
          empty: 'Keine Aussage wurde bestätigt.',
          rows: rows.filter(({ claim }) => claim.verdict === 'supports'),
        },
        {
          title: 'Nicht bestätigt',
          note: 'Nicht im Kurzfazit.',
          empty: '',
          rows: rows.filter(({ claim }) => claim.verdict !== 'supports'),
        },
      ].filter((group) => group.rows.length || group.empty)
    : [{ title: 'Kernaussagen', note: '', empty: 'Keine einzelnen Aussagen erfasst.', rows }]
  return groups.map(({ title, note, empty, rows }) => (
    <section className="findings" key={title}>
      <h2>{title}</h2>
      {rows.length ? note && <p>{note}</p> : <p>{empty}</p>}
      {rows.map(({ claim, index: i }) => (
        <details key={claim.id} ref={i === target ? selected : undefined}>
          <summary>
            <span className="number">{i + 1}</span>
            <span>
              {claim.statement}
              {claim.verdict && claim.verdict !== 'supports' && <Verdict verdict={claim.verdict} />}
              <ClaimCaveat claim={claim} />
              {warned(claim.evidence_ids) && (
                <small className="claimNotice">
                  Quelle mit Hinweis: <NoticeMark notice={warned(claim.evidence_ids)} />
                </small>
              )}
            </span>
            <Icon name="down" />
          </summary>
          <div className="findingBody">
            <h3>
              {claim.verdict && claim.verdict !== 'supports' ? 'Zitierte Quellen' : 'Belege'}{' '}
              <span>
                {claim.verdict ? 'Konfidenz laut Modell' : 'Konfidenz'} {confidence[claim.confidence].toLowerCase()}
              </span>
            </h3>
            {citations(claim.evidence_ids)}
            {claim.counter_evidence.map((counter, j) => (
              <div key={j} className="challenge">
                <h3>{objection(counter)}</h3>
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
  ))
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
              <strong>Nächster Schritt:</strong> {q.suggested_next_step}
            </p>
          )}
        </div>
      ))}
    </section>
  )
}

const uncheckedNote = 'Nicht geprüft. Keine Aussage gilt als bestätigt.'

type Groups = ReturnType<typeof groupEvidence>

/** Every source is one strand. Support comes from the left, objections from the right. */
/** The drawing is only as tall as its fullest side needs. */
function reach(groups: Groups) {
  const most = Math.max(groups.supports.length + (groups.unconfirmed?.length ?? 0), groups.challenges.length)
  return Math.max(38, Math.min(74, most * 17 + 8))
}

function strands(groups: Groups, half: number) {
  const knot = { x: 180, y: 0 }
  const spread = (count: number, i: number, gap: number) =>
    (i - (count - 1) / 2) * Math.min(gap, count > 1 ? (2 * half - 10) / (count - 1) : 0)
  // Cited sources enter from the left. Without a confirmed claim their strand stops before the knot.
  const left = [...groups.supports, ...(groups.unconfirmed ?? [])].slice(0, 16)
  return Object.entries(groups).flatMap(([role, items]) => {
    if (role === 'supports' || role === 'unconfirmed')
      return left.flatMap((item, i) => {
        if (!items.includes(item)) return []
        const y = knot.y + spread(left.length, i, 34)
        const end = role === 'supports' ? `C96 ${y} 96 ${knot.y} ${knot.x} ${knot.y}` : 'H104'
        return { id: item.id, role, d: `M6 ${y}H50${end}` }
      })
    const shown = items.slice(0, 16)
    return shown.map((item, i) => {
      if (role === 'context' || role === 'both') {
        const x = knot.x + spread(shown.length, i, 30)
        const y = role === 'both' ? 3 - half : half - 3
        return { id: item.id, role, d: `M${x} ${y}C${x} ${(y + knot.y) / 2} ${knot.x} ${(y + knot.y) / 2} ${knot.x} ${knot.y}` }
      }
      const y = knot.y + spread(shown.length, i, 34)
      return { id: item.id, role, d: `M354 ${y}H310C264 ${y} 264 ${knot.y} ${knot.x} ${knot.y}` }
    })
  })
}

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
  const half = reach(groups)
  const bare = Boolean(groups.unconfirmed?.length) && !groups.supports.length && !groups.both.length
  return (
    <aside className="distribution">
      <h2>Evidenzlage</h2>
      <svg viewBox={`0 ${-half} 360 ${2 * half}`} aria-hidden="true">
        {strands(groups, half).map(({ id, role, d }) => (
          <path key={role + id} className={role} d={d} />
        ))}
        <circle cx={180} cy={0} r={11} data-open={bare || undefined} />
      </svg>
      <div className="legend">
        {Object.keys(labels).map((key) => (
          <button className={key} key={key} disabled={!groups[key].length} onClick={() => select(key)}>
            <i />
            <span>{labels[key]}</span>
            <b>{groups[key].length}</b>
          </button>
        ))}
      </div>
      <button className="btn" onClick={() => select('all')}>
        {total === 1 ? 'Die Quelle ansehen' : `Alle ${total} Quellen ansehen`} <Icon name="arrow" />
      </button>
    </aside>
  )
}

export function ReportBody({
  report,
  thesis,
  recording,
}: {
  report: PublicResearchReport
  thesis?: string
  /** A measured live run on the same question, shown beside the overview. */
  recording?: ReactNode
}) {
  const [tab, setTab] = useState('overview')
  const [target, setTarget] = useState<number | null>(null)
  const [filter, setFilter] = useState('all')
  const nav = useRef<HTMLDivElement>(null)
  const demo = Boolean(thesis)
  const groups = groupEvidence(report, demo)
  // The model rates itself. Next to verdicts this must not read like a second check.
  const rating = groups.unconfirmed ? 'Konfidenz laut Modell' : 'Konfidenz'
  const labels: Record<string, string> = demo
    ? { supports: 'Unterstützend', challenges: 'Gegenbelege', context: 'Kontext' }
    : {
        supports: groups.unconfirmed ? 'Für bestätigte Aussagen' : 'Belege',
        ...(groups.unconfirmed ? { unconfirmed: 'Zitiert, nicht bestätigt' } : {}),
        challenges: 'Einwände',
        context: groups.unconfirmed ? 'Nicht zitiert' : 'Unzitiert',
        ...(groups.both.length ? { both: 'Beides' } : {}),
      }
  const tabs = [
    { id: 'overview', name: 'Überblick' },
    { id: 'claims', name: 'Kernaussagen' },
    { id: 'sources', name: 'Quellen' },
    { id: 'questions', name: 'Offene Fragen' },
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
          {tabs.map(({ id, name }) => (
            <button key={id} aria-pressed={tab === id} onClick={() => navigate(id)}>
              {name}
            </button>
          ))}
        </nav>
      </div>
      <div className="reportGrid">
        <div className="reportMain">
          {tab === 'overview' && (
            <section className="verdict">
              <div className="verdictTitle">
                <h2>Kurzfazit</h2>
                <span>
                  {{ low: 'Niedrige', medium: 'Mittlere', high: 'Hohe' }[report.confidence]} {rating}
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
                  ? 'Zur These „' + thesis + '“'
                  : groups.unconfirmed
                    ? '„Bestätigt“ ist ein Urteil des Prüfmodells, nicht von Menschen.'
                    : 'Nach Verwendung im Bericht.'}
              </p>
              <div className="filters" role="group" aria-label="Quellen filtern">
                {Object.entries({ all: 'Alle', ...labels }).map(([key, name]) => (
                  <button
                    key={key}
                    className={'btn small' + (key === filter ? ' on' : '')}
                    aria-pressed={key === filter}
                    onClick={() => setFilter(key)}
                  >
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
          {report.tracks && report.tracks.length > 0 && (
            <section className="reportTracks" aria-labelledby="tracks-title">
              <h2 id="tracks-title">Wo gesucht wurde</h2>
              <TrackLanes label="Suchwege" lanes={lanesOf(report.tracks)} />
            </section>
          )}
          <Excluded works={report.excluded} />
          <NoticeState check={report.notices} />
          {tab !== 'questions' && report.open_questions.length > 0 && (
            <button className="nextStep" onClick={() => navigate('questions')}>
              <Icon name="search" />
              <span>
                Was bleibt offen?
                <small>
                  {report.open_questions.length} offene{' '}
                  {report.open_questions.length === 1 ? 'Frage' : 'Fragen'}
                </small>
              </span>
              <Icon name="next" />
            </button>
          )}
          {tab === 'overview' && recording}
        </div>
      </div>
      <div className="printVersion">
        <div className="printHeader">
          <span className="brand">
            <Mark />
            Abundance
          </span>
          {demo ? 'Beispielanalyse' : 'DeepSearch-Bericht'}
        </div>
        <h1>{report.title}</h1>
        <p>
          {report.completed_at.slice(0, 10)} · {rating} {confidence[report.confidence].toLowerCase()}
        </p>
        <p>{report.summary}</p>
        {report.claims.some((c) => c.verdict) && (
          <p>
            {report.claims.every((c) => !c.verdict || c.verdict === 'not_checked') ? uncheckedNote : verdictNote}
          </p>
        )}
        {report.claims.map((claim, index) => (
          <section key={claim.id}>
            <h3>
              {index + 1}. {claim.statement}
            </h3>
            <p>
              {claim.verdict && verdictNames[claim.verdict] + ' · '}
              {claim.verdict ? 'Konfidenz laut Modell' : 'Konfidenz'}{' '}
              {confidence[claim.confidence].toLowerCase()}
            </p>
            <Sources items={report.evidence.filter((item) => claim.evidence_ids.includes(item.id))} />
            {claim.counter_evidence.map((c, i) => (
              <div key={i}>
                <p>
                  {objection(c)} · {c.summary}
                </p>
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
        <NoticeState check={report.notices} />
        {report.excluded && report.excluded.length > 0 && (
          <>
            <h2>{excludedText(report.excluded.length)}</h2>
            <ExcludedList works={report.excluded} />
          </>
        )}
      </div>
    </article>
  )
}
